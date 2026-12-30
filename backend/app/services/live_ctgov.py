"""
live_ctgov.py — Real-time ClinicalTrials.gov v2 verification & discovery layer.

Safety & Privacy Guarantees:
- Batch lookup uses ONE `filter.ids` API call (chunks of 100 max) with ~3s timeout.
- 15-minute in-memory TTL cache + gentle rate-limit spacing between outbound calls.
- Live discovery search sends ONLY structured (cancer_type, biomarker, state) —
  NEVER age, ZIP code, ECOG, sex, prior treatments, or patient free text!
- If ClinicalTrials.gov is unreachable/times out, returns ok=False and NEVER fakes
  a "Checked live" timestamp.
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import httpx

from app.utils.geo import classify_de_county, haversine_miles, resolve_coords

API_BASE = "https://clinicaltrials.gov/api/v2/studies"
TARGET_STATES = ("Delaware", "Maryland", "Pennsylvania", "New Jersey")
CLOSED_STATUSES = {
    "TERMINATED",
    "WITHDRAWN",
    "SUSPENDED",
    "COMPLETED",
    "ACTIVE_NOT_RECRUITING",
    "NO_LONGER_AVAILABLE",
    "TEMPORARILY_NOT_AVAILABLE",
    "REMOVED",
}
OPEN_STATUSES = {"RECRUITING", "ENROLLING_BY_INVITATION"}

LIVE_CACHE_TTL_S = 15 * 60  # 15 minutes
LIVE_TIMEOUT_S = 3.0
MIN_CALL_SPACING_S = 0.15

_lock = threading.Lock()
_trial_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_search_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_last_call_ts: float = 0.0

# Whitelist of allowed structured oncology terms for outbound live search (privacy guard)
ALLOWED_CANCER_TERMS: dict[str, str] = {
    "breast": "breast cancer",
    "lung": "lung cancer",
    "colorectal": "colorectal cancer",
    "prostate": "prostate cancer",
    "melanoma": "melanoma",
    "pancreatic": "pancreatic cancer",
    "ovarian": "ovarian cancer",
    "leukemia": "leukemia",
    "lymphoma": "lymphoma",
    "bladder": "bladder cancer",
    "kidney": "kidney cancer",
    "liver": "liver cancer",
    "brain": "brain cancer",
    "head & neck": "head and neck cancer",
    "thyroid": "thyroid cancer",
    "endometrial": "endometrial cancer",
    "gastric": "gastric cancer",
    "pediatric": "pediatric cancer",
}

ALLOWED_BIOMARKER_TERMS: dict[str, str] = {
    "tnbc": "triple negative",
    "her2+": "HER2",
    "hr+/er+": "ER positive",
    "brca1/2": "BRCA",
    "egfr": "EGFR",
    "kras": "KRAS",
    "alk": "ALK",
    "ros1": "ROS1",
    "braf": "BRAF",
    "pd-l1/pd-1": "PD-1 OR PD-L1",
    "msi-h/dmmr": "MSI-H OR dMMR",
    "pik3ca": "PIK3CA",
}


def clear_live_cache() -> None:
    """Clear in-memory live caches (useful for tests)."""
    global _last_call_ts
    with _lock:
        _trial_cache.clear()
        _search_cache.clear()
        _last_call_ts = 0.0


def _is_live_disabled() -> bool:
    return os.getenv("DISABLE_LIVE_CTGOV", "").strip().lower() in {"1", "true", "yes"}


def _rate_limit_wait() -> None:
    global _last_call_ts
    with _lock:
        now = time.monotonic()
        wait = MIN_CALL_SPACING_S - (now - _last_call_ts)
        if wait > 0:
            time.sleep(wait)
        _last_call_ts = time.monotonic()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def format_live_note(
    checked_live: bool,
    checked_live_at: Optional[str],
    snapshot_date: Optional[str],
) -> str:
    if checked_live and checked_live_at:
        return f"Checked live at {checked_live_at}"
    date_str = snapshot_date or "unknown date"
    return f"Not checked live, data from {date_str}"


def _split_eligibility(criteria: str) -> tuple[str, str]:
    if not criteria:
        return "", ""
    m = re.search(r"(?:^|\n)\s*exclusion criteria\s*:?", criteria, re.I)
    if m:
        return criteria[: m.start()].strip(), criteria[m.start() :].strip()
    return criteria.strip(), ""


def _parse_live_study(study: dict[str, Any], checked_at: str) -> dict[str, Any]:
    p = study.get("protocolSection", {})
    ident = p.get("identificationModule", {})
    status_mod = p.get("statusModule", {})
    desc = p.get("descriptionModule", {})
    design = p.get("designModule", {})
    elig = p.get("eligibilityModule", {})
    contacts = p.get("contactsLocationsModule", {})
    arms = p.get("armsInterventionsModule", {})
    sponsor_mod = p.get("sponsorCollaboratorsModule", {})
    conds = p.get("conditionsModule", {}).get("conditions", [])

    nct_id = (ident.get("nctId") or "").upper()
    phases = design.get("phases") or []
    phase_disp = " / ".join(ph.replace("PHASE", "Phase ").replace("EARLY_Phase", "Early Phase") for ph in phases) if phases else "N/A"
    elig_raw = elig.get("eligibilityCriteria", "") or ""
    inc_txt, exc_txt = _split_eligibility(elig_raw)

    all_corridor_sites = []
    for loc in contacts.get("locations", []):
        st = loc.get("state", "")
        if st in TARGET_STATES:
            city = loc.get("city", "")
            zip_c = loc.get("zip", "")
            county = classify_de_county(city, zip_c) if st.lower() == "delaware" else None
            coords = resolve_coords(zip_c, city, st)
            all_corridor_sites.append({
                "facility": loc.get("facility", ""),
                "city": city,
                "state": st,
                "zip": zip_c,
                "county": county,
                "status": (loc.get("status") or "").upper(),
                "lat": coords[0] if coords else None,
                "lon": coords[1] if coords else None,
                "contacts": [
                    {"name": c.get("name", ""), "phone": c.get("phone", ""), "email": c.get("email", "")}
                    for c in (loc.get("contacts") or [])[:2]
                ],
            })

    de_sites = [s for s in all_corridor_sites if s["state"].lower() == "delaware"]
    de_statuses = {s["status"] for s in de_sites if s["status"]}
    overall_status = (status_mod.get("overallStatus") or "UNKNOWN").upper()
    de_site_status = (
        "RECRUITING"
        if ("RECRUITING" in de_statuses or (de_sites and overall_status == "RECRUITING" and not de_statuses))
        else (next(iter(de_statuses), overall_status) if de_sites else "")
    )
    de_counties = sorted({s["county"] for s in de_sites if s["county"]})
    states = sorted({s["state"] for s in all_corridor_sites if s["state"]})
    central_contacts = [
        {"name": c.get("name", ""), "phone": c.get("phone", ""), "email": c.get("email", ""), "role": c.get("role", "")}
        for c in (contacts.get("centralContacts") or [])[:3]
    ]
    interventions = [
        {"name": i.get("name", ""), "type": i.get("type", ""), "description": i.get("description", "")}
        for i in (arms.get("interventions") or [])
    ]
    last_updated = (
        status_mod.get("lastUpdatePostDateStruct", {}).get("date", "")
        or status_mod.get("lastUpdateSubmitDate", "")
    )

    return {
        "nct_id": nct_id,
        "title": ident.get("briefTitle", "") or ident.get("officialTitle", ""),
        "official_title": ident.get("officialTitle", ""),
        "summary": desc.get("briefSummary", ""),
        "overall_status": overall_status,
        "why_stopped": status_mod.get("whyStopped", ""),
        "phase": phase_disp,
        "phases": phases,
        "study_type": design.get("studyType", ""),
        "enrollment": design.get("enrollmentInfo", {}).get("count", 0) or 0,
        "conditions": conds,
        "interventions": interventions,
        "sex": elig.get("sex", "ALL"),
        "min_age_raw": elig.get("minimumAge", ""),
        "max_age_raw": elig.get("maximumAge", ""),
        "healthy_volunteers": bool(elig.get("healthyVolunteers", False)),
        "eligibility_raw": elig_raw,
        "inclusion_text": inc_txt,
        "exclusion_text": exc_txt,
        "sponsor": sponsor_mod.get("leadSponsor", {}).get("name", ""),
        "last_updated": last_updated,
        "sites": all_corridor_sites,
        "delaware_sites": de_sites,
        "has_de_site": bool(de_sites),
        "de_site_status": de_site_status,
        "de_counties": de_counties,
        "states": states,
        "central_contacts": central_contacts,
        "has_results": bool(study.get("hasResults")),
        "not_found": False,
        "checked_live": True,
        "checked_live_at": checked_at,
    }


def _build_site_labels(sites: list[dict[str, Any]], origin: Optional[tuple[float, float]] = None, de_only: bool = False) -> tuple[Optional[str], list[str], Optional[float]]:
    filtered = [s for s in sites if (s.get("state") or "").lower() == "delaware"] if de_only else sites
    if not filtered:
        return None, [], None
    enriched = []
    for s in filtered:
        fac = (s.get("facility") or "Clinical Site").strip()
        is_url = fac.lower().startswith(("http://", "https://", "www."))
        if is_url:
            fac = "Multiple / Remote Sites"
        is_generic = is_url or fac.lower() in ("research site", "clinical site", "study site", "multiple / remote sites", "")
        st = (s.get("status") or "").upper()
        label = f"{fac} — {s.get('city', '')}, {s.get('state', '')}"
        if st and st != "RECRUITING":
            label += f" ({st.replace('_', ' ').title()})"
        dist = None
        if origin and s.get("lat") is not None and s.get("lon") is not None:
            dist = haversine_miles(origin, (s["lat"], s["lon"]))
        is_de = (s.get("state") or "").lower() == "delaware"
        is_rec = st == "RECRUITING"
        tier = (
            0 if (is_de and is_rec and not is_generic)
            else 1 if (is_de and is_rec)
            else 2 if (is_rec and not is_generic)
            else 3 if is_rec
            else 4 if (is_de and not is_generic)
            else 5 if is_de
            else 6
        )
        enriched.append((tier, dist if dist is not None else 9999.0, label, dist))
    enriched.sort(key=lambda x: (x[0], x[1]))
    nearest = enriched[0][2]
    nearest_dist = round(enriched[0][3], 1) if enriched[0][3] is not None else None
    top_sites: list[str] = []
    seen: set[str] = set()
    for _, _, lbl, _ in enriched:
        if lbl not in seen:
            seen.add(lbl)
            top_sites.append(lbl)
        if len(top_sites) >= 3:
            break
    return nearest, top_sites, nearest_dist


def live_record_to_card(
    rec: dict[str, Any],
    zip_code: Optional[str] = None,
    score: Optional[float] = None,
    de_only: bool = False,
) -> dict[str, Any]:
    origin = resolve_coords(zip_code=zip_code) if zip_code else None
    nearest, top_sites, dist = _build_site_labels(rec.get("sites") or [], origin=origin, de_only=de_only)
    return {
        "nct_id": rec["nct_id"],
        "title": rec["title"],
        "status": rec["overall_status"],
        "phase": rec.get("phase") or "N/A",
        "cancer_categories": [],
        "biomarkers": [],
        "has_de_site": bool(rec.get("has_de_site")),
        "de_counties": rec.get("de_counties") or [],
        "states": rec.get("states") or [],
        "nearest_site": nearest,
        "top_sites": top_sites,
        "distance_miles": dist,
        "sponsor": rec.get("sponsor") or "",
        "enrollment": rec.get("enrollment") or 0,
        "last_updated": rec.get("last_updated") or "",
        "is_pediatric": False,
        "score": round(score, 4) if score is not None else None,
        "url": f"https://clinicaltrials.gov/study/{rec['nct_id']}",
        "checked_live": bool(rec.get("checked_live")),
        "checked_live_at": rec.get("checked_live_at"),
        "de_site_status": rec.get("de_site_status") or "",
        "why_stopped": rec.get("why_stopped") or "",
        "central_contacts": rec.get("central_contacts") or [],
        "from_live_search": True,
    }


def apply_live_overlay_to_card(
    card: dict[str, Any],
    live_rec: dict[str, Any],
    zip_code: Optional[str] = None,
    de_only: bool = False,
) -> dict[str, Any]:
    """Overlay live ClinicalTrials.gov status, sites, dates, and contacts onto a DB card."""
    out = dict(card)
    out["status"] = live_rec.get("overall_status") or out.get("status")
    if live_rec.get("last_updated"):
        out["last_updated"] = live_rec["last_updated"]
    out["checked_live"] = bool(live_rec.get("checked_live"))
    out["checked_live_at"] = live_rec.get("checked_live_at")
    out["why_stopped"] = live_rec.get("why_stopped") or ""
    out["central_contacts"] = live_rec.get("central_contacts") or []
    if not live_rec.get("not_found"):
        out["has_de_site"] = bool(live_rec.get("has_de_site"))
        out["de_site_status"] = live_rec.get("de_site_status") or ""
        out["de_counties"] = live_rec.get("de_counties") or out.get("de_counties") or []
        out["states"] = live_rec.get("states") or out.get("states") or []
        origin = resolve_coords(zip_code=zip_code) if zip_code else None
        sites = live_rec.get("sites") or []
        if sites:
            nearest, top_sites, dist = _build_site_labels(sites, origin=origin, de_only=de_only)
            out["nearest_site"] = nearest
            out["top_sites"] = top_sites
            out["distance_miles"] = dist
    return out


def fetch_live_batch(
    nct_ids: list[str],
    timeout: float = LIVE_TIMEOUT_S,
    http_get: Optional[Callable[..., Any]] = None,
) -> dict[str, Any]:
    """Batch-fetch current ClinicalTrials.gov records using filter.ids + 15-min cache.

    Returns:
      {
        "ok": bool,
        "records": {NCT_ID: parsed_record, ...},
        "checked_live_at": str | None,
        "cache_hits": int,
        "error": str | None,
      }
    """
    unique_ids = list(dict.fromkeys(nid.upper().strip() for nid in nct_ids if nid and nid.upper().startswith("NCT")))
    if not unique_ids:
        return {"ok": True, "records": {}, "checked_live_at": None, "cache_hits": 0, "error": None}
    if _is_live_disabled() and http_get is None:
        return {"ok": False, "records": {}, "checked_live_at": None, "cache_hits": 0, "error": "live check disabled"}

    now_mono = time.monotonic()
    records: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    cache_hits = 0
    latest_ts: Optional[str] = None

    with _lock:
        for nid in unique_ids:
            entry = _trial_cache.get(nid)
            if entry and (now_mono - entry[0]) < LIVE_CACHE_TTL_S:
                records[nid] = entry[1]
                cache_hits += 1
                latest_ts = entry[1].get("checked_live_at") or latest_ts
            else:
                missing.append(nid)

    if not missing:
        return {
            "ok": True,
            "records": records,
            "checked_live_at": latest_ts or _utc_now_iso(),
            "cache_hits": cache_hits,
            "error": None,
        }

    getter = http_get or httpx.get
    checked_at = _utc_now_iso()
    try:
        for i in range(0, len(missing), 100):
            chunk = missing[i : i + 100]
            _rate_limit_wait()
            resp = getter(
                API_BASE,
                params={
                    "filter.ids": ",".join(chunk),
                    "pageSize": len(chunk),
                    "format": "json",
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            studies = resp.json().get("studies", [])
            seen_in_chunk: set[str] = set()
            now_after = time.monotonic()
            with _lock:
                for study in studies:
                    rec = _parse_live_study(study, checked_at=checked_at)
                    nid = rec["nct_id"]
                    if nid:
                        _trial_cache[nid] = (now_after, rec)
                        records[nid] = rec
                        seen_in_chunk.add(nid)
                for nid in chunk:
                    if nid not in seen_in_chunk:
                        removed = {
                            "nct_id": nid,
                            "overall_status": "REMOVED",
                            "why_stopped": "Study not returned by ClinicalTrials.gov API.",
                            "not_found": True,
                            "checked_live": True,
                            "checked_live_at": checked_at,
                            "sites": [],
                            "delaware_sites": [],
                            "central_contacts": [],
                        }
                        _trial_cache[nid] = (now_after, removed)
                        records[nid] = removed
        return {
            "ok": True,
            "records": records,
            "checked_live_at": checked_at,
            "cache_hits": cache_hits,
            "error": None,
        }
    except Exception as exc:
        # Never fake live status on failure; return whatever valid cached entries existed only if complete,
        # else mark ok=False so callers honestly report "Not checked live, data from [date]"
        return {
            "ok": False,
            "records": records,
            "checked_live_at": None,
            "cache_hits": cache_hits,
            "error": f"{type(exc).__name__}: {exc}",
        }


def build_live_search_params(
    cancer_types: list[str],
    biomarkers: list[str],
    state: str = "Delaware",
    page_size: int = 12,
) -> Optional[dict[str, Any]]:
    """Build strictly privacy-safe query params: ONLY cancer type, biomarker, and state."""
    safe_state = state if state in TARGET_STATES else "Delaware"
    cond_parts: list[str] = []
    for ct in (cancer_types or [])[:2]:
        mapped = ALLOWED_CANCER_TERMS.get(ct.strip().lower())
        if mapped:
            cond_parts.append(mapped)
    if not cond_parts:
        return None

    term_parts: list[str] = []
    for bm in (biomarkers or [])[:2]:
        mapped = ALLOWED_BIOMARKER_TERMS.get(bm.strip().lower())
        if mapped:
            term_parts.append(mapped)

    quoted_state = f'"{safe_state}"' if " " in safe_state else safe_state
    params: dict[str, Any] = {
        "query.cond": " OR ".join(cond_parts),
        "filter.advanced": f"AREA[LocationState]{quoted_state}",
        "filter.overallStatus": "RECRUITING,ENROLLING_BY_INVITATION",
        "sort": "LastUpdatePostDate:desc",
        "pageSize": min(max(1, page_size), 25),
        "format": "json",
    }
    if term_parts:
        params["query.term"] = " OR ".join(term_parts)
    return params


def search_live_missing_recruiting(
    cancer_types: list[str],
    biomarkers: Optional[list[str]] = None,
    state: str = "Delaware",
    exclude_ids: Optional[set[str]] = None,
    limit: int = 4,
    timeout: float = LIVE_TIMEOUT_S,
    http_get: Optional[Callable[..., Any]] = None,
) -> dict[str, Any]:
    """Run a small privacy-safe live search for newly posted recruiting trials missing from DB."""
    if _is_live_disabled() and http_get is None:
        return {"ok": False, "items": [], "checked_live_at": None, "error": "live check disabled"}

    params = build_live_search_params(cancer_types, biomarkers or [], state=state)
    if not params:
        return {"ok": True, "items": [], "checked_live_at": None, "error": None}

    cache_key = (
        params["query.cond"],
        params.get("query.term", ""),
        params["filter.advanced"],
    )
    now_mono = time.monotonic()
    with _lock:
        entry = _search_cache.get(cache_key)
        if entry and (now_mono - entry[0]) < LIVE_CACHE_TTL_S:
            excl = {x.upper() for x in (exclude_ids or set())}
            items = [r for r in entry[1] if r["nct_id"] not in excl][:limit]
            ts = entry[1][0].get("checked_live_at") if entry[1] else _utc_now_iso()
            return {"ok": True, "items": items, "checked_live_at": ts, "error": None}

    getter = http_get or httpx.get
    checked_at = _utc_now_iso()
    try:
        _rate_limit_wait()
        resp = getter(API_BASE, params=params, timeout=timeout)
        resp.raise_for_status()
        studies = resp.json().get("studies", [])
        parsed = [_parse_live_study(s, checked_at=checked_at) for s in studies]
        now_after = time.monotonic()
        with _lock:
            _search_cache[cache_key] = (now_after, parsed)
            for rec in parsed:
                if rec["nct_id"]:
                    _trial_cache[rec["nct_id"]] = (now_after, rec)
        excl = {x.upper() for x in (exclude_ids or set())}
        items = [r for r in parsed if r["nct_id"] not in excl][:limit]
        return {"ok": True, "items": items, "checked_live_at": checked_at, "error": None}
    except Exception as exc:
        return {"ok": False, "items": [], "checked_live_at": None, "error": f"{type(exc).__name__}: {exc}"}
