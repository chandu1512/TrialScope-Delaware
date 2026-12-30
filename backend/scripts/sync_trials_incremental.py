"""
sync_trials_incremental.py — Reliable ClinicalTrials.gov API v2 sync
for Delaware + corridor (MD/PA/NJ) oncology trials.

Supports two modes:
- --full: Full refresh of all 4 states (no page cap, includes NOT_YET_RECRUITING
  and all statuses) PLUS batch recheck of every stored NCT ID via filter.ids
  so terminated, withdrawn, suspended, completed, and removed trials are caught.
- incremental (default): Syncs updates from the last successful run minus a
  3-day overlap (no page cap), PLUS batch recheck of currently open/active
  stored NCT IDs via filter.ids.

Reliability guarantees:
- Exact AREA[LocationState] state filtering (no fuzzy Delaware County / missed NJ bugs).
- Exponential backoff retries on 429/5xx/network errors (honors Retry-After).
- Atomic staging: if ANY state or recheck batch fails, exits non-zero and leaves
  existing raw_trials/ untouched.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import requests

sys.path.insert(0, str(Path(__file__).parent))
from collect_trials import API_BASE, TARGET_STATES, extract_trial_summary

OUTPUT_DIR = Path(__file__).parent.parent / "data" / "raw_trials"
COND_QUERY = "cancer OR neoplasm OR carcinoma OR leukemia OR lymphoma OR melanoma"
OPEN_STATUSES = {"RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION"}


class SyncError(RuntimeError):
    """Raised when any state or batch recheck fails after retries."""


def _state_filter_expr(state: str, since_date: Optional[str] = None) -> str:
    quoted = f'"{state}"' if " " in state else state
    expr = f"AREA[LocationState]{quoted}"
    if since_date:
        expr += f" AND AREA[LastUpdatePostDate]RANGE[{since_date},MAX]"
    return expr


def _request_with_backoff(
    url: str,
    params: dict[str, Any],
    timeout: float = 45.0,
    max_retries: int = 5,
    base_delay: float = 1.5,
    http_get: Callable[..., Any] = requests.get,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    last_exc: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = http_get(url, params=params, timeout=timeout)
            if resp.status_code in (429, 500, 502, 503, 504):
                retry_after = resp.headers.get("Retry-After") if hasattr(resp, "headers") else None
                delay = float(retry_after) if (retry_after and str(retry_after).isdigit()) else base_delay * (2 ** (attempt - 1))
                last_exc = RuntimeError(f"HTTP {resp.status_code}")
                if attempt < max_retries:
                    print(f"    Retry {attempt}/{max_retries - 1} after HTTP {resp.status_code} (sleep {delay:.1f}s)...", flush=True)
                    sleep_fn(delay)
                    continue
                resp.raise_for_status()
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_exc = exc
            if attempt >= max_retries:
                break
            delay = base_delay * (2 ** (attempt - 1))
            print(f"    Retry {attempt}/{max_retries - 1} after {type(exc).__name__}: {exc} (sleep {delay:.1f}s)...", flush=True)
            sleep_fn(delay)
    raise SyncError(f"ClinicalTrials.gov request failed after {max_retries} attempts: {last_exc}") from last_exc


def fetch_state_trials(
    state: str,
    since_date: Optional[str] = None,
    page_size: int = 1000,
    max_pages: Optional[int] = None,
    http_get: Callable[..., Any] = requests.get,
    sleep_fn: Callable[[float], None] = time.sleep,
    page_delay: float = 0.25,
) -> list[dict[str, Any]]:
    """Fetch ALL oncology trials for `state` (no page cap when max_pages is None)."""
    studies: list[dict[str, Any]] = []
    page_token: Optional[str] = None
    pages = 0

    while True:
        if max_pages is not None and pages >= max_pages:
            break
        params: dict[str, Any] = {
            "query.cond": COND_QUERY,
            "filter.advanced": _state_filter_expr(state, since_date=since_date),
            "pageSize": page_size,
            "format": "json",
        }
        if page_token:
            params["pageToken"] = page_token

        data = _request_with_backoff(
            API_BASE,
            params=params,
            http_get=http_get,
            sleep_fn=sleep_fn,
        )
        batch = data.get("studies", [])
        studies.extend(batch)
        pages += 1
        page_token = data.get("nextPageToken")
        if not page_token or not batch:
            break
        if page_delay > 0:
            sleep_fn(page_delay)

    return studies


def recheck_trial_ids(
    nct_ids: list[str],
    batch_size: int = 100,
    http_get: Callable[..., Any] = requests.get,
    sleep_fn: Callable[[float], None] = time.sleep,
    batch_delay: float = 0.2,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Batch-recheck stored NCT IDs using filter.ids.

    Returns (found_summaries_by_id, missing_ids_not_returned).
    Any missing IDs may have been removed from ClinicalTrials.gov.
    """
    unique_ids = sorted({nid.upper().strip() for nid in nct_ids if nid and nid.upper().startswith("NCT")})
    found: dict[str, dict[str, Any]] = {}
    missing: list[str] = []

    for i in range(0, len(unique_ids), batch_size):
        batch = unique_ids[i : i + batch_size]
        params = {
            "filter.ids": ",".join(batch),
            "pageSize": batch_size,
            "format": "json",
        }
        data = _request_with_backoff(
            API_BASE,
            params=params,
            http_get=http_get,
            sleep_fn=sleep_fn,
        )
        seen_in_batch: set[str] = set()
        for study in data.get("studies", []):
            summary = extract_trial_summary(study)
            nid = (summary.get("nct_id") or "").upper()
            if nid:
                found[nid] = summary
                seen_in_batch.add(nid)
        for nid in batch:
            if nid not in seen_in_batch:
                missing.append(nid)
        if batch_delay > 0 and i + batch_size < len(unique_ids):
            sleep_fn(batch_delay)
        if (i // batch_size + 1) % 20 == 0 or i + batch_size >= len(unique_ids):
            print(f"    Rechecked {min(i + batch_size, len(unique_ids))}/{len(unique_ids)} stored IDs...", flush=True)

    return found, missing


def _load_existing_summaries(raw_dir: Path) -> dict[str, dict[str, Any]]:
    existing: dict[str, dict[str, Any]] = {}
    for p in raw_dir.glob("NCT*.json"):
        try:
            data = json.loads(p.read_text())
            nid = (data.get("nct_id") or p.stem).upper()
            existing[nid] = data
        except Exception:
            continue
    return existing


def _compute_since_date(meta: dict[str, Any], days_override: Optional[int], overlap_days: int) -> str:
    if days_override is not None:
        return (datetime.now(timezone.utc) - timedelta(days=days_override)).strftime("%Y-%m-%d")
    last_sync_raw = meta.get("last_successful_sync") or meta.get("last_incremental_sync")
    if last_sync_raw:
        try:
            dt = datetime.fromisoformat(str(last_sync_raw).replace("Z", "+00:00"))
            return (dt - timedelta(days=overlap_days)).strftime("%Y-%m-%d")
        except ValueError:
            pass
    # Safe fallback if no prior sync metadata exists
    return (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")


def run_sync(
    output_dir: Path = OUTPUT_DIR,
    full: bool = False,
    days: Optional[int] = None,
    overlap_days: int = 3,
    max_pages: Optional[int] = None,
    states: list[str] = TARGET_STATES,
    recheck_all: Optional[bool] = None,
    http_get: Callable[..., Any] = requests.get,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Run full or incremental sync atomically. Raises SyncError on ANY failure."""
    output_dir.mkdir(parents=True, exist_ok=True)
    meta_path = output_dir / "collection_metadata.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}

    existing = _load_existing_summaries(output_dir)
    since_date = None if full else _compute_since_date(meta, days_override=days, overlap_days=overlap_days)
    mode_label = "FULL REFRESH" if full else f"INCREMENTAL (since {since_date}, {overlap_days}d overlap)"
    print(f"TrialScope DE — {mode_label} across {', '.join(states)}", flush=True)

    staged: dict[str, dict[str, Any]] = {}
    state_counts: dict[str, int] = {}

    # 1. Fetch all states (fail fast on any error after retries — NEVER skip a state)
    for state in states:
        print(f"  Fetching {state}...", flush=True)
        studies = fetch_state_trials(
            state,
            since_date=since_date,
            max_pages=max_pages,
            http_get=http_get,
            sleep_fn=sleep_fn,
        )
        state_counts[state] = len(studies)
        for study in studies:
            summary = extract_trial_summary(study)
            nid = (summary.get("nct_id") or "").upper()
            if nid:
                staged[nid] = summary
        print(f"    -> {len(studies):,} records ({len(staged):,} unique staged)", flush=True)

    # 2. Recheck stored NCT IDs not already refreshed above
    should_recheck_all = full if recheck_all is None else recheck_all
    if should_recheck_all:
        ids_to_recheck = [nid for nid in existing if nid not in staged]
    else:
        ids_to_recheck = [
            nid for nid, data in existing.items()
            if nid not in staged and (data.get("overall_status") or "").upper() in OPEN_STATUSES
        ]

    rechecked_updated = 0
    marked_removed = 0
    status_changes: list[dict[str, str]] = []

    if ids_to_recheck:
        scope = "ALL stored" if should_recheck_all else "open/active stored"
        print(f"  Rechecking {len(ids_to_recheck):,} {scope} NCT IDs via filter.ids...", flush=True)
        found, missing = recheck_trial_ids(
            ids_to_recheck,
            http_get=http_get,
            sleep_fn=sleep_fn,
        )
        for nid, summary in found.items():
            old_st = (existing.get(nid, {}).get("overall_status") or "").upper()
            new_st = (summary.get("overall_status") or "").upper()
            if old_st and new_st and old_st != new_st:
                status_changes.append({"nct_id": nid, "from": old_st, "to": new_st})
            staged[nid] = summary
            rechecked_updated += 1
        for nid in missing:
            old_data = dict(existing[nid])
            old_st = (old_data.get("overall_status") or "").upper()
            if old_st != "REMOVED":
                status_changes.append({"nct_id": nid, "from": old_st or "UNKNOWN", "to": "REMOVED"})
                old_data["overall_status"] = "REMOVED"
                old_data["why_stopped"] = old_data.get("why_stopped") or "Study not returned by ClinicalTrials.gov API during recheck."
                staged[nid] = old_data
                marked_removed += 1

    # Track status changes for state-fetched trials too
    for nid, summary in staged.items():
        if nid in existing:
            old_st = (existing[nid].get("overall_status") or "").upper()
            new_st = (summary.get("overall_status") or "").upper()
            if old_st and new_st and old_st != new_st and not any(c["nct_id"] == nid for c in status_changes):
                status_changes.append({"nct_id": nid, "from": old_st, "to": new_st})

    # 3. Commit atomically only after ALL network calls succeeded
    added = 0
    updated = 0
    for nid, summary in staged.items():
        out_path = output_dir / f"{nid}.json"
        tmp_path = output_dir / f".{nid}.json.tmp"
        is_new = nid not in existing
        tmp_path.write_text(json.dumps(summary))
        tmp_path.replace(out_path)
        if is_new:
            added += 1
        else:
            updated += 1

    now_iso = datetime.now(timezone.utc).isoformat()
    meta["last_successful_sync"] = now_iso
    meta["last_incremental_sync"] = now_iso
    meta["last_sync_mode"] = "full" if full else "incremental"
    meta["last_sync_since"] = since_date
    meta["last_sync_added"] = added
    meta["last_sync_updated"] = updated
    meta["last_sync_rechecked"] = rechecked_updated
    meta["last_sync_marked_removed"] = marked_removed
    meta["last_sync_status_changes"] = len(status_changes)
    meta["last_sync_state_counts"] = state_counts
    if full:
        meta["last_full_refresh_at"] = now_iso
    meta["total_trials"] = len(list(output_dir.glob("NCT*.json")))

    tmp_meta = output_dir / ".collection_metadata.json.tmp"
    tmp_meta.write_text(json.dumps(meta, indent=2))
    tmp_meta.replace(meta_path)

    print(
        f"\nSync complete! Mode={meta['last_sync_mode']} | Added={added:,} | Updated={updated:,} "
        f"| Rechecked={rechecked_updated:,} | Removed={marked_removed:,} "
        f"| StatusChanges={len(status_changes):,} | TotalFiles={meta['total_trials']:,}",
        flush=True,
    )
    return {
        **meta,
        "status_changes_sample": status_changes[:20],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Reliable ClinicalTrials.gov v2 sync (DE, MD, PA, NJ)")
    parser.add_argument("--full", action="store_true", help="Full refresh of all 4 states + recheck all stored IDs")
    parser.add_argument("--days", type=int, default=None, help="Override lookback days for incremental sync")
    parser.add_argument("--overlap-days", type=int, default=3, help="Overlap days subtracted from last successful sync")
    parser.add_argument("--max-pages", type=int, default=None, help="Optional page cap per state (default: none)")
    parser.add_argument("--recheck-all", action="store_true", help="Force rechecking all stored NCT IDs even in incremental mode")
    args = parser.parse_args()

    try:
        run_sync(
            full=args.full,
            days=args.days,
            overlap_days=args.overlap_days,
            max_pages=args.max_pages,
            recheck_all=True if args.recheck_all else None,
        )
    except SyncError as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
