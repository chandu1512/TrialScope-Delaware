"""Unit tests for sync pagination, partial failure, status changes, live checks,
timeout fallback, 15-minute cache, privacy guards, stale warnings, and quality gates.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(BACKEND_ROOT / "scripts"))

from app.services import db as db_service
from app.services import live_ctgov
from sync_and_rebuild import validate_quality_gates
from sync_trials_incremental import SyncError, fetch_state_trials, recheck_trial_ids, run_sync


class _FakeResp:
    def __init__(self, payload: dict, status_code: int = 200, headers: dict | None = None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=httpx.Request("GET", "https://clinicaltrials.gov/api/v2/studies"),
                response=httpx.Response(self.status_code),
            )

    def json(self) -> dict:
        return self._payload


def _make_study(nct_id: str, status: str = "RECRUITING", updated: str = "2026-12-28", state: str = "Delaware") -> dict:
    return {
        "protocolSection": {
            "identificationModule": {"nctId": nct_id, "briefTitle": f"Trial {nct_id}"},
            "statusModule": {
                "overallStatus": status,
                "lastUpdatePostDateStruct": {"date": updated},
            },
            "designModule": {"phases": ["PHASE3"], "studyType": "INTERVENTIONAL"},
            "conditionsModule": {"conditions": ["Breast Cancer"]},
            "eligibilityModule": {"sex": "ALL", "minimumAge": "18 Years", "eligibilityCriteria": "Inclusion Criteria:\nAdult patients."},
            "contactsLocationsModule": {
                "locations": [
                    {"facility": "Helen F Graham Cancer Center", "city": "Newark", "state": state, "zip": "19713", "status": status}
                ]
            },
        },
        "hasResults": False,
    }


def test_pagination_no_page_cap():
    """fetch_state_trials follows nextPageToken across > 5 pages with no cap."""
    calls: list[dict] = []

    def fake_get(url, params=None, timeout=30):
        calls.append(dict(params or {}))
        tok = (params or {}).get("pageToken")
        idx = int(tok) if tok else 0
        next_tok = str(idx + 1) if idx < 6 else None
        payload = {"studies": [_make_study(f"NCT0000000{idx}")]}
        if next_tok:
            payload["nextPageToken"] = next_tok
        return _FakeResp(payload)

    studies = fetch_state_trials(
        "Delaware",
        since_date=None,
        max_pages=None,
        http_get=fake_get,
        sleep_fn=lambda _: None,
        page_delay=0.0,
    )
    assert len(studies) == 7
    assert len(calls) == 7
    assert 'AREA[LocationState]Delaware' in calls[0]["filter.advanced"]


def test_partial_failure_aborts_without_modifying_existing_files(tmp_path):
    """If ANY state fails after retries, run_sync raises SyncError and keeps last good files untouched."""
    existing_file = tmp_path / "NCT00001111.json"
    original_data = {"nct_id": "NCT00001111", "overall_status": "RECRUITING", "last_updated": "2026-12-01"}
    existing_file.write_text(json.dumps(original_data))

    def fake_get(url, params=None, timeout=30):
        adv = (params or {}).get("filter.advanced", "")
        if "Maryland" in adv:
            raise ConnectionError("network failure")
        return _FakeResp({"studies": [_make_study("NCT00002222", state="Delaware")]})

    with pytest.raises(SyncError):
        run_sync(
            output_dir=tmp_path,
            full=True,
            states=["Delaware", "Maryland"],
            http_get=fake_get,
            sleep_fn=lambda _: None,
        )

    assert json.loads(existing_file.read_text()) == original_data
    assert not (tmp_path / "NCT00002222.json").exists()


def test_status_changes_and_removed_detection(tmp_path):
    """Rechecking stored NCT IDs detects TERMINATED transitions and marks missing IDs REMOVED."""
    t_term = tmp_path / "NCT00001001.json"
    t_rem = tmp_path / "NCT00001002.json"
    t_term.write_text(json.dumps({"nct_id": "NCT00001001", "overall_status": "RECRUITING", "last_updated": "2026-01-01"}))
    t_rem.write_text(json.dumps({"nct_id": "NCT00001002", "overall_status": "RECRUITING", "last_updated": "2026-01-01"}))

    def fake_get(url, params=None, timeout=30):
        if "filter.ids" in (params or {}):
            # Return NCT00001001 as TERMINATED, omit NCT00001002 (removed)
            return _FakeResp({"studies": [_make_study("NCT00001001", status="TERMINATED", updated="2026-12-20")]})
        return _FakeResp({"studies": []})

    stats = run_sync(
        output_dir=tmp_path,
        full=True,
        states=["Delaware"],
        http_get=fake_get,
        sleep_fn=lambda _: None,
    )
    assert stats["last_sync_status_changes"] == 2
    assert stats["last_sync_marked_removed"] == 1
    assert json.loads(t_term.read_text())["overall_status"] == "TERMINATED"
    assert json.loads(t_rem.read_text())["overall_status"] == "REMOVED"


def test_recheck_trial_ids_reports_missing():
    def fake_get(url, params=None, timeout=30):
        return _FakeResp({"studies": [_make_study("NCT11111111", status="WITHDRAWN")]})

    found, missing = recheck_trial_ids(
        ["NCT11111111", "NCT22222222"],
        http_get=fake_get,
        sleep_fn=lambda _: None,
        batch_delay=0.0,
    )
    assert found["NCT11111111"]["overall_status"] == "WITHDRAWN"
    assert missing == ["NCT22222222"]


def test_live_batch_timeout_falls_back_honestly():
    """Timeout must return ok=False and never fabricate a live timestamp."""
    live_ctgov.clear_live_cache()

    def timeout_get(url, params=None, timeout=3.0):
        raise httpx.ReadTimeout("timed out after 3s")

    res = live_ctgov.fetch_live_batch(["NCT05929768"], timeout=3.0, http_get=timeout_get)
    assert res["ok"] is False
    assert res["checked_live_at"] is None
    assert "ReadTimeout" in res["error"]
    note = live_ctgov.format_live_note(False, None, "2026-12-29")
    assert note == "Not checked live, data from 2026-12-29"


def test_live_batch_cache_hit_and_ttl_expiry():
    """Second fetch within 15 min hits cache; expired entry re-queries API."""
    live_ctgov.clear_live_cache()
    calls = 0

    def fake_get(url, params=None, timeout=3.0):
        nonlocal calls
        calls += 1
        return _FakeResp({"studies": [_make_study("NCT05929768", status="RECRUITING", updated="2026-12-29")]})

    first = live_ctgov.fetch_live_batch(["NCT05929768"], http_get=fake_get)
    assert first["ok"] is True
    assert calls == 1
    assert first["cache_hits"] == 0

    second = live_ctgov.fetch_live_batch(["NCT05929768"], http_get=fake_get)
    assert second["ok"] is True
    assert calls == 1
    assert second["cache_hits"] == 1

    # Simulate cache entry older than 15 minutes
    with live_ctgov._lock:
        ts, rec = live_ctgov._trial_cache["NCT05929768"]
        live_ctgov._trial_cache["NCT05929768"] = (ts - live_ctgov.LIVE_CACHE_TTL_S - 5, rec)

    third = live_ctgov.fetch_live_batch(["NCT05929768"], http_get=fake_get)
    assert third["ok"] is True
    assert calls == 2


def test_privacy_guard_only_sends_cancer_biomarker_state():
    """Outbound live search MUST NOT transmit free text, age, ZIP code, or unwhitelisted terms."""
    params = live_ctgov.build_live_search_params(
        cancer_types=["Breast", "secret patient note age 48 zip 19713"],
        biomarkers=["TNBC", "my phone 302-555-1212"],
        state="Delaware",
    )
    assert params is not None
    serialized = json.dumps(params).lower()
    assert "secret" not in serialized
    assert "48" not in serialized
    assert "19713" not in serialized
    assert "302-555-1212" not in serialized
    assert set(params.keys()).issubset({"query.cond", "query.term", "filter.advanced", "filter.overallStatus", "sort", "pageSize", "format"})
    assert "breast" in params["query.cond"].lower()
    assert "delaware" in params["filter.advanced"].lower()

    # Unknown free-text cancer type alone returns None (no outbound call)
    assert live_ctgov.build_live_search_params(["my custom symptom"], [], state="Delaware") is None


def test_stale_data_warning_threshold():
    """is_stale is True strictly when newest_trial_update is more than 3 days old."""
    old_date = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%d")
    fresh_date = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")

    with patch.object(db_service, "get_meta", return_value={"newest_trial_update": old_date, "last_sync_at": "2026-12-25T00:00:00+00:00", "built_at": "2026-12-30T00:00:00+00:00"}):
        info = db_service.get_freshness_info()
        assert info["is_stale"] is True
        assert info["data_age_days"] >= 4

    with patch.object(db_service, "get_meta", return_value={"newest_trial_update": fresh_date, "last_sync_at": "2026-12-30T00:00:00+00:00", "built_at": "2026-12-30T00:00:00+00:00"}):
        info = db_service.get_freshness_info()
        assert info["is_stale"] is False
        assert info["data_age_days"] <= 2


def test_quality_gates_block_bad_builds():
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)

    # >5% drop blocked
    fails = validate_quality_gates(15000, "2026-12-29", baseline_count=16103, today=now)
    assert any("dropped by" in f for f in fails)

    # >7 days old blocked
    fails = validate_quality_gates(16103, "2026-12-20", baseline_count=16103, today=now)
    assert any("exceeding 7-day limit" in f for f in fails)

    # missing/invalid date blocked
    assert validate_quality_gates(16103, "", baseline_count=16103, today=now)
    assert validate_quality_gates(16103, "not-a-date", baseline_count=16103, today=now)

    # Valid build passes
    assert validate_quality_gates(16103, "2026-12-29", baseline_count=16103, today=now) == []
