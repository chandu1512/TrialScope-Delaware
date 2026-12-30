"""FastAPI route definitions for TrialScope Delaware v2."""

from __future__ import annotations

import json
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.config import settings
from app.models.schemas import AskRequest, AskResponse, MatchResponse, PatientProfile
from app.services.db import (
    get_drug_detail,
    get_drugs_list,
    get_epidemiology_payload,
    get_freshness_info,
    get_stats_payload,
    get_trial_detail,
    search_trials_structured,
)
from app.services.eligibility import match_patient_to_trials
from app.services.live_ctgov import (
    CLOSED_STATUSES,
    apply_live_overlay_to_card,
    fetch_live_batch,
    format_live_note,
    live_record_to_card,
    search_live_missing_recruiting,
)
from app.services.rag import answer_question, stream_answer

router = APIRouter()


@router.get("/api/health")
@router.get("/health")
def health():
    stats = get_stats_payload()
    fresh = get_freshness_info()
    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "vectors": stats["totals"]["chunks"],
        "trials": stats["totals"]["trials"],
        "de_trials": stats["totals"]["de_trials"],
        "llm_provider": stats["llm_provider"],
        "built_at": fresh["built_at"],
        "last_sync_at": fresh["last_sync_at"],
        "newest_trial_update": fresh["newest_trial_update"],
        "data_age_days": fresh["data_age_days"],
        "is_stale": fresh["is_stale"],
        "db_sha256": fresh["db_sha256"],
    }


@router.get("/api/stats")
def stats():
    return get_stats_payload()


@router.post("/api/ask", response_model=AskResponse)
@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest):
    return answer_question(req)


@router.post("/api/ask/stream")
def ask_stream(req: AskRequest):
    return StreamingResponse(
        stream_answer(req),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/api/trials")
def list_trials(
    q: str = Query(default="", max_length=200),
    status: str = Query(default=""),
    de_only: bool = Query(default=False),
    state: str = Query(default=""),
    cancer_type: str = Query(default=""),
    biomarker: str = Query(default=""),
    phase: str = Query(default=""),
    county: str = Query(default=""),
    zip_code: Optional[str] = Query(default=None),
    max_miles: Optional[float] = Query(default=None, ge=1, le=500),
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    out = search_trials_structured(
        q=q,
        status=status,
        de_only=de_only,
        state=state,
        cancer_type=cancer_type,
        biomarker=biomarker,
        phase=phase,
        county=county,
        zip_code=zip_code,
        max_miles=max_miles,
        limit=limit,
        offset=offset,
    )
    fresh = get_freshness_info()
    snapshot_date = fresh["newest_trial_update"]
    items = out.get("items") or []
    nct_ids = [c["nct_id"] for c in items]

    live_res = fetch_live_batch(nct_ids)
    checked_live = bool(live_res["ok"])
    checked_live_at = live_res["checked_live_at"] if checked_live else None
    live_records = live_res["records"]

    updated_items = []
    wants_open_only = status.upper() in ("RECRUITING", "ENROLLING_BY_INVITATION")
    dropped_closed = 0
    for c in items:
        rec = live_records.get(c["nct_id"])
        if rec and checked_live:
            c = apply_live_overlay_to_card(c, rec, zip_code=zip_code, de_only=de_only)
            if wants_open_only and (c.get("status") or "").upper() in CLOSED_STATUSES:
                dropped_closed += 1
                continue
        updated_items.append(c)

    # Small privacy-safe live search for newly posted recruiting trials missing from DB
    if checked_live and wants_open_only and cancer_type and offset == 0:
        search_state = "Delaware" if de_only else (state or "Delaware")
        disc = search_live_missing_recruiting(
            cancer_types=[cancer_type],
            biomarkers=[biomarker] if biomarker else [],
            state=search_state,
            exclude_ids={c["nct_id"] for c in updated_items},
            limit=3,
        )
        if disc["ok"]:
            for rec in disc["items"]:
                updated_items.insert(0, live_record_to_card(rec, zip_code=zip_code, de_only=de_only))

    out["items"] = updated_items[:limit]
    out["checked_live"] = checked_live
    out["checked_live_at"] = checked_live_at
    out["snapshot_date"] = snapshot_date
    out["dropped_closed_count"] = dropped_closed
    out["live_status_note"] = format_live_note(checked_live, checked_live_at, snapshot_date)
    return out


@router.get("/api/trials/{nct_id}")
def trial_detail(nct_id: str, zip_code: Optional[str] = Query(default=None)):
    detail = get_trial_detail(nct_id, zip_code=zip_code)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Trial {nct_id} not found")
    return detail


@router.get("/api/trials/{nct_id}/live")
def trial_live_status(nct_id: str):
    """Real-time proxy to ClinicalTrials.gov v2 API for live status & contact details."""
    clean_id = nct_id.upper().strip()
    if not clean_id.startswith("NCT"):
        raise HTTPException(status_code=400, detail="Invalid NCT ID format")
    try:
        resp = httpx.get(
            f"https://clinicaltrials.gov/api/v2/studies/{clean_id}",
            timeout=10.0,
        )
        if resp.status_code == 404:
            raise HTTPException(status_code=404, detail="Study not found on ClinicalTrials.gov")
        resp.raise_for_status()
        data = resp.json()
        p = data.get("protocolSection", {})
        status_mod = p.get("statusModule", {})
        contacts = p.get("contactsLocationsModule", {})
        central = contacts.get("centralContacts", [])
        de_sites = [
            {
                "facility": l.get("facility", ""),
                "city": l.get("city", ""),
                "status": l.get("status", ""),
                "contacts": l.get("contacts", [])[:2],
            }
            for l in contacts.get("locations", [])
            if (l.get("state") or "").lower() == "delaware"
        ]
        return {
            "nct_id": clean_id,
            "overall_status": status_mod.get("overallStatus"),
            "last_update_post_date": status_mod.get("lastUpdatePostDateStruct", {}).get("date"),
            "why_stopped": status_mod.get("whyStopped"),
            "central_contacts": central[:3],
            "delaware_sites": de_sites,
            "has_results": bool(data.get("hasResults")),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ClinicalTrials.gov live lookup unavailable: {exc}")


@router.post("/api/match", response_model=MatchResponse)
def match_trials(profile: PatientProfile):
    return match_patient_to_trials(profile)


@router.get("/api/drugs")
def drugs():
    return {"items": get_drugs_list()}


@router.get("/api/drugs/{name}")
def drug_detail(name: str):
    d = get_drug_detail(name)
    if not d:
        raise HTTPException(status_code=404, detail=f"Drug '{name}' not found")
    return d


@router.get("/api/epidemiology")
def epidemiology():
    return get_epidemiology_payload()


@router.get("/api/evals")
def evals():
    if not settings.EVAL_RESULTS_PATH.exists():
        return {"available": False, "message": "Eval benchmark has not been run yet."}
    data = json.loads(settings.EVAL_RESULTS_PATH.read_text())
    return {"available": True, **data}
