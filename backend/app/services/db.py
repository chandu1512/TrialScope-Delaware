"""SQLite data access layer for TrialScope Delaware v2."""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any, Optional

from app.config import settings
from app.utils.geo import haversine_miles, resolve_coords

_local = threading.local()


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(str(settings.DB_PATH), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        _local.conn = conn
    return conn


def get_meta() -> dict[str, str]:
    conn = get_conn()
    rows = conn.execute("SELECT key, value FROM meta").fetchall()
    return {r["key"]: r["value"] for r in rows}


def _safe_col(row: sqlite3.Row, col: str, default: Any = None) -> Any:
    try:
        return row[col]
    except (KeyError, IndexError):
        return default


def get_freshness_info() -> dict[str, Any]:
    """Return honest freshness metadata separating built_at, last_sync_at, and newest_trial_update."""
    from datetime import datetime, timezone

    conn = get_conn()
    meta = get_meta()
    newest = meta.get("newest_trial_update") or ""
    if not newest:
        row = conn.execute(
            "SELECT MAX(last_updated) FROM trials WHERE status != 'REMOVED'"
        ).fetchone()
        newest = (row[0] if row and row[0] else "") or ""

    last_sync_at = meta.get("last_sync_at") or None
    built_at = meta.get("built_at") or None

    data_age_days: Optional[int] = None
    if newest:
        try:
            upd_dt = datetime.strptime(newest[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            data_age_days = max(0, (datetime.now(timezone.utc).date() - upd_dt.date()).days)
        except ValueError:
            data_age_days = None

    manifest_path = settings.DATA_DIR / "vercel_db" / "db_manifest.json"
    db_sha256: Optional[str] = None
    if manifest_path.exists():
        try:
            m = json.loads(manifest_path.read_text())
            db_sha256 = (m.get("sha256") or "")[:12] or None
        except Exception:
            pass

    return {
        "built_at": built_at,
        "last_sync_at": last_sync_at,
        "newest_trial_update": newest or None,
        "data_age_days": data_age_days,
        "is_stale": bool(data_age_days is not None and data_age_days > 3),
        "db_sha256": db_sha256,
    }


def _row_to_trial_card(
    row: sqlite3.Row,
    sites: Optional[list[sqlite3.Row]] = None,
    origin: Optional[tuple[float, float]] = None,
    score: Optional[float] = None,
) -> dict[str, Any]:
    nearest_site = None
    distance_miles = None
    top_sites: list[str] = []
    if sites:
        enriched = []
        for s in sites:
            fac = (s["facility"] or "Clinical Site").strip()
            is_url = fac.lower().startswith(("http://", "https://", "www."))
            if is_url:
                fac = "Multiple / Remote Sites"
            is_generic = is_url or fac.lower() in ("research site", "clinical site", "study site", "multiple / remote sites", "")
            s_status = (s["status"] or "").upper()
            label = f"{fac} — {s['city']}, {s['state']}"
            if s_status and s_status != "RECRUITING":
                nice_st = s_status.replace("_", " ").title()
                label += f" ({nice_st})"
            dist = None
            if origin and s["lat"] is not None and s["lon"] is not None:
                dist = haversine_miles(origin, (s["lat"], s["lon"]))
            is_de = (s["state"] or "").lower() == "delaware"
            is_rec = s_status == "RECRUITING"
            # Prioritize open recruiting DE sites first, then open named nearby sites, then DE not-yet-recruiting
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
        nearest_site = enriched[0][2]
        if enriched[0][3] is not None:
            distance_miles = round(enriched[0][3], 1)
        seen_lbl: set[str] = set()
        for _, _, lbl, _ in enriched:
            if lbl not in seen_lbl:
                seen_lbl.add(lbl)
                top_sites.append(lbl)
            if len(top_sites) >= 3:
                break

    raw_contacts = _safe_col(row, "central_contacts", "[]") or "[]"
    try:
        contacts_list = json.loads(raw_contacts) if isinstance(raw_contacts, str) else raw_contacts
    except Exception:
        contacts_list = []

    return {
        "nct_id": row["nct_id"],
        "title": row["title"],
        "status": row["status"],
        "phase": row["phase_display"] or "N/A",
        "cancer_categories": json.loads(row["cancer_categories"] or "[]"),
        "biomarkers": json.loads(row["biomarkers"] or "[]"),
        "has_de_site": bool(row["has_de_site"]),
        "de_site_status": _safe_col(row, "de_site_status", "") or "",
        "de_counties": json.loads(row["de_counties"] or "[]"),
        "states": json.loads(row["states"] or "[]"),
        "nearest_site": nearest_site,
        "top_sites": top_sites,
        "distance_miles": distance_miles,
        "sponsor": row["sponsor"] or "",
        "enrollment": row["enrollment"] or 0,
        "last_updated": row["last_updated"] or "",
        "is_pediatric": bool(row["is_pediatric"]),
        "score": round(score, 4) if score is not None else None,
        "url": f"https://clinicaltrials.gov/study/{row['nct_id']}",
        "why_stopped": _safe_col(row, "why_stopped", "") or "",
        "central_contacts": contacts_list,
    }


def fetch_trial_cards(
    nct_ids: list[str],
    zip_code: Optional[str] = None,
    scores: Optional[dict[str, float]] = None,
) -> list[dict[str, Any]]:
    if not nct_ids:
        return []
    conn = get_conn()
    placeholders = ",".join("?" for _ in nct_ids)
    rows = conn.execute(
        f"SELECT * FROM trials WHERE nct_id IN ({placeholders})", nct_ids
    ).fetchall()
    row_map = {r["nct_id"]: r for r in rows}

    site_rows = conn.execute(
        f"SELECT * FROM trial_sites WHERE nct_id IN ({placeholders})", nct_ids
    ).fetchall()
    site_map: dict[str, list[sqlite3.Row]] = {}
    for sr in site_rows:
        site_map.setdefault(sr["nct_id"], []).append(sr)

    origin = resolve_coords(zip_code=zip_code) if zip_code else None
    cards = []
    for nid in nct_ids:
        if nid in row_map:
            cards.append(
                _row_to_trial_card(
                    row_map[nid],
                    sites=site_map.get(nid, []),
                    origin=origin,
                    score=(scores or {}).get(nid),
                )
            )
    return cards


def get_trial_detail(nct_id: str, zip_code: Optional[str] = None) -> Optional[dict[str, Any]]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM trials WHERE nct_id = ?", (nct_id.upper().strip(),)
    ).fetchone()
    if not row:
        return None
    nid = row["nct_id"]
    sites = conn.execute("SELECT * FROM trial_sites WHERE nct_id = ?", (nid,)).fetchall()
    intervs = conn.execute(
        "SELECT name, type, description FROM trial_interventions WHERE nct_id = ?", (nid,)
    ).fetchall()
    origin = resolve_coords(zip_code=zip_code) if zip_code else None

    site_list = []
    for s in sites:
        dist = None
        if origin and s["lat"] is not None and s["lon"] is not None:
            dist = round(haversine_miles(origin, (s["lat"], s["lon"])), 1)
        raw_sc = _safe_col(s, "contacts", "[]") or "[]"
        try:
            sc_list = json.loads(raw_sc) if isinstance(raw_sc, str) else raw_sc
        except Exception:
            sc_list = []
        site_list.append({
            "facility": s["facility"],
            "city": s["city"],
            "state": s["state"],
            "zip": s["zip"],
            "county": s["county"],
            "status": s["status"],
            "distance_miles": dist,
            "contacts": sc_list,
        })
    site_list.sort(
        key=lambda x: (
            0 if (x["state"] or "").lower() == "delaware" else 1,
            x["distance_miles"] if x["distance_miles"] is not None else 9999,
        )
    )

    # Related PubMed articles matching first biomarker or primary cancer category
    cats = json.loads(row["cancer_categories"] or "[]")
    related_pubmed = []
    if cats:
        q = cats[0].lower()
        pm_rows = conn.execute(
            "SELECT pmid, title, journal, publication_date, search_category, pubmed_url FROM pubmed_articles WHERE lower(title) LIKE ? ORDER BY publication_date DESC LIMIT 4",
            (f"%{q}%",),
        ).fetchall()
        related_pubmed = [dict(r) for r in pm_rows]

    raw_cc = _safe_col(row, "central_contacts", "[]") or "[]"
    try:
        cc_list = json.loads(raw_cc) if isinstance(raw_cc, str) else raw_cc
    except Exception:
        cc_list = []

    return {
        "nct_id": nid,
        "title": row["title"],
        "official_title": row["official_title"],
        "summary": row["summary"],
        "detailed_description": row["detailed_description"],
        "status": row["status"],
        "phases": json.loads(row["phases"] or "[]"),
        "phase": row["phase_display"],
        "study_type": row["study_type"],
        "enrollment": row["enrollment"],
        "conditions": json.loads(row["conditions"] or "[]"),
        "cancer_categories": cats,
        "biomarkers": json.loads(row["biomarkers"] or "[]"),
        "sex": row["sex"],
        "min_age": row["min_age_raw"],
        "max_age": row["max_age_raw"],
        "healthy_volunteers": bool(row["healthy_volunteers"]),
        "eligibility_raw": row["eligibility_raw"] or "\n\n".join(p for p in [row["inclusion_text"], row["exclusion_text"]] if p),
        "inclusion_text": row["inclusion_text"],
        "exclusion_text": row["exclusion_text"],
        "primary_outcomes": json.loads(row["primary_outcomes"] or "[]"),
        "sponsor": row["sponsor"],
        "collaborators": json.loads(row["collaborators"] or "[]"),
        "start_date": row["start_date"],
        "completion_date": row["completion_date"],
        "last_updated": row["last_updated"],
        "has_de_site": bool(row["has_de_site"]),
        "de_site_status": _safe_col(row, "de_site_status", "") or "",
        "de_counties": json.loads(row["de_counties"] or "[]"),
        "states": json.loads(row["states"] or "[]"),
        "is_pediatric": bool(row["is_pediatric"]),
        "why_stopped": _safe_col(row, "why_stopped", "") or "",
        "central_contacts": cc_list,
        "sites": site_list,
        "interventions": [dict(i) for i in intervs],
        "related_pubmed": related_pubmed,
        "url": f"https://clinicaltrials.gov/study/{nid}",
    }


def search_trials_structured(
    q: str = "",
    status: str = "",
    de_only: bool = False,
    state: str = "",
    cancer_type: str = "",
    biomarker: str = "",
    phase: str = "",
    county: str = "",
    zip_code: Optional[str] = None,
    max_miles: Optional[float] = None,
    limit: int = 24,
    offset: int = 0,
) -> dict[str, Any]:
    conn = get_conn()
    clauses = ["1=1"]
    params: list[Any] = []

    if status:
        if status.upper() == "RECRUITING_OR_ACTIVE":
            clauses.append("t.status IN ('RECRUITING','ENROLLING_BY_INVITATION','ACTIVE_NOT_RECRUITING')")
        else:
            clauses.append("t.status = ?")
            params.append(status.upper())
    if de_only:
        clauses.append("t.has_de_site = 1")
    if state:
        clauses.append("t.states LIKE ?")
        params.append(f'%"{state}"%')
    if cancer_type:
        clauses.append("lower(t.cancer_categories) LIKE ?")
        params.append(f'%"{cancer_type.lower()}"%')
    if biomarker:
        clauses.append("lower(t.biomarkers) LIKE ?")
        params.append(f'%"{biomarker.lower()}"%')
    if phase:
        clauses.append("t.phases LIKE ?")
        params.append(f'%"{phase.upper()}"%')
    if county:
        clauses.append("t.de_counties LIKE ?")
        params.append(f'%"{county}"%')
    if q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append(
            "(lower(t.nct_id) LIKE ? OR lower(t.title) LIKE ? OR lower(t.conditions) LIKE ? OR lower(t.summary) LIKE ? OR lower(t.sponsor) LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    where_sql = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT t.* FROM trials t
        WHERE {where_sql}
        ORDER BY
            CASE WHEN t.status = 'RECRUITING' THEN 0 WHEN t.status = 'ENROLLING_BY_INVITATION' THEN 1 WHEN t.status = 'ACTIVE_NOT_RECRUITING' THEN 2 ELSE 3 END,
            t.has_de_site DESC,
            t.last_updated DESC
        """,
        params,
    ).fetchall()

    # Optional radius filter via offline Haversine
    origin = resolve_coords(zip_code=zip_code) if zip_code else None
    site_map: dict[str, list[sqlite3.Row]] = {}
    if rows:
        nids = [r["nct_id"] for r in rows]
        # SQLite parameter limit safe batching
        for i in range(0, len(nids), 500):
            batch = nids[i : i + 500]
            ph = ",".join("?" for _ in batch)
            for sr in conn.execute(
                f"SELECT * FROM trial_sites WHERE nct_id IN ({ph})", batch
            ).fetchall():
                site_map.setdefault(sr["nct_id"], []).append(sr)

    cards = []
    for r in rows:
        card = _row_to_trial_card(r, sites=site_map.get(r["nct_id"], []), origin=origin)
        if max_miles is not None and origin:
            if card["distance_miles"] is None or card["distance_miles"] > max_miles:
                continue
        cards.append(card)

    if origin and max_miles is not None:
        cards.sort(key=lambda c: (0 if c["status"] == "RECRUITING" else 1, c["distance_miles"] or 9999))

    total = len(cards)
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": cards[offset : offset + limit],
    }


def get_stats_payload() -> dict[str, Any]:
    conn = get_conn()
    meta = get_meta()

    by_status = {
        r["status"]: r["cnt"]
        for r in conn.execute("SELECT status, COUNT(*) cnt FROM trials GROUP BY status ORDER BY cnt DESC").fetchall()
    }
    de_by_status = {
        r["status"]: r["cnt"]
        for r in conn.execute("SELECT status, COUNT(*) cnt FROM trials WHERE has_de_site=1 AND status != 'REMOVED' GROUP BY status ORDER BY cnt DESC").fetchall()
    }
    try:
        de_recruiting_sites = conn.execute(
            "SELECT COUNT(*) FROM trials WHERE has_de_site=1 AND de_site_status='RECRUITING' AND status != 'REMOVED'"
        ).fetchone()[0]
    except sqlite3.OperationalError:
        de_recruiting_sites = de_by_status.get("RECRUITING", 0)
    by_state = {}
    for s in ("Delaware", "Pennsylvania", "Maryland", "New Jersey"):
        cnt = conn.execute("SELECT COUNT(DISTINCT ts.nct_id) FROM trial_sites ts JOIN trials t ON t.nct_id=ts.nct_id WHERE ts.state=? AND t.status != 'REMOVED'", (s,)).fetchone()[0]
        rec = conn.execute(
            "SELECT COUNT(DISTINCT ts.nct_id) FROM trial_sites ts JOIN trials t ON t.nct_id=ts.nct_id WHERE ts.state=? AND ts.status='RECRUITING' AND t.status != 'REMOVED'",
            (s,),
        ).fetchone()[0]
        by_state[s] = {"total": cnt, "recruiting": rec}

    de_counties = {}
    for county in ("New Castle", "Kent", "Sussex"):
        tot = conn.execute(
            "SELECT COUNT(DISTINCT ts.nct_id) FROM trial_sites ts JOIN trials t ON t.nct_id=ts.nct_id WHERE ts.state='Delaware' AND ts.county=? AND t.status != 'REMOVED'", (county,)
        ).fetchone()[0]
        rec = conn.execute(
            "SELECT COUNT(DISTINCT ts.nct_id) FROM trial_sites ts JOIN trials t ON t.nct_id=ts.nct_id WHERE ts.state='Delaware' AND ts.county=? AND ts.status='RECRUITING' AND t.status != 'REMOVED'",
            (county,),
        ).fetchone()[0]
        de_counties[county] = {"total_trials": tot, "recruiting_trials": rec}

    top_de_facilities = [
        {"facility": r["facility"], "city": r["city"], "county": r["county"], "trials": r["cnt"], "recruiting": r["rec"]}
        for r in conn.execute(
            """
            SELECT ts.facility, ts.city, ts.county,
                   COUNT(DISTINCT ts.nct_id) AS cnt,
                   COUNT(DISTINCT CASE WHEN ts.status='RECRUITING' THEN ts.nct_id END) AS rec
            FROM trial_sites ts
            JOIN trials t ON t.nct_id = ts.nct_id
            WHERE ts.state = 'Delaware' AND ts.facility != '' AND t.status != 'REMOVED'
            GROUP BY ts.facility
            ORDER BY cnt DESC
            LIMIT 10
            """
        ).fetchall()
    ]

    # Top cancer categories
    cat_counts: dict[str, int] = {}
    cat_rec: dict[str, int] = {}
    for r in conn.execute("SELECT cancer_categories, status FROM trials WHERE status != 'REMOVED'").fetchall():
        for c in json.loads(r["cancer_categories"] or "[]"):
            cat_counts[c] = cat_counts.get(c, 0) + 1
            if r["status"] == "RECRUITING":
                cat_rec[c] = cat_rec.get(c, 0) + 1
    top_cancers = sorted(
        [{"cancer": k, "total": v, "recruiting": cat_rec.get(k, 0)} for k, v in cat_counts.items()],
        key=lambda x: -x["total"],
    )[:12]

    # Chunk breakdown
    chunks_by_source = {
        r["source_type"]: r["cnt"]
        for r in conn.execute("SELECT source_type, COUNT(*) cnt FROM chunks GROUP BY source_type").fetchall()
    }

    freshness = get_freshness_info()
    return {
        "schema_version": meta.get("schema_version", "2.1"),
        "built_at": freshness["built_at"],
        "last_sync_at": freshness["last_sync_at"],
        "newest_trial_update": freshness["newest_trial_update"],
        "data_age_days": freshness["data_age_days"],
        "is_stale": freshness["is_stale"],
        "db_sha256": freshness["db_sha256"],
        "embedding_backend": meta.get("embedding_backend", ""),
        "totals": {
            "trials": int(meta.get("total_trials", 0)),
            "de_trials": sum(de_by_status.values()),
            "de_recruiting": de_recruiting_sites,
            "corridor_recruiting": by_status.get("RECRUITING", 0),
            "pubmed_articles": int(meta.get("total_pubmed", 0)),
            "fda_drugs": int(meta.get("total_fda_drugs", 0)),
            "epi_records": int(meta.get("total_epi_records", 0)),
            "chunks": int(meta.get("total_chunks", 0)),
        },
        "trials_by_status": by_status,
        "de_trials_by_status": de_by_status,
        "by_state": by_state,
        "de_counties": de_counties,
        "top_de_facilities": top_de_facilities,
        "top_cancers": top_cancers,
        "biomarkers": json.loads(meta.get("biomarker_counts", "{}")),
        "chunks_by_source": chunks_by_source,
        "llm_provider": (
            "groq" if settings.GROQ_API_KEY else ("gemini" if settings.GEMINI_API_KEY else "extractive_fallback")
        ),
    }


def get_drugs_list() -> list[dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT generic_name, brand_name, drug_class, cancer_types, manufacturer, source_url, faers_total_reports, faers_top_reactions FROM fda_drugs ORDER BY faers_total_reports DESC"
    ).fetchall()
    return [
        {
            "generic_name": r["generic_name"],
            "brand_name": r["brand_name"],
            "drug_class": r["drug_class"],
            "cancer_types": json.loads(r["cancer_types"] or "[]"),
            "manufacturer": r["manufacturer"],
            "source_url": r["source_url"],
            "faers_total_reports": r["faers_total_reports"],
            "faers_top_reactions": json.loads(r["faers_top_reactions"] or "[]"),
        }
        for r in rows
    ]


def get_drug_detail(generic_name: str) -> Optional[dict[str, Any]]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM fda_drugs WHERE lower(generic_name)=? OR lower(brand_name)=?",
        (generic_name.lower().strip(), generic_name.lower().strip()),
    ).fetchone()
    if not row:
        return None
    return {
        "generic_name": row["generic_name"],
        "brand_name": row["brand_name"],
        "drug_class": row["drug_class"],
        "cancer_types": json.loads(row["cancer_types"] or "[]"),
        "manufacturer": row["manufacturer"],
        "effective_time": row["effective_time"],
        "source_url": row["source_url"],
        "sections": json.loads(row["sections_json"] or "{}"),
        "faers_total_reports": row["faers_total_reports"],
        "faers_top_reactions": json.loads(row["faers_top_reactions"] or "[]"),
    }


def get_epidemiology_payload() -> dict[str, Any]:
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT * FROM de_epidemiology ORDER BY metric, cancer_site, area, race").fetchall()]

    # Join live recruiting/total trial counts per DE county
    county_meta = [
        {"name": "New Castle", "fips": "10003", "population": 578592, "hub": "Wilmington / Newark", "highlight": "Home to Helen F. Graham Cancer Center (NCORP) & Nemours Children's Health"},
        {"name": "Kent", "fips": "10001", "population": 189789, "hub": "Dover", "highlight": "Highest all-site cancer incidence & mortality rates in Delaware"},
        {"name": "Sussex", "fips": "10005", "population": 263509, "hub": "Lewes / Rehoboth / Seaford", "highlight": "Rural coastal county with elevated travel burden to early-phase trials"},
    ]
    for cm in county_meta:
        tot = conn.execute("SELECT COUNT(DISTINCT nct_id) FROM trial_sites WHERE state='Delaware' AND county=?", (cm["name"],)).fetchone()[0]
        rec = conn.execute(
            "SELECT COUNT(DISTINCT ts.nct_id) FROM trial_sites ts JOIN trials t ON t.nct_id=ts.nct_id WHERE ts.state='Delaware' AND ts.county=? AND t.status='RECRUITING'",
            (cm["name"],),
        ).fetchone()[0]
        inc = conn.execute(
            "SELECT rate_per_100k, avg_annual_count, period FROM de_epidemiology WHERE metric='incidence' AND cancer_site='All Cancer Sites' AND race='All Races' AND area=?",
            (cm["name"],),
        ).fetchone()
        mort = conn.execute(
            "SELECT rate_per_100k, avg_annual_count, period FROM de_epidemiology WHERE metric='mortality' AND cancer_site='All Cancer Sites' AND race='All Races' AND area=?",
            (cm["name"],),
        ).fetchone()
        cm["total_trials"] = tot
        cm["recruiting_trials"] = rec
        cm["incidence_rate"] = inc["rate_per_100k"] if inc else None
        cm["annual_cases"] = inc["avg_annual_count"] if inc else None
        cm["mortality_rate"] = mort["rate_per_100k"] if mort else None
        cm["annual_deaths"] = mort["avg_annual_count"] if mort else None
        cm["trials_per_1000_cases"] = round(rec / (inc["avg_annual_count"] / 1000), 1) if inc and inc["avg_annual_count"] else None

    return {
        "source": "NCI & CDC State Cancer Profiles (SEER+NPCR, Delaware Cancer Registry)",
        "source_url": "https://statecancerprofiles.cancer.gov/",
        "counties": county_meta,
        "records": rows,
    }
