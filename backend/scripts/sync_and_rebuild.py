"""
sync_and_rebuild.py — Single orchestrator script for daily/weekly TrialScope sync.

Steps:
1. Capture previous DB baseline (trial count & newest update).
2. Sync ClinicalTrials.gov v2 (incremental with 3-day overlap, or full weekly refresh).
   If ANY state or ID recheck fails, abort immediately and keep last good DB.
3. Rebuild SQLite + FTS5 DB into a temporary path.
4. Validate quality gates:
   - Trial count must NOT drop more than 5% vs. baseline.
   - newest_trial_update must NOT be older than 7 days.
   - pytest backend/tests/test_api.py must pass against the NEW DB.
5. Atomically swap new DB into place and export compact trialscope.db.gz + db_manifest.json.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = ROOT.parent
sys.path.insert(0, str(Path(__file__).parent))

from export_vercel_db import export_compact_db
from sync_trials_incremental import OUTPUT_DIR as RAW_TRIALS_DIR, run_sync

DB_PATH = ROOT / "data" / "trialscope.db"
VERCEL_DIR = ROOT / "data" / "vercel_db"
VERCEL_GZ = VERCEL_DIR / "trialscope.db.gz"
MANIFEST_PATH = VERCEL_DIR / "db_manifest.json"


def _read_baseline_count() -> Optional[int]:
    if MANIFEST_PATH.exists():
        try:
            return int(json.loads(MANIFEST_PATH.read_text()).get("total_trials", 0)) or None
        except Exception:
            pass
    if DB_PATH.exists():
        try:
            conn = sqlite3.connect(str(DB_PATH))
            cnt = conn.execute("SELECT COUNT(*) FROM trials WHERE status != 'REMOVED'").fetchone()[0]
            conn.close()
            return int(cnt)
        except Exception:
            pass
    if VERCEL_GZ.exists():
        tmp = Path("/tmp/baseline_check.db")
        try:
            with gzip.open(VERCEL_GZ, "rb") as fin, open(tmp, "wb") as fout:
                shutil.copyfileobj(fin, fout)
            conn = sqlite3.connect(str(tmp))
            cnt = conn.execute("SELECT COUNT(*) FROM trials WHERE status != 'REMOVED'").fetchone()[0]
            conn.close()
            return int(cnt)
        except Exception:
            pass
        finally:
            tmp.unlink(missing_ok=True)
    return None


def validate_quality_gates(
    new_trial_count: int,
    newest_update: Optional[str],
    baseline_count: Optional[int],
    max_drop_pct: float = 0.05,
    max_age_days: int = 7,
    today: Optional[datetime] = None,
) -> list[str]:
    """Return list of gate failure messages (empty list == all gates passed)."""
    failures: list[str] = []
    now = today or datetime.now(timezone.utc)

    if new_trial_count <= 0:
        failures.append("New database has 0 active trials.")
    elif baseline_count and baseline_count > 0:
        min_allowed = int(baseline_count * (1.0 - max_drop_pct))
        if new_trial_count < min_allowed:
            drop_pct = ((baseline_count - new_trial_count) / baseline_count) * 100
            failures.append(
                f"Trial count dropped by {drop_pct:.1f}% ({baseline_count:,} -> {new_trial_count:,}), exceeding 5% limit."
            )

    if not newest_update:
        failures.append("newest_trial_update is missing from database.")
    else:
        try:
            upd_dt = datetime.strptime(newest_update[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            age_days = (now.date() - upd_dt.date()).days
            if age_days > max_age_days:
                failures.append(
                    f"newest_trial_update ({newest_update}) is {age_days} days old, exceeding {max_age_days}-day limit."
                )
        except ValueError:
            failures.append(f"newest_trial_update ({newest_update}) is not a valid YYYY-MM-DD date.")

    return failures


def _should_run_full(mode: str) -> bool:
    if mode == "full":
        return True
    if mode == "incremental":
        return False
    # auto: full on Sundays, if no previous full refresh exists, or if >= 7 days since last full
    meta_path = RAW_TRIALS_DIR / "collection_metadata.json"
    if not meta_path.exists():
        return True
    try:
        meta = json.loads(meta_path.read_text())
        last_full = meta.get("last_full_refresh_at")
        if not last_full:
            return True
        dt = datetime.fromisoformat(str(last_full).replace("Z", "+00:00"))
        if (datetime.now(timezone.utc) - dt).days >= 7:
            return True
    except Exception:
        return True
    return datetime.now(timezone.utc).weekday() == 6  # Sunday


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync, rebuild, validate, and export TrialScope DB")
    parser.add_argument("--mode", choices=["auto", "incremental", "full"], default="auto")
    parser.add_argument("--skip-sync", action="store_true", help="Rebuild and validate from existing raw_trials/")
    parser.add_argument("--skip-vectors", action="store_true", help="Skip TF-IDF/LSA rebuild (faster for CI/Vercel)")
    parser.add_argument("--skip-tests", action="store_true", help="Skip pytest gate (not recommended for publishing)")
    parser.add_argument("--max-age-days", type=int, default=7)
    args = parser.parse_args()

    baseline_count = _read_baseline_count()
    print(f"Baseline trial count: {baseline_count:,}" if baseline_count else "Baseline trial count: none")

    if not args.skip_sync:
        full = _should_run_full(args.mode)
        run_sync(full=full, overlap_days=3)

    # Build into a staging DB path so failure never overwrites the last good DB
    staged_db = ROOT / "data" / ".trialscope.staged.db"
    staged_db.unlink(missing_ok=True)
    build_cmd = [sys.executable, str(ROOT / "scripts" / "build_database.py"), "--db-path", str(staged_db)]
    if args.skip_vectors:
        build_cmd.append("--skip-vectors")
    print(f"\nBuilding staged database: {' '.join(build_cmd)}", flush=True)
    subprocess.run(build_cmd, check=True, cwd=str(PROJECT_ROOT))

    # Inspect staged DB metrics
    conn = sqlite3.connect(str(staged_db))
    meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    active_count, newest_update = conn.execute(
        "SELECT COUNT(*), MAX(last_updated) FROM trials WHERE status != 'REMOVED'"
    ).fetchone()
    conn.close()

    # Gate 1 & 2: trial count drop & newest_trial_update age
    failures = validate_quality_gates(
        new_trial_count=int(active_count or 0),
        newest_update=newest_update,
        baseline_count=baseline_count,
        max_drop_pct=0.05,
        max_age_days=args.max_age_days,
    )
    if failures:
        staged_db.unlink(missing_ok=True)
        for msg in failures:
            print(f"QUALITY GATE FAILED: {msg}", file=sys.stderr)
        sys.exit(2)

    # Gate 3: pytest against staged DB (with live network disabled via env var during CI validation)
    if not args.skip_tests:
        print("\nRunning pytest gate against staged database...", flush=True)
        test_env = {**os.environ, "DATABASE_PATH": str(staged_db), "DISABLE_LIVE_CTGOV": "1"}
        res = subprocess.run(
            [sys.executable, "-m", "pytest", "backend/tests/test_api.py", "-q"],
            cwd=str(PROJECT_ROOT),
            env=test_env,
        )
        if res.returncode != 0:
            staged_db.unlink(missing_ok=True)
            print("QUALITY GATE FAILED: pytest suite failed against staged DB.", file=sys.stderr)
            sys.exit(3)

    # All gates passed — atomically replace DB and export Vercel gzipped snapshot + manifest
    staged_db.replace(DB_PATH)
    manifest = export_compact_db(src_db=DB_PATH, out_dir=VERCEL_DIR)
    print("\nALL QUALITY GATES PASSED:")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
