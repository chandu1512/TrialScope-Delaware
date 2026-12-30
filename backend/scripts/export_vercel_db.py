"""
export_vercel_db.py — Create the compact gzipped SQLite snapshot served on Vercel
and a companion db_manifest.json with sha256, sync timestamp, and newest update date.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = ROOT / "data" / "trialscope.db"
DEFAULT_OUT_DIR = ROOT / "data" / "vercel_db"


def export_compact_db(
    src_db: Path = DEFAULT_SRC,
    out_dir: Path = DEFAULT_OUT_DIR,
    compress_level: int = 6,
) -> dict:
    if not src_db.exists():
        raise FileNotFoundError(f"Source database not found: {src_db}")

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_db = out_dir / ".trialscope_compact.db.tmp"
    tmp_gz = out_dir / ".trialscope.db.gz.tmp"
    dst_gz = out_dir / "trialscope.db.gz"
    dst_manifest = out_dir / "db_manifest.json"

    try:
        shutil.copy2(src_db, tmp_db)
        conn = sqlite3.connect(str(tmp_db), isolation_level=None)
        conn.execute("PRAGMA journal_mode = DELETE;")
        # Strip raw eligibility text (reconstructed from inclusion_text + exclusion_text at runtime)
        conn.execute("UPDATE trials SET eligibility_raw = NULL;")
        conn.execute("VACUUM;")

        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        total_trials, de_trials, de_recruiting, newest_update = conn.execute(
            """
            SELECT
                COUNT(*),
                SUM(CASE WHEN has_de_site = 1 THEN 1 ELSE 0 END),
                SUM(CASE WHEN has_de_site = 1 AND de_site_status = 'RECRUITING' THEN 1 ELSE 0 END),
                MAX(last_updated)
            FROM trials
            WHERE status != 'REMOVED'
            """
        ).fetchone()
        conn.close()

        # Store manifest BEFORE hashing gz so api/index.py can also read it cleanly
        with open(tmp_db, "rb") as fin, gzip.open(tmp_gz, "wb", compresslevel=compress_level) as fout:
            shutil.copyfileobj(fin, fout, length=1024 * 1024)

        sha = hashlib.sha256()
        with open(tmp_gz, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                sha.update(chunk)
        digest = sha.hexdigest()
        size_bytes = tmp_gz.stat().st_size

        # Verify gzip integrity before replacing destination
        with gzip.open(tmp_gz, "rb") as verify_f:
            while verify_f.read(1024 * 1024):
                pass

        tmp_gz.replace(dst_gz)

        manifest = {
            "filename": dst_gz.name,
            "sha256": digest,
            "size_bytes": size_bytes,
            "size_mb": round(size_bytes / (1024 * 1024), 2),
            "total_trials": int(total_trials or 0),
            "de_trials": int(de_trials or 0),
            "de_recruiting": int(de_recruiting or 0),
            "newest_trial_update": newest_update or meta.get("newest_trial_update"),
            "last_sync_at": meta.get("last_sync_at"),
            "built_at": meta.get("built_at"),
        }
        tmp_manifest = out_dir / ".db_manifest.json.tmp"
        tmp_manifest.write_text(json.dumps(manifest, indent=2))
        tmp_manifest.replace(dst_manifest)

        print(
            f"Exported {dst_gz} ({manifest['size_mb']} MB, sha256={digest[:12]}...) "
            f"| trials={manifest['total_trials']:,} | DE={manifest['de_trials']:,} "
            f"| newest_update={manifest['newest_trial_update']}"
        )
        return manifest
    finally:
        tmp_db.unlink(missing_ok=True)
        tmp_gz.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export compact gzipped SQLite DB for Vercel")
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--level", type=int, default=6)
    args = parser.parse_args()
    export_compact_db(src_db=args.src, out_dir=args.out_dir, compress_level=args.level)


if __name__ == "__main__":
    main()
