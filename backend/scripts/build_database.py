"""
build_database.py — TrialScope Delaware v2 ETL & Hybrid Index Builder

Fixes ALL Phase 1-3 pipeline bugs:
1. Reads BOTH flattened summaries (from collect_trials.py) AND raw v2 API format.
2. Deduplicates PubMed articles (reads all_pubmed_articles.json only, preserves search_category).
3. Ingests structured openFDA oncology drug labels + FAERS adverse event data.
4. Ingests verified NCI/CDC Delaware county cancer incidence & mortality statistics.
5. Extracts structured clinical metadata: cancer categories, biomarkers, numeric age bounds,
   parsed inclusion/exclusion criteria, pediatric flag, DE county tags, offline lat/lon.
6. Builds:
   - backend/data/trialscope.db (SQLite + FTS5 BM25 index)
   - backend/data/vector_index/ (compact TF-IDF sparse matrix + optional LSA dense index)
"""

from __future__ import annotations

import argparse
import json
import pickle
import re
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from app.utils.geo import classify_de_county, resolve_coords

DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "trialscope.db"
VECTOR_DIR = DATA_DIR / "vector_index"
VECTOR_DIR.mkdir(parents=True, exist_ok=True)

# ------------------------------------------------------------------
# Clinical Ontology Extractors (Biomarkers, Cancer Types, Age)
# ------------------------------------------------------------------

BIOMARKER_PATTERNS: dict[str, re.Pattern[str]] = {
    "TNBC": re.compile(r"\btriple[- ]negative\b|\btnbc\b", re.I),
    "HER2+": re.compile(r"\bher[- ]?2[- ]?(?:positive|\+|overexpress|amplif|low|erbb2)\b", re.I),
    "HR+/ER+": re.compile(r"\b(?:hr|er|pr)[- ]?(?:positive|\+)\b|\bhormone receptor[- ]positive\b|\bestrogen receptor[- ]positive\b", re.I),
    "BRCA1/2": re.compile(r"\bbrca\s?[12]?\b", re.I),
    "EGFR": re.compile(r"\begfr\b", re.I),
    "KRAS": re.compile(r"\bkras\b|\bg12c\b", re.I),
    "ALK": re.compile(r"\balk[- ]?(?:positive|\+|rearrang|fusion|mutat)\b", re.I),
    "ROS1": re.compile(r"\bros[- ]?1\b", re.I),
    "BRAF": re.compile(r"\bbraf\b|\bv600e\b", re.I),
    "PD-L1/PD-1": re.compile(r"\bpd[- ]?l?1\b|\bpembrolizumab\b|\bnivolumab\b|\bimmunotherap\w*\b|\bcheckpoint\b", re.I),
    "MSI-H/dMMR": re.compile(r"\bmsi[- ]?h\b|\bdmmr\b|\bmismatch repair\b|\bmicrosatellite instability\b", re.I),
    "PIK3CA": re.compile(r"\bpik3ca\b|\bpten\b|\bakt1?\b", re.I),
    "MET": re.compile(r"\bmet\s+(?:exon|amplif|skipping|mutat)\b", re.I),
    "RET": re.compile(r"\bret\s+(?:fusion|rearrang|mutat)\b", re.I),
    "NTRK": re.compile(r"\bntrk\b", re.I),
    "FLT3": re.compile(r"\bflt3\b", re.I),
    "IDH1/2": re.compile(r"\bidh\s?[12]\b", re.I),
    "PSA/AR": re.compile(r"\bandrogen receptor\b|\bcastration[- ]resistant\b|\bmcrpc\b", re.I),
}

CANCER_CATEGORIES: dict[str, re.Pattern[str]] = {
    "Breast": re.compile(r"\bbreast\b|\btnbc\b|\bductal carcinoma\b|\blobular carcinoma\b", re.I),
    "Lung": re.compile(r"\blung\b|\bnsclc\b|\bsclc\b|\bmesothelioma\b|\bbronchogenic\b", re.I),
    "Colorectal": re.compile(r"\bcolorectal\b|\bcolon\b|\brectal\b|\bbowel cancer\b|\bcrc\b", re.I),
    "Prostate": re.compile(r"\bprostate\b|\bprostatic\b|\bmcrpc\b", re.I),
    "Melanoma": re.compile(r"\bmelanoma\b|\bcutaneous\b|\bbasal cell\b|\bskin cancer\b", re.I),
    "Pancreatic": re.compile(r"\bpancrea\w*\b|\bpdac\b", re.I),
    "Ovarian": re.compile(r"\bovari\w*\b|\bfallopian\b|\bperitoneal\b", re.I),
    "Leukemia": re.compile(r"(?i:\bleukemi\w*\b|\baml\b|\bcll\b|\bcml\b)|\bALL\b"),
    "Lymphoma": re.compile(r"\blymphoma\b|\bhodgkin\b|\bdlbcl\b|\bmyeloma\b", re.I),
    "Bladder": re.compile(r"\bbladder\b|\burothelial\b", re.I),
    "Kidney": re.compile(r"\bkidney\b|\brenal cell\b|\brcc\b", re.I),
    "Liver": re.compile(r"\bliver\b|\bhepatocellular\b|\bhcc\b|\bbiliary\b|\bcholangiocarcinoma\b", re.I),
    "Brain": re.compile(r"\bbrain\b|\bglioblastoma\b|\bglioma\b|\bastrocytoma\b|\bcns\b", re.I),
    "Head & Neck": re.compile(r"\bhead and neck\b|\boropharyngeal\b|\blaryngeal\b|\bhnscc\b|\boral cavity\b", re.I),
    "Thyroid": re.compile(r"\bthyroid\b", re.I),
    "Endometrial": re.compile(r"\bendometrial\b|\buterine\b|\bcervical\b", re.I),
    "Gastric": re.compile(r"\bgastric\b|\bstomach\b|\besophageal\b|\bgej\b", re.I),
    "Pediatric": re.compile(r"\bpediatric\b|\bchildhood\b|\bchildren'?s oncology\b|\bneuroblastoma\b|\bosteosarcoma\b|\bewing sarcoma\b|\bwilms\b", re.I),
}


def parse_age_years(age_str: str | None) -> float | None:
    if not age_str:
        return None
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(year|month|week|day|hour)", str(age_str), re.I)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("month"):
        return round(val / 12.0, 2)
    if unit.startswith("week"):
        return round(val / 52.0, 2)
    if unit.startswith("day"):
        return round(val / 365.0, 2)
    if unit.startswith("hour"):
        return round(val / 8760.0, 3)
    return val


def split_eligibility(criteria: str) -> tuple[str, str]:
    if not criteria:
        return "", ""
    m = re.search(r"(?:^|\n)\s*exclusion criteria\s*:?", criteria, re.I)
    if m:
        inc = criteria[: m.start()].strip()
        exc = criteria[m.start() :].strip()
        return inc, exc
    return criteria.strip(), ""


def normalize_trial(data: dict[str, Any]) -> dict[str, Any]:
    """Handle BOTH flattened summary format (collect_trials.py) AND raw v2 API format."""
    if "protocolSection" in data:
        p = data["protocolSection"]
        ident = p.get("identificationModule", {})
        status_mod = p.get("statusModule", {})
        desc = p.get("descriptionModule", {})
        design = p.get("designModule", {})
        elig = p.get("eligibilityModule", {})
        contacts = p.get("contactsLocationsModule", {})
        outcomes = p.get("outcomesModule", {})
        arms = p.get("armsInterventionsModule", {})
        sponsor_mod = p.get("sponsorCollaboratorsModule", {})
        conds = p.get("conditionsModule", {}).get("conditions", [])

        locs = [
            {
                "facility": l.get("facility", ""),
                "city": l.get("city", ""),
                "state": l.get("state", ""),
                "zip": l.get("zip", ""),
                "status": l.get("status", ""),
                "contacts": [
                    {
                        "name": c.get("name", ""),
                        "phone": c.get("phone", ""),
                        "email": c.get("email", ""),
                    }
                    for c in (l.get("contacts") or [])[:2]
                ],
            }
            for l in contacts.get("locations", [])
            if l.get("state", "") in {"Delaware", "Maryland", "Pennsylvania", "New Jersey"}
        ]
        central_contacts = [
            {
                "name": c.get("name", ""),
                "phone": c.get("phone", ""),
                "email": c.get("email", ""),
                "role": c.get("role", ""),
            }
            for c in (contacts.get("centralContacts") or [])[:3]
        ]
        interventions = [
            {
                "name": i.get("name", ""),
                "type": i.get("type", ""),
                "description": i.get("description", ""),
            }
            for i in arms.get("interventions", [])
        ]
        prim_outcomes = [
            {
                "measure": o.get("measure", ""),
                "timeFrame": o.get("timeFrame", ""),
                "description": o.get("description", ""),
            }
            for o in outcomes.get("primaryOutcomes", [])
        ]
        return {
            "nct_id": ident.get("nctId", ""),
            "brief_title": ident.get("briefTitle", ""),
            "official_title": ident.get("officialTitle", ""),
            "brief_summary": desc.get("briefSummary", ""),
            "detailed_description": desc.get("detailedDescription", ""),
            "overall_status": status_mod.get("overallStatus", "UNKNOWN"),
            "why_stopped": status_mod.get("whyStopped", ""),
            "phase": design.get("phases", []),
            "study_type": design.get("studyType", ""),
            "enrollment": design.get("enrollmentInfo", {}).get("count", 0) or 0,
            "conditions": conds,
            "interventions": interventions,
            "eligibility": {
                "criteria": elig.get("eligibilityCriteria", ""),
                "gender": elig.get("sex", "ALL"),
                "min_age": elig.get("minimumAge", ""),
                "max_age": elig.get("maximumAge", ""),
                "healthy_volunteers": bool(elig.get("healthyVolunteers", False)),
            },
            "locations": locs,
            "central_contacts": central_contacts,
            "primary_outcomes": prim_outcomes,
            "sponsor": sponsor_mod.get("leadSponsor", {}).get("name", ""),
            "collaborators": [c.get("name", "") for c in sponsor_mod.get("collaborators", [])],
            "start_date": status_mod.get("startDateStruct", {}).get("date", ""),
            "completion_date": status_mod.get("completionDateStruct", {}).get("date", ""),
            "last_updated": status_mod.get("lastUpdatePostDateStruct", {}).get("date", "") or status_mod.get("lastUpdateSubmitDate", ""),
        }

    # Already flattened summary format from collect_trials.py / sync_trials_incremental.py
    return {
        "nct_id": data.get("nct_id", ""),
        "brief_title": data.get("brief_title", ""),
        "official_title": data.get("official_title", ""),
        "brief_summary": data.get("brief_summary", ""),
        "detailed_description": data.get("detailed_description", ""),
        "overall_status": data.get("overall_status", "UNKNOWN"),
        "why_stopped": data.get("why_stopped", ""),
        "phase": data.get("phase") or [],
        "study_type": data.get("study_type", ""),
        "enrollment": data.get("enrollment") or 0,
        "conditions": data.get("conditions") or [],
        "interventions": data.get("interventions") or [],
        "eligibility": data.get("eligibility") or {},
        "locations": data.get("locations") or [],
        "central_contacts": data.get("central_contacts") or [],
        "primary_outcomes": data.get("primary_outcomes") or [],
        "sponsor": data.get("sponsor", ""),
        "collaborators": data.get("collaborators") or [],
        "start_date": data.get("start_date", ""),
        "completion_date": data.get("completion_date", ""),
        "last_updated": data.get("last_updated", ""),
    }


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;

        DROP TABLE IF EXISTS chunks_fts;
        DROP TABLE IF EXISTS chunks;
        DROP TABLE IF EXISTS trial_sites;
        DROP TABLE IF EXISTS trial_interventions;
        DROP TABLE IF EXISTS trials;
        DROP TABLE IF EXISTS pubmed_articles;
        DROP TABLE IF EXISTS fda_drugs;
        DROP TABLE IF EXISTS de_epidemiology;
        DROP TABLE IF EXISTS meta;

        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE trials (
            nct_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            official_title TEXT,
            summary TEXT,
            detailed_description TEXT,
            status TEXT,
            phases TEXT,            -- JSON list
            phase_display TEXT,
            study_type TEXT,
            enrollment INTEGER DEFAULT 0,
            conditions TEXT,        -- JSON list
            cancer_categories TEXT, -- JSON list
            biomarkers TEXT,        -- JSON list
            sex TEXT,
            min_age_raw TEXT,
            max_age_raw TEXT,
            min_age_years REAL,
            max_age_years REAL,
            healthy_volunteers INTEGER DEFAULT 0,
            eligibility_raw TEXT,
            inclusion_text TEXT,
            exclusion_text TEXT,
            primary_outcomes TEXT,  -- JSON list
            sponsor TEXT,
            collaborators TEXT,     -- JSON list
            start_date TEXT,
            completion_date TEXT,
            last_updated TEXT,
            states TEXT,            -- JSON list
            has_de_site INTEGER DEFAULT 0,
            de_site_status TEXT,
            de_counties TEXT,       -- JSON list
            is_pediatric INTEGER DEFAULT 0,
            site_count INTEGER DEFAULT 0,
            why_stopped TEXT,
            central_contacts TEXT   -- JSON list
        );

        CREATE INDEX idx_trials_status ON trials(status);
        CREATE INDEX idx_trials_de ON trials(has_de_site);
        CREATE INDEX idx_trials_updated ON trials(last_updated);

        CREATE TABLE trial_sites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nct_id TEXT NOT NULL,
            facility TEXT,
            city TEXT,
            state TEXT,
            zip TEXT,
            county TEXT,
            status TEXT,
            lat REAL,
            lon REAL,
            contacts TEXT,          -- JSON list
            FOREIGN KEY (nct_id) REFERENCES trials(nct_id)
        );
        CREATE INDEX idx_sites_nct ON trial_sites(nct_id);
        CREATE INDEX idx_sites_state ON trial_sites(state);
        CREATE INDEX idx_sites_county ON trial_sites(county);

        CREATE TABLE trial_interventions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nct_id TEXT NOT NULL,
            name TEXT,
            type TEXT,
            description TEXT,
            FOREIGN KEY (nct_id) REFERENCES trials(nct_id)
        );
        CREATE INDEX idx_interv_nct ON trial_interventions(nct_id);

        CREATE TABLE pubmed_articles (
            pmid TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            abstract TEXT,
            authors TEXT,           -- JSON list
            journal TEXT,
            publication_date TEXT,
            doi TEXT,
            mesh_terms TEXT,        -- JSON list
            keywords TEXT,          -- JSON list
            search_category TEXT,
            pubmed_url TEXT
        );

        CREATE TABLE fda_drugs (
            generic_name TEXT PRIMARY KEY,
            brand_name TEXT NOT NULL,
            drug_class TEXT,
            cancer_types TEXT,      -- JSON list
            manufacturer TEXT,
            fda_set_id TEXT,
            effective_time TEXT,
            source_url TEXT,
            sections_json TEXT,
            faers_total_reports INTEGER DEFAULT 0,
            faers_top_reactions TEXT -- JSON list
        );

        CREATE TABLE de_epidemiology (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            metric TEXT NOT NULL,
            cancer_site TEXT NOT NULL,
            cancer_code TEXT,
            race TEXT,
            sex TEXT,
            area TEXT NOT NULL,
            fips TEXT,
            rate_per_100k REAL,
            ci_low REAL,
            ci_high REAL,
            avg_annual_count INTEGER,
            trend TEXT,
            trend_5yr_pct REAL,
            period TEXT
        );
        CREATE INDEX idx_epi_lookup ON de_epidemiology(metric, cancer_site, area);

        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chunk_id TEXT UNIQUE NOT NULL,
            source_type TEXT NOT NULL,   -- clinical_trial | pubmed | fda_drug | de_epidemiology
            source_id TEXT NOT NULL,     -- NCT ID / PMID / generic drug name / area:site
            section TEXT,
            title TEXT,
            text TEXT NOT NULL,
            status TEXT,
            has_de_site INTEGER DEFAULT 0,
            cancer_categories TEXT,      -- JSON list
            biomarkers TEXT,             -- JSON list
            metadata_json TEXT
        );

        CREATE VIRTUAL TABLE chunks_fts USING fts5(
            title,
            text,
            source_id,
            cancer_categories,
            biomarkers,
            content='chunks',
            content_rowid='id',
            tokenize='porter unicode61'
        );
        """
    )


def format_phase(phases: list[str]) -> str:
    if not phases:
        return "N/A"
    mapping = {
        "EARLY_PHASE1": "Early Phase 1",
        "PHASE1": "Phase 1",
        "PHASE2": "Phase 2",
        "PHASE3": "Phase 3",
        "PHASE4": "Phase 4",
        "NA": "N/A",
    }
    return " / ".join(mapping.get(p, p) for p in phases)


def ingest_trials(conn: sqlite3.Connection) -> tuple[int, list[dict[str, Any]]]:
    trials_dir = DATA_DIR / "raw_trials"
    files = sorted(trials_dir.glob("NCT*.json"))
    print(f"[1/4] Ingesting {len(files):,} clinical trials from {trials_dir}...")

    chunks_to_insert = []
    trial_count = 0
    de_count = 0
    recruiting_de = 0
    biomarker_counts: Counter[str] = Counter()

    for f in files:
        try:
            raw = json.loads(f.read_text())
        except Exception:
            continue
        t = normalize_trial(raw)
        nct_id = t["nct_id"]
        if not nct_id:
            continue

        title = t["brief_title"] or t["official_title"] or f"Clinical Trial {nct_id}"
        summary = t["brief_summary"] or ""
        detailed = t["detailed_description"] or ""
        status = t["overall_status"] or "UNKNOWN"
        phases = t["phase"]
        phase_disp = format_phase(phases)
        conds = t["conditions"]
        elig = t["eligibility"]
        elig_raw = elig.get("criteria") or ""
        inc_txt, exc_txt = split_eligibility(elig_raw)
        min_age_raw = elig.get("min_age") or ""
        max_age_raw = elig.get("max_age") or ""
        min_age_yrs = parse_age_years(min_age_raw)
        max_age_yrs = parse_age_years(max_age_raw)
        sex = (elig.get("gender") or "ALL").upper()
        sponsor = t["sponsor"] or ""
        locs = t["locations"]
        interventions = t["interventions"]
        outcomes = t["primary_outcomes"]

        # Classification text blob
        interv_names = " ".join(i.get("name", "") for i in interventions)
        blob = " ".join([title, " ".join(conds), summary, interv_names, elig_raw[:1500]])
        cancer_cats = [k for k, rx in CANCER_CATEGORIES.items() if rx.search(blob)]
        biomarkers = [k for k, rx in BIOMARKER_PATTERNS.items() if rx.search(blob)]
        for bm in biomarkers:
            biomarker_counts[bm] += 1

        is_ped = int(
            (max_age_yrs is not None and max_age_yrs <= 21)
            or "Pediatric" in cancer_cats
            or any("children" in (l.get("facility", "").lower()) or "nemours" in (l.get("facility", "").lower()) or "dupont" in (l.get("facility", "").lower()) for l in locs)
        )

        states = sorted({l.get("state", "") for l in locs if l.get("state")})
        de_locs = [l for l in locs if (l.get("state") or "").lower() in {"delaware", "de"}]
        has_de = 1 if de_locs else 0
        if has_de:
            de_count += 1
        de_counties = sorted(
            {
                c
                for c in (classify_de_county(l.get("city", ""), l.get("zip", "")) for l in de_locs)
                if c
            }
        )
        de_site_statuses = {l.get("status", "") for l in de_locs if l.get("status")}
        de_status = (
            "RECRUITING"
            if ("RECRUITING" in de_site_statuses or (has_de and status == "RECRUITING" and not de_site_statuses))
            else (next(iter(de_site_statuses), status) if has_de else "")
        )
        if has_de and de_status == "RECRUITING":
            recruiting_de += 1

        conn.execute(
            """
            INSERT OR REPLACE INTO trials VALUES (
                ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
            )
            """,
            (
                nct_id, title, t["official_title"], summary, detailed, status,
                json.dumps(phases), phase_disp, t["study_type"], int(t["enrollment"] or 0),
                json.dumps(conds), json.dumps(cancer_cats), json.dumps(biomarkers),
                sex, min_age_raw, max_age_raw, min_age_yrs, max_age_yrs,
                int(bool(elig.get("healthy_volunteers"))), elig_raw, inc_txt, exc_txt,
                json.dumps(outcomes), sponsor, json.dumps(t["collaborators"]),
                t["start_date"], t["completion_date"], t["last_updated"],
                json.dumps(states), has_de, de_status, json.dumps(de_counties),
                is_ped, len(locs), t.get("why_stopped") or "",
                json.dumps(t.get("central_contacts") or []),
            ),
        )

        # Sites with offline geocoding
        for l in locs:
            st = l.get("state", "")
            city = l.get("city", "")
            zip_c = l.get("zip", "")
            county = classify_de_county(city, zip_c) if st.lower() in {"delaware", "de"} else None
            coords = resolve_coords(zip_c, city, st)
            conn.execute(
                "INSERT INTO trial_sites (nct_id, facility, city, state, zip, county, status, lat, lon, contacts) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    nct_id, l.get("facility", ""), city, st, zip_c, county, l.get("status", ""),
                    coords[0] if coords else None, coords[1] if coords else None,
                    json.dumps(l.get("contacts") or []),
                ),
            )

        for iv in interventions:
            conn.execute(
                "INSERT INTO trial_interventions (nct_id, name, type, description) VALUES (?,?,?,?)",
                (nct_id, iv.get("name", ""), iv.get("type", ""), iv.get("description", "")),
            )

        # Keep REMOVED studies in the trials table for direct NCT lookup, but exclude from RAG search chunks
        if status == "REMOVED":
            trial_count += 1
            continue

        # Semantic Chunks (preserving structure!)
        loc_preview = "; ".join(
            f"{l.get('facility','')} ({l.get('city','')}, {l.get('state','')})"
            for l in locs[:8]
        )
        de_tag = "Delaware site available. " if has_de else ""
        cond_str = ", ".join(conds[:8])
        bm_str = ", ".join(biomarkers)
        iv_str = ", ".join(f"{i.get('name','')}" for i in interventions[:8] if i.get("name"))

        overview_text = (
            f"Trial: {title} ({nct_id}). {de_tag}"
            f"Status: {status}. Phase: {phase_disp}. "
            f"Conditions: {cond_str}. Cancer types: {', '.join(cancer_cats)}. "
            f"{('Biomarkers: ' + bm_str + '. ') if bm_str else ''}"
            f"{('Interventions: ' + iv_str + '. ') if iv_str else ''}"
            f"Sponsor: {sponsor}. "
            f"Age: {min_age_raw or 'Any'} to {max_age_raw or 'Any'}, Sex: {sex}. "
            f"{('Locations: ' + loc_preview + '. ') if loc_preview else ''}"
            f"{summary[:900]}"
        )
        meta_common = {
            "nct_id": nct_id,
            "title": title,
            "status": status,
            "phase": phase_disp,
            "has_de_site": bool(has_de),
            "de_counties": de_counties,
            "states": states,
            "cancer_categories": cancer_cats,
            "biomarkers": biomarkers,
            "is_pediatric": bool(is_ped),
        }
        chunks_to_insert.append({
            "chunk_id": f"{nct_id}_overview",
            "source_type": "clinical_trial",
            "source_id": nct_id,
            "section": "overview",
            "title": title,
            "text": overview_text,
            "status": status,
            "has_de_site": has_de,
            "cancer_categories": json.dumps(cancer_cats),
            "biomarkers": json.dumps(biomarkers),
            "metadata_json": json.dumps(meta_common),
        })

        # Separate eligibility chunk (crucial for patient qualification questions!)
        if elig_raw and len(elig_raw) > 40:
            elig_chunk_txt = (
                f"Eligibility Criteria for {title} ({nct_id}). Status: {status}. "
                f"Age: {min_age_raw or 'Any'} to {max_age_raw or 'Any'}. Sex: {sex}. "
                f"{('Biomarkers: ' + bm_str + '. ') if bm_str else ''}"
                f"{elig_raw[:2200]}"
            )
            chunks_to_insert.append({
                "chunk_id": f"{nct_id}_eligibility",
                "source_type": "clinical_trial",
                "source_id": nct_id,
                "section": "eligibility",
                "title": f"{title} — Eligibility",
                "text": elig_chunk_txt,
                "status": status,
                "has_de_site": has_de,
                "cancer_categories": json.dumps(cancer_cats),
                "biomarkers": json.dumps(biomarkers),
                "metadata_json": json.dumps(meta_common),
            })

        # Separate Delaware locations / outcomes chunk for DE trials & recruiting trials
        if has_de or status == "RECRUITING":
            de_site_lines = [
                f"{l.get('facility','')} — {l.get('city','')}, {l.get('state','')} {l.get('zip','')} [{l.get('status','')}]"
                for l in (de_locs if de_locs else locs[:12])
            ]
            out_lines = [o.get("measure", "") for o in outcomes[:4] if o.get("measure")]
            interv_detail = "; ".join(
                f"{i.get('type', '')}: {i.get('name', '')} {(i.get('description', '') or '')[:150]}"
                for i in interventions[:5]
            )
            loc_text = (
                f"Locations & Outcomes for {title} ({nct_id}). Status: {status}. Phase: {phase_disp}. "
                f"Sites: {'; '.join(de_site_lines)}. "
                f"{('Primary Outcomes: ' + '; '.join(out_lines) + '. ') if out_lines else ''}"
                f"{('Interventions: ' + interv_detail) if interv_detail else ''}"
            )
            chunks_to_insert.append({
                "chunk_id": f"{nct_id}_sites",
                "source_type": "clinical_trial",
                "source_id": nct_id,
                "section": "locations_outcomes",
                "title": f"{title} — Sites & Outcomes",
                "text": loc_text[:2500],
                "status": status,
                "has_de_site": has_de,
                "cancer_categories": json.dumps(cancer_cats),
                "biomarkers": json.dumps(biomarkers),
                "metadata_json": json.dumps(meta_common),
            })

        trial_count += 1

    print(f"  -> {trial_count:,} trials ({de_count:,} in DE, {recruiting_de:,} recruiting in DE) | {len(chunks_to_insert):,} trial chunks")
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('biomarker_counts', ?)", (json.dumps(dict(biomarker_counts.most_common())),))
    return trial_count, chunks_to_insert


def ingest_pubmed(conn: sqlite3.Connection) -> tuple[int, list[dict[str, Any]]]:
    pub_file = DATA_DIR / "pubmed" / "all_pubmed_articles.json"
    if not pub_file.exists():
        print("[2/4] PubMed file not found, skipping.")
        return 0, []

    articles = json.loads(pub_file.read_text())
    print(f"[2/4] Ingesting {len(articles):,} deduplicated PubMed articles...")
    seen: set[str] = set()
    chunks_to_insert = []

    for art in articles:
        pmid = str(art.get("pmid", "")).strip()
        if not pmid or pmid in seen:
            continue
        seen.add(pmid)
        title = art.get("title", "") or ""
        abstract = art.get("abstract", "") or ""
        authors = art.get("authors") or []
        journal = art.get("journal", "") or ""
        pub_date = art.get("publication_date", "") or ""
        doi = art.get("doi", "") or ""
        mesh = art.get("mesh_terms") or []
        keywords = art.get("keywords") or []
        category = art.get("search_category") or art.get("category") or "general"
        url = art.get("pubmed_url") or f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"

        conn.execute(
            "INSERT OR REPLACE INTO pubmed_articles VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                pmid, title, abstract, json.dumps(authors), journal, pub_date,
                doi, json.dumps(mesh), json.dumps(keywords), category, url,
            ),
        )

        if abstract:
            blob = f"{title} {abstract} {' '.join(mesh)}"
            cancer_cats = [k for k, rx in CANCER_CATEGORIES.items() if rx.search(blob)]
            biomarkers = [k for k, rx in BIOMARKER_PATTERNS.items() if rx.search(blob)]
            text = (
                f"PubMed Research ({category}): {title}\n"
                f"Journal: {journal} ({pub_date}). PMID: {pmid}.\n"
                f"{('Authors: ' + ', '.join(authors[:5]) + '. ') if authors else ''}"
                f"{abstract[:2200]}"
            )
            chunks_to_insert.append({
                "chunk_id": f"pubmed_{pmid}",
                "source_type": "pubmed",
                "source_id": pmid,
                "section": "abstract",
                "title": title,
                "text": text,
                "status": "PUBLISHED",
                "has_de_site": int("delaware" in blob.lower()),
                "cancer_categories": json.dumps(cancer_cats),
                "biomarkers": json.dumps(biomarkers),
                "metadata_json": json.dumps({
                    "pmid": pmid,
                    "title": title,
                    "journal": journal,
                    "publication_date": pub_date,
                    "category": category,
                    "pubmed_url": url,
                    "cancer_categories": cancer_cats,
                    "biomarkers": biomarkers,
                }),
            })

    print(f"  -> {len(seen):,} unique articles | {len(chunks_to_insert):,} abstract chunks")
    return len(seen), chunks_to_insert


def ingest_fda(conn: sqlite3.Connection) -> tuple[int, list[dict[str, Any]]]:
    fda_file = DATA_DIR / "fda_openfda" / "drugs.json"
    if not fda_file.exists():
        print("[3/4] openFDA drugs.json not found, skipping.")
        return 0, []

    data = json.loads(fda_file.read_text())
    drugs = data.get("drugs", [])
    print(f"[3/4] Ingesting {len(drugs)} structured openFDA oncology drug profiles...")
    chunks_to_insert = []

    for d in drugs:
        generic = d["generic_name"]
        brand = d["brand_name"]
        dclass = d.get("drug_class", "")
        cancers = d.get("cancer_types", [])
        sections = d.get("sections", {})
        faers = d.get("faers", {})
        top_rx = faers.get("top_reactions", [])

        conn.execute(
            "INSERT OR REPLACE INTO fda_drugs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                generic, brand, dclass, json.dumps(cancers),
                d.get("manufacturer", ""), d.get("fda_set_id", ""),
                d.get("effective_time", ""), d.get("source_url", ""),
                json.dumps(sections), int(faers.get("total_reports", 0)),
                json.dumps(top_rx),
            ),
        )

        # Create clean chunks per major FDA section
        for sec_name, sec_text in sections.items():
            if not sec_text or len(sec_text.strip()) < 25:
                continue
            pretty_sec = sec_name.replace("_", " ").title()
            txt = (
                f"FDA Drug Label — {brand} ({generic}), {dclass}. "
                f"Cancer indications: {', '.join(cancers)}. "
                f"Section: {pretty_sec}.\n{sec_text}"
            )
            biomarkers = [k for k, rx in BIOMARKER_PATTERNS.items() if rx.search(txt)]
            chunks_to_insert.append({
                "chunk_id": f"fda_{generic.replace(' ','_')}_{sec_name}",
                "source_type": "fda_drug",
                "source_id": generic,
                "section": sec_name,
                "title": f"{brand} ({generic}) — {pretty_sec}",
                "text": txt,
                "status": "FDA_APPROVED",
                "has_de_site": 0,
                "cancer_categories": json.dumps([c.title() for c in cancers]),
                "biomarkers": json.dumps(biomarkers),
                "metadata_json": json.dumps({
                    "generic_name": generic,
                    "brand_name": brand,
                    "drug_class": dclass,
                    "section": sec_name,
                    "source_url": d.get("source_url", ""),
                }),
            })

        if top_rx:
            rx_summary = ", ".join(f"{r['term']} ({r['count']:,} reports)" for r in top_rx[:10])
            chunks_to_insert.append({
                "chunk_id": f"fda_{generic.replace(' ','_')}_faers",
                "source_type": "fda_drug",
                "source_id": generic,
                "section": "faers_adverse_events",
                "title": f"{brand} ({generic}) — Side Effects & FAERS Safety Reports",
                "text": (
                    f"FDA FAERS Adverse Event Reports for {brand} ({generic}), {dclass}. "
                    f"Total reported safety events: {faers.get('total_reports', 0):,}. "
                    f"Most commonly reported side effects/events: {rx_summary}."
                ),
                "status": "FDA_APPROVED",
                "has_de_site": 0,
                "cancer_categories": json.dumps([c.title() for c in cancers]),
                "biomarkers": json.dumps([]),
                "metadata_json": json.dumps({
                    "generic_name": generic,
                    "brand_name": brand,
                    "drug_class": dclass,
                    "section": "faers_adverse_events",
                    "faers_total_reports": faers.get("total_reports", 0),
                    "source_url": d.get("source_url", ""),
                }),
            })

    print(f"  -> {len(drugs)} FDA drugs | {len(chunks_to_insert)} FDA chunks")
    return len(drugs), chunks_to_insert


def ingest_epidemiology(conn: sqlite3.Connection) -> tuple[int, list[dict[str, Any]]]:
    epi_file = DATA_DIR / "epidemiology" / "delaware_cancer_stats.json"
    if not epi_file.exists():
        print("[4/4] Epidemiology file not found, skipping.")
        return 0, []

    data = json.loads(epi_file.read_text())
    records = data.get("records", [])
    print(f"[4/4] Ingesting {len(records)} NCI/CDC Delaware cancer statistics records...")

    for r in records:
        conn.execute(
            """
            INSERT INTO de_epidemiology (
                metric, cancer_site, cancer_code, race, sex, area, fips,
                rate_per_100k, ci_low, ci_high, avg_annual_count, trend, trend_5yr_pct, period
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                r["metric"], r["cancer_site"], r.get("cancer_code"),
                r.get("race"), r.get("sex"), r["area"], r.get("fips"),
                r.get("rate_per_100k"), r.get("ci_low"), r.get("ci_high"),
                r.get("avg_annual_count"), r.get("trend"), r.get("trend_5yr_pct"),
                r.get("period"),
            ),
        )

    # Create readable summary chunks per (cancer_site, metric) for RAG!
    chunks_to_insert = []
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in records:
        if r.get("rate_per_100k") is None:
            continue
        grouped.setdefault((r["cancer_site"], r["metric"]), []).append(r)

    for (site, metric), rows in grouped.items():
        lines = [f"Delaware Cancer {metric.title()} Statistics — {site} (Source: NCI/CDC State Cancer Profiles):"]
        for r in rows:
            lines.append(
                f"- {r['area']} | {r['race']}: {r['rate_per_100k']} per 100,000 "
                f"(95% CI {r['ci_low']}-{r['ci_high']}), avg annual cases/deaths: {r['avg_annual_count']}, "
                f"5-yr trend: {r['trend']} ({r['trend_5yr_pct']}%). [{r['period']}]"
            )
        chunk_id = f"de_epi_{re.sub(r'[^a-z0-9]+', '_', site.lower())}_{metric}"
        chunks_to_insert.append({
            "chunk_id": chunk_id,
            "source_type": "de_epidemiology",
            "source_id": f"DE-SCP:{site}:{metric}",
            "section": metric,
            "title": f"Delaware {site} Cancer {metric.title()} Rates",
            "text": "\n".join(lines),
            "status": "VERIFIED_DATA",
            "has_de_site": 1,
            "cancer_categories": json.dumps([site]),
            "biomarkers": json.dumps([]),
            "metadata_json": json.dumps({
                "source_id": f"DE-SCP:{site}:{metric}",
                "cancer_site": site,
                "metric": metric,
                "source_url": "https://statecancerprofiles.cancer.gov/",
            }),
        })

    # Add DE cancer centers overview chunk
    centers = data.get("de_counties", [])
    center_lines = ["Major Cancer Treatment Centers & Clinical Trial Sites in Delaware:"]
    for c in centers:
        center_lines.append(f"- {c['name']} County (pop ~{c['population_approx']:,}): {', '.join(c['major_centers'])}. {c['note']}")
    chunks_to_insert.append({
        "chunk_id": "de_epi_cancer_centers",
        "source_type": "de_epidemiology",
        "source_id": "DE-CENTERS",
        "section": "centers",
        "title": "Delaware Cancer Centers & County Access Overview",
        "text": "\n".join(center_lines),
        "status": "VERIFIED_DATA",
        "has_de_site": 1,
        "cancer_categories": json.dumps(["All Cancer Sites"]),
        "biomarkers": json.dumps([]),
        "metadata_json": json.dumps({"source_id": "DE-CENTERS", "source_url": "https://dhss.delaware.gov/"}),
    })

    print(f"  -> {len(records)} rows | {len(chunks_to_insert)} epidemiology RAG chunks")
    return len(records), chunks_to_insert


def build_vector_index(conn: sqlite3.Connection) -> None:
    """
    Build a fast, zero-dependency hybrid TF-IDF + SVD semantic index for $0/month hosting.
    Works within 512MB RAM on Render Free Tier AND 16GB on Hugging Face Spaces.
    """
    import numpy as np
    from scipy import sparse
    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.preprocessing import normalize

    print("\nBuilding vector index (TF-IDF + sparse cosine matrix)...")
    t0 = time.time()
    rows = conn.execute("SELECT id, title, text FROM chunks ORDER BY id").fetchall()
    chunk_rowids = np.array([r[0] for r in rows], dtype=np.int32)
    corpus = [f"{r[1]} {r[2]}" for r in rows]

    vectorizer = TfidfVectorizer(
        ngram_range=(1, 2),
        max_features=45000,
        sublinear_tf=True,
        min_df=2,
        strip_accents="unicode",
    )
    tfidf_matrix = vectorizer.fit_transform(corpus).astype(np.float32)

    # Compact LSA dense vectors (128-dim) for semantic query-term bridging
    print(f"  TF-IDF shape: {tfidf_matrix.shape}. Computing 128-dim LSA semantic embeddings...")
    svd = TruncatedSVD(n_components=128, random_state=42)
    dense_raw = svd.fit_transform(tfidf_matrix)
    dense_matrix = normalize(dense_raw.astype(np.float32))

    # Persist artifacts
    sparse.save_npz(VECTOR_DIR / "tfidf_matrix.npz", tfidf_matrix)
    np.save(VECTOR_DIR / "dense_embeddings.npy", dense_matrix)
    np.save(VECTOR_DIR / "chunk_rowids.npy", chunk_rowids)
    with open(VECTOR_DIR / "vectorizer.pkl", "wb") as f:
        pickle.dump(vectorizer, f)
    with open(VECTOR_DIR / "svd.pkl", "wb") as f:
        pickle.dump(svd, f)

    elapsed = time.time() - t0
    total_mb = sum(p.stat().st_size for p in VECTOR_DIR.iterdir()) / (1024 * 1024)
    print(f"  Saved vector index in {elapsed:.1f}s ({total_mb:.1f} MB total) -> {VECTOR_DIR}")


def _read_last_sync_at() -> str:
    meta_path = DATA_DIR / "raw_trials" / "collection_metadata.json"
    if not meta_path.exists():
        return ""
    try:
        raw = json.loads(meta_path.read_text())
        return str(raw.get("last_successful_sync") or raw.get("last_incremental_sync") or raw.get("collection_date") or "")
    except Exception:
        return ""


def main() -> None:
    parser = argparse.ArgumentParser(description="Build TrialScope Delaware SQLite DB & optional vector index")
    parser.add_argument("--db-path", type=Path, default=DB_PATH, help="Target SQLite path")
    parser.add_argument("--skip-vectors", action="store_true", help="Skip TF-IDF/LSA index build")
    args = parser.parse_args()
    target_db: Path = args.db_path

    start = time.time()
    print("=" * 64)
    print("TrialScope Delaware v2 — Building Unified DB & Hybrid Search Index")
    print("=" * 64)

    target_db.parent.mkdir(parents=True, exist_ok=True)
    if target_db.exists():
        target_db.unlink()

    conn = sqlite3.connect(target_db)
    init_schema(conn)

    n_trials, c_trials = ingest_trials(conn)
    n_pubmed, c_pubmed = ingest_pubmed(conn)
    n_fda, c_fda = ingest_fda(conn)
    n_epi, c_epi = ingest_epidemiology(conn)

    all_chunks = c_trials + c_pubmed + c_fda + c_epi
    print(f"\nInserting {len(all_chunks):,} semantic chunks into SQLite + FTS5...")
    conn.executemany(
        """
        INSERT INTO chunks (
            chunk_id, source_type, source_id, section, title, text,
            status, has_de_site, cancer_categories, biomarkers, metadata_json
        ) VALUES (
            :chunk_id, :source_type, :source_id, :section, :title, :text,
            :status, :has_de_site, :cancer_categories, :biomarkers, :metadata_json
        )
        """,
        all_chunks,
    )
    conn.execute(
        """
        INSERT INTO chunks_fts(rowid, title, text, source_id, cancer_categories, biomarkers)
        SELECT id, title, text, source_id, cancer_categories, biomarkers FROM chunks
        """
    )

    newest_update = conn.execute(
        "SELECT MAX(last_updated) FROM trials WHERE status != 'REMOVED'"
    ).fetchone()[0] or ""
    removed_count = conn.execute(
        "SELECT COUNT(*) FROM trials WHERE status = 'REMOVED'"
    ).fetchone()[0] or 0
    active_count = n_trials - removed_count
    last_sync_at = _read_last_sync_at()
    now = datetime.now(timezone.utc).isoformat()
    meta_entries = {
        "schema_version": "2.1",
        "built_at": now,
        "last_sync_at": last_sync_at,
        "newest_trial_update": newest_update,
        "total_trials": str(active_count),
        "removed_trials": str(removed_count),
        "total_pubmed": str(n_pubmed),
        "total_fda_drugs": str(n_fda),
        "total_epi_records": str(n_epi),
        "total_chunks": str(len(all_chunks)),
        "embedding_backend": "fts5_bm25" if args.skip_vectors else "tfidf_bigram_45k+lsa_128d+fts5_bm25",
    }
    for k, v in meta_entries.items():
        conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (k, v))

    conn.commit()
    if not args.skip_vectors:
        build_vector_index(conn)
    conn.close()

    db_mb = target_db.stat().st_size / (1024 * 1024)
    print(f"\nDONE in {time.time() - start:.1f}s!")
    print(f"  Database:     {target_db} ({db_mb:.1f} MB)")
    print(f"  Trials:       {active_count:,} active ({removed_count:,} marked REMOVED)")
    print(f"  Newest upd.:  {newest_update or 'unknown'}")
    print(f"  Last sync:    {last_sync_at or 'unknown'}")
    print(f"  Chunks:       {len(all_chunks):,} (trials={len(c_trials):,}, pubmed={len(c_pubmed):,}, fda={len(c_fda):,}, epi={len(c_epi):,})")


if __name__ == "__main__":
    main()
