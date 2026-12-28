"""
sync_trials_incremental.py — Incremental sync from ClinicalTrials.gov API v2
for Delaware + corridor (MD/PA/NJ) oncology trials.

Designed to run locally or on a weekly GitHub Actions cron so TrialScope DE
stays continuously up to date at $0 cost.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from collect_trials import API_BASE, TARGET_STATES, extract_trial_summary

OUTPUT_DIR = Path(__file__).parent.parent / "data" / "raw_trials"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def fetch_updated_trials(state: str, since_date: str, max_pages: int = 10) -> list[dict]:
    """Fetch oncology trials updated since `since_date` (YYYY-MM-DD) in `state`."""
    studies: list[dict] = []
    page_token: str | None = None
    pages = 0

    while pages < max_pages:
        params = {
            "query.cond": "cancer OR neoplasm OR carcinoma OR leukemia OR lymphoma OR melanoma",
            "query.locn": state,
            "filter.advanced": f"AREA[LastUpdatePostDate]RANGE[{since_date},MAX]",
            "pageSize": 100,
            "format": "json",
        }
        if page_token:
            params["pageToken"] = page_token

        resp = requests.get(API_BASE, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        batch = data.get("studies", [])
        studies.extend(batch)
        pages += 1
        page_token = data.get("nextPageToken")
        if not page_token or not batch:
            break
        time.sleep(0.35)

    return studies


def main() -> None:
    parser = argparse.ArgumentParser(description="Incremental ClinicalTrials.gov v2 sync")
    parser.add_argument("--days", type=int, default=30, help="Look back N days for updated trials")
    parser.add_argument("--max-pages", type=int, default=5, help="Max API pages per state")
    args = parser.parse_args()

    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%d")
    print(f"TrialScope DE — Incremental sync for updates since {since}")

    updated = 0
    added = 0
    seen: set[str] = set()

    for state in TARGET_STATES:
        print(f"  Checking {state}...")
        try:
            studies = fetch_updated_trials(state, since, max_pages=args.max_pages)
        except Exception as exc:
            print(f"    WARN: failed for {state}: {exc}")
            continue

        for study in studies:
            summary = extract_trial_summary(study)
            nct_id = summary.get("nct_id", "")
            if not nct_id or nct_id in seen:
                continue
            seen.add(nct_id)
            out_path = OUTPUT_DIR / f"{nct_id}.json"
            if out_path.exists():
                updated += 1
            else:
                added += 1
            out_path.write_text(json.dumps(summary, indent=2))
        print(f"    Retrieved {len(studies)} studies ({len(seen)} unique so far)")

    meta_path = OUTPUT_DIR / "collection_metadata.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    meta["last_incremental_sync"] = datetime.now(timezone.utc).isoformat()
    meta["last_sync_added"] = added
    meta["last_sync_updated"] = updated
    meta["total_trials"] = len(list(OUTPUT_DIR.glob("NCT*.json")))
    meta_path.write_text(json.dumps(meta, indent=2))
    print(f"\nSync complete! Added: {added}, Updated: {updated}, Total files: {meta['total_trials']}")


if __name__ == "__main__":
    main()
