#!/usr/bin/env python3
"""Build 50 synthetic patient profiles for matcher evaluation strictly from raw
ClinicalTrials.gov v2 protocol records (NOT from the matcher's own output).

Every profile and every expected trial judgment is marked "needs human review"
and stores verbatim protocol quotes checked against raw_trials/<NCT>.json.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "backend" / "data" / "raw_trials"
DB_PATH = REPO_ROOT / "backend" / "data" / "trialscope.db"
OUT_PATH = REPO_ROOT / "backend" / "evals" / "matcher_eval_profiles.json"


def clean_ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def load_raw(nct_id: str) -> Optional[dict[str, Any]]:
    p = RAW_DIR / f"{nct_id}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def parse_age_years(raw: str) -> Optional[float]:
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(year|month|week|day)", raw.lower())
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2)
    if unit.startswith("year"):
        return val
    if unit.startswith("month"):
        return val / 12.0
    if unit.startswith("week"):
        return val / 52.0
    return val / 365.0


def extract_verbatim_quote(text: str, patterns: list[str], fallback_len: int = 200) -> str:
    """Return a clean verbatim substring from raw eligibility criteria matching one of patterns."""
    norm = clean_ws(text)
    if not norm:
        return ""
    for pat in patterns:
        m = re.search(pat, norm, re.IGNORECASE)
        if m:
            start = max(0, m.start() - 45)
            end = min(len(norm), m.end() + 130)
            # Snap to word boundaries where possible
            if start > 0:
                sp = norm.find(" ", start)
                if 0 <= sp < m.start():
                    start = sp + 1
            if end < len(norm):
                sp = norm.rfind(" ", m.end(), end)
                if sp > m.end():
                    end = sp
            return norm[start:end].strip()
    return norm[:fallback_len].strip()


def find_candidates(
    conn: sqlite3.Connection,
    cancer_type: str,
    *,
    de_recruiting: bool = False,
    study_type: str = "INTERVENTIONAL",
    limit: int = 80,
) -> list[sqlite3.Row]:
    sql = """
        SELECT nct_id, title, status, study_type, sex, min_age_raw, max_age_raw,
               min_age_years, max_age_years, biomarkers, cancer_categories,
               has_de_site, de_site_status, is_pediatric
        FROM trials
        WHERE status = 'RECRUITING'
          AND cancer_categories LIKE ?
    """
    params: list[Any] = [f'%"{cancer_type}"%']
    if study_type:
        sql += " AND study_type = ?"
        params.append(study_type)
    if de_recruiting:
        sql += " AND has_de_site = 1 AND de_site_status = 'RECRUITING'"
    sql += " ORDER BY has_de_site DESC, CASE WHEN de_site_status='RECRUITING' THEN 0 ELSE 1 END, enrollment DESC LIMIT ?"
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def assess_raw_eligibility(
    raw: dict[str, Any],
    profile: dict[str, Any],
) -> tuple[str, str, str]:
    """Rule-independent heuristic reading ONLY raw protocol metadata & text.
    Returns (label, reason, verbatim_quote). Label is 'eligible', 'ineligible', or 'uncertain'.
    Every output is explicitly flagged for human clinical review.
    """
    em = raw.get("eligibility") or {}
    crit = clean_ws(em.get("criteria") or "")
    title = clean_ws(raw.get("brief_title") or "")
    conds = " ".join(raw.get("conditions") or []).lower()
    st_type = (raw.get("study_type") or "").upper()
    ov_status = (raw.get("overall_status") or "").upper()
    gender = (em.get("gender") or "ALL").upper()
    min_age = parse_age_years(em.get("min_age") or "")
    max_age = parse_age_years(em.get("max_age") or "")

    p_age = profile.get("age")
    p_sex = (profile.get("sex") or "ALL").upper()
    p_stage = (profile.get("stage") or "").lower()
    p_bio = [b.lower() for b in (profile.get("biomarkers") or [])]
    p_prior = [t.lower() for t in (profile.get("prior_treatments") or [])]
    p_ecog = profile.get("ecog")

    # 1. Closed study check
    if ov_status not in ("RECRUITING", "NOT_YET_RECRUITING"):
        return ("ineligible", f"Trial overall status is {ov_status}, not recruiting.", f"overall_status: {ov_status}")

    # 2. Age checks from structured protocol fields
    if p_age is not None and min_age is not None and p_age < min_age:
        q = extract_verbatim_quote(crit, [r"age\s*(?:>=|≥|of at least|older)\s*\d+", r"years of age"]) or f"min_age: {em.get('min_age')}"
        return ("ineligible", f"Patient age {p_age} is below protocol minimum ({em.get('min_age')}).", q)
    if p_age is not None and max_age is not None and p_age > max_age:
        q = extract_verbatim_quote(crit, [r"age\s*(?:<=|≤|under|less than)\s*\d+", r"years of age"]) or f"max_age: {em.get('max_age')}"
        return ("ineligible", f"Patient age {p_age} exceeds protocol maximum ({em.get('max_age')}).", q)

    # 3. Sex check from structured protocol field
    if p_sex in ("MALE", "FEMALE") and gender in ("MALE", "FEMALE") and p_sex != gender:
        return ("ineligible", f"Protocol restricts sex to {gender}, patient is {p_sex}.", f"gender: {gender}")

    # 4. Breast receptor conflict checks against protocol title/inclusion
    if profile["cancer_type"].lower() == "breast":
        inc = crit.split("Exclusion Criteria")[0] if "Exclusion Criteria" in crit else crit
        title_l = title.lower()
        if "tnbc" in p_bio:
            if re.search(r"\bher-?2\s*(?:positive|\+)\b", title_l) and not re.search(r"her-?2\s*(?:negative|-|low)", title_l):
                q = extract_verbatim_quote(inc, [r"HER-?2[- ]?(?:positive|\+)"], 180)
                if q:
                    return ("ineligible", "Protocol requires HER2-positive breast cancer; patient is TNBC (HER2-negative).", q)
            if re.search(r"\b(?:hr|er)\s*(?:positive|\+)\b|hormone[- ]receptor[- ]positive|hormone sensitive", title_l) and "triple negative" not in title_l and "tnbc" not in title_l:
                q = extract_verbatim_quote(inc, [r"hormone[- ]receptor|estrogen receptor|ER[- ]?(?:positive|\+)|HR[- ]?(?:positive|\+)"], 180)
                if q:
                    return ("ineligible", "Protocol targets hormone-receptor-positive breast cancer; patient is TNBC.", q)
        if "her2+" in p_bio:
            if re.search(r"her-?2[- ]?negative|triple[- ]negative|\btnbc\b", title_l) and not re.search(r"her-?2[- ]?(?:positive|\+)", title_l):
                q = extract_verbatim_quote(inc, [r"HER-?2[- ]?negative|triple[- ]negative|ER-?negative"], 180)
                if q:
                    return ("ineligible", "Protocol requires HER2-negative or TNBC disease; patient is HER2+.", q)
        if "hr+/er+" in p_bio and "her2+" not in p_bio:
            if re.search(r"triple[- ]negative|\btnbc\b", title_l) and "hr+" not in title_l and "er+" not in title_l:
                q = extract_verbatim_quote(inc, [r"triple[- ]negative|ER\)?-negative|estrogen receptor.*negative"], 180)
                if q:
                    return ("ineligible", "Protocol requires triple-negative breast cancer; patient is HR+/ER+.", q)

    # 5. Stage early vs metastatic/unresectable
    inc = crit.split("Exclusion Criteria")[0] if "Exclusion Criteria" in crit else crit
    if any(s in p_stage for s in ("stage i", "stage ii")) and "iv" not in p_stage and "metastatic" not in p_stage:
        if re.search(r"\b(?:metastatic|stage iv|unresectable|advanced)\b", title.lower()) and not re.search(r"\bearly[- ]stage|stage i\b|stage ii\b|adjuvant|neoadjuvant\b", title.lower()):
            q = extract_verbatim_quote(inc, [r"metastatic|stage IV|unresectable|locally advanced"], 180)
            if q:
                return ("ineligible", "Protocol enrolls metastatic/locally advanced/unresectable disease; patient is early-stage.", q)

    # 6. Prior-treatment-naive vs pCR/residual/previously-treated requirement
    if not p_prior:
        if re.search(r"pathologic complete response|residual (?:invasive )?disease|previously[- ]treated|after (?:prior|neoadjuvant)|who had a pathologic", title.lower()):
            q = extract_verbatim_quote(inc, [r"pathologic complete response|residual (?:invasive )?(?:breast )?(?:cancer|disease)|prior (?:systemic|chemotherapy|neoadjuvant)|previously treated"], 180)
            if q:
                return ("ineligible", "Protocol requires prior treatment, pCR, or residual disease; patient has no prior treatment.", q)

    # 7. ECOG restriction
    if p_ecog is not None and p_ecog >= 3:
        m = re.search(r"ECOG[^.]{0,50}(?:0\s*[-–to/]+\s*1|0\s*(?:or|,)\s*1|0\s*[-–to/]+\s*2|≤\s*[12]|<=\s*[12])", inc, re.I)
        if m:
            q = extract_verbatim_quote(inc, [re.escape(m.group(0)[:25])], 180)
            return ("ineligible", f"Patient ECOG {p_ecog} exceeds protocol ECOG limit.", q)

    # 8. Observational / non-interventional check when patient seeks treatment trial
    if st_type == "OBSERVATIONAL":
        return ("uncertain", "Observational study (non-interventional); not a treatment trial.", f"study_type: {st_type}")

    # 9. Positive protocol match check (needs cancer keyword + criteria quote)
    c_kw = profile["cancer_type"].lower().replace(" & ", "|").split("|")[0]
    kw_map = {
        "breast": r"breast",
        "lung": r"lung|nsclc|sclc|bronchogenic",
        "colorectal": r"colorectal|colon|rectal",
        "prostate": r"prostate",
        "melanoma": r"melanoma",
        "leukemia": r"leukemia|\baml\b|\ball\b|\bcll\b|\bcml\b",
        "lymphoma": r"lymphoma|hodgkin|myeloma|b-cell",
        "ovarian": r"ovarian|fallopian|peritoneal",
        "pancreatic": r"pancrea",
        "kidney": r"kidney|renal|\brcc\b",
        "bladder": r"bladder|urothelial",
        "brain": r"glioma|glioblastoma|brain|medulloblastoma|cns|neuro-oncology",
        "liver": r"liver|hepatocellular|\bhcc\b|biliary|cholangio",
        "gastric": r"gastric|stomach|esophageal|gastroesophageal",
        "head": r"head and neck|oral|laryn|pharyn|oropharyn|hnscc",
        "endometrial": r"endometrial|uterine",
        "thyroid": r"thyroid",
        "pediatric": r"pediatric|child|adolescent|osteosarcoma|neuroblastoma|medulloblastoma|leukemia|glioma",
    }
    pat = kw_map.get(c_kw, re.escape(c_kw))
    if not re.search(pat, title.lower() + " " + conds):
        return ("ineligible", f"Trial conditions do not appear to cover {profile['cancer_type']} cancer.", (conds or title)[:160])

    # Avoid marking vague registry/screening studies as clearly eligible
    if re.search(r"registry|biobank|repository|tissue collection|follow-up only|questionnaire|survey", title.lower()):
        return ("uncertain", "Registry, biobank, or survey study rather than primary treatment protocol.", title[:160])

    # Must NOT have an unmet biomarker explicitly in the title
    bio_title_checks = [
        ("her2+", r"her-?2[- ]?(?:positive|\+)"),
        ("tnbc", r"triple[- ]negative|\btnbc\b"),
        ("egfr", r"\begfr\b"),
        ("alk", r"\balk\b"),
        ("kras", r"\bkras\b"),
        ("braf", r"\bbraf\b"),
        ("brca1/2", r"\bbrca\b"),
        ("tp53", r"\btp53\b"),
        ("ros1", r"\bros1\b"),
        ("ntrk", r"\bntrk\b"),
    ]
    for bkey, bpat in bio_title_checks:
        if re.search(bpat, title.lower()) and bkey not in p_bio:
            # Skip generic "HER2-negative"
            if bkey == "her2+" and not re.search(r"her-?2[- ]?(?:positive|\+)", title.lower()):
                continue
            q = extract_verbatim_quote(inc, [bpat], 180)
            if q:
                return ("uncertain", f"Protocol title mentions biomarker {bkey.upper()} not confirmed in patient profile.", q)

    q = extract_verbatim_quote(inc, [pat, r"histologically confirmed|diagnosed with|inclusion criteria"], 190)
    if not q:
        q = title[:180]
    return ("eligible", f"Raw protocol status is RECRUITING, matches {profile['cancer_type']}, age/sex within bounds, no obvious hard exclusion detected from summary review.", q)


# 50 diverse synthetic profiles across 18 categories + tricky clinical edge cases
PROFILE_SPECS: list[dict[str, Any]] = [
    # Breast (7 profiles including tricky receptor/prior-tx/sex cases)
    {"id": "P01", "label": "Untreated Stage II TNBC, DE", "cancer_type": "Breast", "stage": "Stage II", "biomarkers": ["TNBC"], "age": 48, "sex": "FEMALE", "ecog": 0, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": True, "tags": ["tricky_naive_tnbc", "de_only"]},
    {"id": "P02", "label": "Untreated Stage II TNBC, corridor", "cancer_type": "Breast", "stage": "Stage II", "biomarkers": ["TNBC"], "age": 44, "sex": "FEMALE", "ecog": 1, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["tricky_naive_tnbc"]},
    {"id": "P03", "label": "Post-chemo Stage II TNBC", "cancer_type": "Breast", "stage": "Stage II", "biomarkers": ["TNBC"], "age": 52, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Chemotherapy", "Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["prior_tx"]},
    {"id": "P04", "label": "Metastatic HER2+ Breast", "cancer_type": "Breast", "stage": "Stage IV / Metastatic", "biomarkers": ["HER2+"], "age": 57, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Chemotherapy", "Targeted therapy"], "zip_code": "19901", "max_miles": 60, "de_only": False, "tags": ["her2_metastatic"]},
    {"id": "P05", "label": "Early HR+/ER+ Breast", "cancer_type": "Breast", "stage": "Stage I", "biomarkers": ["HR+/ER+"], "age": 61, "sex": "FEMALE", "ecog": 0, "prior_treatments": ["Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["hr_early"]},
    {"id": "P06", "label": "Male Breast Cancer (tricky sex filter)", "cancer_type": "Breast", "stage": "Stage II", "biomarkers": ["HR+/ER+"], "age": 66, "sex": "MALE", "ecog": 1, "prior_treatments": ["Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["tricky_sex"]},
    {"id": "P07", "label": "BRCA1/2 Metastatic Breast, high ECOG", "cancer_type": "Breast", "stage": "Stage IV / Metastatic", "biomarkers": ["BRCA1/2"], "age": 39, "sex": "FEMALE", "ecog": 3, "prior_treatments": ["Chemotherapy"], "zip_code": "19801", "max_miles": 60, "de_only": False, "tags": ["tricky_ecog3"]},

    # Lung (6 profiles)
    {"id": "P08", "label": "Young adult Stage II Lung, naive", "cancer_type": "Lung", "stage": "Stage II", "biomarkers": [], "age": 25, "sex": "MALE", "ecog": 0, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["young_adult"]},
    {"id": "P09", "label": "Stage IV EGFR+ NSCLC", "cancer_type": "Lung", "stage": "Stage IV / Metastatic", "biomarkers": ["EGFR"], "age": 63, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Targeted therapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["egfr"]},
    {"id": "P10", "label": "Stage III PD-L1+ Lung, Dover DE", "cancer_type": "Lung", "stage": "Stage III", "biomarkers": ["PD-L1/PD-1"], "age": 68, "sex": "MALE", "ecog": 1, "prior_treatments": ["Chemotherapy", "Radiation"], "zip_code": "19901", "max_miles": 60, "de_only": True, "tags": ["de_only", "pdl1"]},
    {"id": "P11", "label": "Stage IV ALK+ Lung", "cancer_type": "Lung", "stage": "Stage IV / Metastatic", "biomarkers": ["ALK"], "age": 49, "sex": "FEMALE", "ecog": 0, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["alk"]},
    {"id": "P12", "label": "Older adult Stage IV KRAS Lung", "cancer_type": "Lung", "stage": "Stage IV / Metastatic", "biomarkers": ["KRAS"], "age": 79, "sex": "MALE", "ecog": 2, "prior_treatments": ["Immunotherapy"], "zip_code": "19958", "max_miles": 80, "de_only": False, "tags": ["older_adult", "kras"]},
    {"id": "P13", "label": "Recurrent Lung, ECOG 3 (tricky)", "cancer_type": "Lung", "stage": "Recurrent", "biomarkers": [], "age": 72, "sex": "FEMALE", "ecog": 3, "prior_treatments": ["Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["tricky_ecog3"]},

    # Colorectal (4 profiles)
    {"id": "P14", "label": "Stage II Colorectal, post-surgery DE", "cancer_type": "Colorectal", "stage": "Stage II", "biomarkers": [], "age": 59, "sex": "MALE", "ecog": 0, "prior_treatments": ["Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": True, "tags": ["de_only"]},
    {"id": "P15", "label": "Stage IV MSI-H/dMMR Colorectal", "cancer_type": "Colorectal", "stage": "Stage IV / Metastatic", "biomarkers": ["MSI-H/dMMR"], "age": 53, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Chemotherapy"], "zip_code": "19801", "max_miles": 60, "de_only": False, "tags": ["msi_h"]},
    {"id": "P16", "label": "Stage IV KRAS Colorectal, naive", "cancer_type": "Colorectal", "stage": "Stage IV / Metastatic", "biomarkers": ["KRAS"], "age": 64, "sex": "MALE", "ecog": 1, "prior_treatments": [], "zip_code": "19901", "max_miles": 60, "de_only": False, "tags": ["kras"]},
    {"id": "P17", "label": "Stage III BRAF Colorectal", "cancer_type": "Colorectal", "stage": "Stage III", "biomarkers": ["BRAF"], "age": 55, "sex": "FEMALE", "ecog": 0, "prior_treatments": ["Surgery", "Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["braf"]},

    # Prostate (3 profiles)
    {"id": "P18", "label": "Metastatic Prostate, DE", "cancer_type": "Prostate", "stage": "Stage IV / Metastatic", "biomarkers": ["PSA/AR"], "age": 71, "sex": "MALE", "ecog": 1, "prior_treatments": ["Hormone therapy"], "zip_code": "19713", "max_miles": 60, "de_only": True, "tags": ["de_only"]},
    {"id": "P19", "label": "High-risk localized Prostate", "cancer_type": "Prostate", "stage": "Stage II", "biomarkers": [], "age": 67, "sex": "MALE", "ecog": 0, "prior_treatments": [], "zip_code": "19901", "max_miles": 60, "de_only": False, "tags": ["early_stage"]},
    {"id": "P20", "label": "BRCA1/2 Metastatic Prostate", "cancer_type": "Prostate", "stage": "Stage IV / Metastatic", "biomarkers": ["BRCA1/2"], "age": 62, "sex": "MALE", "ecog": 1, "prior_treatments": ["Hormone therapy", "Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["brca"]},

    # Melanoma (3 profiles)
    {"id": "P21", "label": "Stage IV BRAF Melanoma", "cancer_type": "Melanoma", "stage": "Stage IV / Metastatic", "biomarkers": ["BRAF"], "age": 46, "sex": "MALE", "ecog": 0, "prior_treatments": ["Immunotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["braf"]},
    {"id": "P22", "label": "Stage III Melanoma, PD-L1", "cancer_type": "Melanoma", "stage": "Stage III", "biomarkers": ["PD-L1/PD-1"], "age": 54, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["pdl1"]},
    {"id": "P23", "label": "Older adult Melanoma, naive", "cancer_type": "Melanoma", "stage": "Stage II", "biomarkers": [], "age": 82, "sex": "MALE", "ecog": 1, "prior_treatments": [], "zip_code": "19958", "max_miles": 80, "de_only": False, "tags": ["older_adult"]},

    # Leukemia (3 profiles including age-cap trap)
    {"id": "P24", "label": "Older adult AML, age-cap test (tricky)", "cancer_type": "Leukemia", "stage": "Not sure", "biomarkers": ["FLT3"], "age": 78, "sex": "MALE", "ecog": 1, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["tricky_age_max"]},
    {"id": "P25", "label": "Young adult B-ALL, age 28", "cancer_type": "Leukemia", "stage": "Recurrent", "biomarkers": [], "age": 28, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["young_adult"]},
    {"id": "P26", "label": "Adult CLL, IDH1/2", "cancer_type": "Leukemia", "stage": "Not sure", "biomarkers": ["IDH1/2"], "age": 69, "sex": "MALE", "ecog": 0, "prior_treatments": [], "zip_code": "19801", "max_miles": 60, "de_only": True, "tags": ["de_only"]},

    # Lymphoma (3 profiles)
    {"id": "P27", "label": "Recurrent Lymphoma, adult DE", "cancer_type": "Lymphoma", "stage": "Recurrent", "biomarkers": [], "age": 58, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": True, "tags": ["de_only"]},
    {"id": "P28", "label": "Stage III Lymphoma, naive", "cancer_type": "Lymphoma", "stage": "Stage III", "biomarkers": [], "age": 42, "sex": "MALE", "ecog": 0, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["naive"]},
    {"id": "P29", "label": "Older adult Lymphoma, ECOG 2", "cancer_type": "Lymphoma", "stage": "Stage IV / Metastatic", "biomarkers": [], "age": 76, "sex": "FEMALE", "ecog": 2, "prior_treatments": ["Immunotherapy", "Chemotherapy"], "zip_code": "19901", "max_miles": 60, "de_only": False, "tags": ["older_adult"]},

    # Ovarian (2 profiles)
    {"id": "P30", "label": "BRCA1/2 Stage III Ovarian", "cancer_type": "Ovarian", "stage": "Stage III", "biomarkers": ["BRCA1/2"], "age": 56, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Surgery", "Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["brca"]},
    {"id": "P31", "label": "Recurrent Ovarian, DE", "cancer_type": "Ovarian", "stage": "Recurrent", "biomarkers": [], "age": 63, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": True, "tags": ["de_only"]},

    # Pancreatic (3 profiles)
    {"id": "P32", "label": "Stage IV Pancreatic, naive", "cancer_type": "Pancreatic", "stage": "Stage IV / Metastatic", "biomarkers": ["KRAS"], "age": 65, "sex": "MALE", "ecog": 1, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["naive", "kras"]},
    {"id": "P33", "label": "Stage II Pancreatic, post-surgery", "cancer_type": "Pancreatic", "stage": "Stage II", "biomarkers": [], "age": 68, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Surgery"], "zip_code": "19901", "max_miles": 60, "de_only": False, "tags": ["early_stage"]},
    {"id": "P34", "label": "Recurrent Pancreatic, BRCA", "cancer_type": "Pancreatic", "stage": "Recurrent", "biomarkers": ["BRCA1/2"], "age": 61, "sex": "MALE", "ecog": 2, "prior_treatments": ["Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["brca"]},

    # Kidney (2 profiles)
    {"id": "P35", "label": "Stage IV Kidney, PD-L1", "cancer_type": "Kidney", "stage": "Stage IV / Metastatic", "biomarkers": ["PD-L1/PD-1"], "age": 62, "sex": "MALE", "ecog": 1, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["pdl1"]},
    {"id": "P36", "label": "Stage III Kidney, DE", "cancer_type": "Kidney", "stage": "Stage III", "biomarkers": [], "age": 54, "sex": "FEMALE", "ecog": 0, "prior_treatments": ["Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": True, "tags": ["de_only"]},

    # Bladder (2 profiles)
    {"id": "P37", "label": "Stage IV Bladder, prior chemo", "cancer_type": "Bladder", "stage": "Stage IV / Metastatic", "biomarkers": [], "age": 70, "sex": "MALE", "ecog": 1, "prior_treatments": ["Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["prior_tx"]},
    {"id": "P38", "label": "Stage II Bladder, naive", "cancer_type": "Bladder", "stage": "Stage II", "biomarkers": [], "age": 66, "sex": "FEMALE", "ecog": 0, "prior_treatments": [], "zip_code": "19901", "max_miles": 60, "de_only": False, "tags": ["early_stage"]},

    # Brain (2 profiles)
    {"id": "P39", "label": "Recurrent Glioblastoma, adult", "cancer_type": "Brain", "stage": "Recurrent", "biomarkers": [], "age": 52, "sex": "MALE", "ecog": 1, "prior_treatments": ["Surgery", "Radiation", "Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["recurrent"]},
    {"id": "P40", "label": "Newly diagnosed Brain tumor, IDH1/2", "cancer_type": "Brain", "stage": "Not sure", "biomarkers": ["IDH1/2"], "age": 38, "sex": "FEMALE", "ecog": 0, "prior_treatments": ["Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["idh"]},

    # Liver (2 profiles)
    {"id": "P41", "label": "Unresectable/Stage IV Liver, naive", "cancer_type": "Liver", "stage": "Stage IV / Metastatic", "biomarkers": [], "age": 64, "sex": "MALE", "ecog": 1, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["naive"]},
    {"id": "P42", "label": "Stage II Liver, post-surgery", "cancer_type": "Liver", "stage": "Stage II", "biomarkers": [], "age": 58, "sex": "FEMALE", "ecog": 0, "prior_treatments": ["Surgery"], "zip_code": "19901", "max_miles": 60, "de_only": False, "tags": ["early_stage"]},

    # Gastric (2 profiles)
    {"id": "P43", "label": "HER2+ Stage IV Gastric", "cancer_type": "Gastric", "stage": "Stage IV / Metastatic", "biomarkers": ["HER2+"], "age": 60, "sex": "MALE", "ecog": 1, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["her2"]},
    {"id": "P44", "label": "Stage III Gastric, prior chemo", "cancer_type": "Gastric", "stage": "Stage III", "biomarkers": [], "age": 55, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Chemotherapy"], "zip_code": "19801", "max_miles": 60, "de_only": False, "tags": ["prior_tx"]},

    # Head & Neck (2 profiles)
    {"id": "P45", "label": "Recurrent Head & Neck, PD-L1", "cancer_type": "Head & Neck", "stage": "Recurrent", "biomarkers": ["PD-L1/PD-1"], "age": 59, "sex": "MALE", "ecog": 1, "prior_treatments": ["Radiation", "Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["pdl1"]},
    {"id": "P46", "label": "Stage II Head & Neck, naive", "cancer_type": "Head & Neck", "stage": "Stage II", "biomarkers": [], "age": 51, "sex": "FEMALE", "ecog": 0, "prior_treatments": [], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["naive"]},

    # Endometrial (1 profile)
    {"id": "P47", "label": "MSI-H Stage IV Endometrial", "cancer_type": "Endometrial", "stage": "Stage IV / Metastatic", "biomarkers": ["MSI-H/dMMR"], "age": 64, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Surgery", "Chemotherapy"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["msi_h"]},

    # Thyroid (1 profile)
    {"id": "P48", "label": "Recurrent Thyroid, BRAF", "cancer_type": "Thyroid", "stage": "Recurrent", "biomarkers": ["BRAF"], "age": 47, "sex": "FEMALE", "ecog": 0, "prior_treatments": ["Surgery"], "zip_code": "19713", "max_miles": 60, "de_only": False, "tags": ["braf"]},

    # Pediatric (2 tricky age profiles)
    {"id": "P49", "label": "Pediatric age 10 (tricky adult-only exclusion)", "cancer_type": "Pediatric", "stage": "Recurrent", "biomarkers": [], "age": 10, "sex": "MALE", "ecog": 1, "prior_treatments": ["Chemotherapy"], "zip_code": "19803", "max_miles": 60, "de_only": False, "include_pediatric": True, "tags": ["tricky_pediatric"]},
    {"id": "P50", "label": "Pediatric age 16, Brain/CNS", "cancer_type": "Pediatric", "stage": "Not sure", "biomarkers": [], "age": 16, "sex": "FEMALE", "ecog": 1, "prior_treatments": ["Surgery"], "zip_code": "19803", "max_miles": 60, "de_only": False, "include_pediatric": True, "tags": ["tricky_pediatric"]},
]


def main() -> None:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    # Pre-fetch notable tricky raw negative controls directly from DB metadata
    def pick_first(sql: str) -> Optional[str]:
        row = conn.execute(sql).fetchone()
        return row["nct_id"] if row else None

    fixed_traps: dict[str, list[str]] = {
        "P01": ["NCT05812807", "NCT06876714", "NCT03418961"],  # pCR, HER2+ pCR, metastatic HER2+
        "P02": ["NCT05812807", "NCT06876714", "NCT07007559"],  # pCR, HER2+ pCR, metastatic HER2+
        "P06": ["NCT02945579", "NCT01766297"],                 # FEMALE-only breast trials
        "P24": ["NCT03150693", "NCT02390752", "NCT02650414"],  # age <= 39 / 35 / 29 caps
        "P49": ["NCT05929768", "NCT06876714", "NCT04267848"],  # 18+ adult-only trials
        "P50": ["NCT05929768", "NCT04267848"],                 # 18+ adult-only trials
    }
    # Add a terminated/closed DE trial trap for several profiles
    closed_de = pick_first(
        "SELECT nct_id FROM trials WHERE has_de_site=1 AND status='TERMINATED' AND cancer_categories LIKE '%\"Breast\"%' AND why_stopped != '' LIMIT 1"
    )
    if closed_de:
        fixed_traps["P01"].append(closed_de)

    profiles_out: list[dict[str, Any]] = []
    total_pos = 0
    total_neg = 0

    for spec in PROFILE_SPECS:
        cands = find_candidates(conn, spec["cancer_type"], de_recruiting=bool(spec.get("de_only")))
        if len(cands) < 12 and spec.get("de_only"):
            cands = find_candidates(conn, spec["cancer_type"], de_recruiting=False)

        positives: list[dict[str, Any]] = []
        negatives: list[dict[str, Any]] = []
        seen: set[str] = set()

        # First evaluate explicit clinical trap NCT IDs
        for nid in fixed_traps.get(spec["id"], []):
            raw = load_raw(nid)
            if not raw or nid in seen:
                continue
            seen.add(nid)
            lbl, reason, quote = assess_raw_eligibility(raw, spec)
            entry = {
                "nct_id": nid,
                "title": clean_ws(raw.get("brief_title") or ""),
                "expected_label": lbl if lbl != "uncertain" else "ineligible",
                "reason": reason,
                "protocol_quote": quote,
                "quote_source": "raw_trials_json",
                "review_status": "needs human review",
            }
            if entry["expected_label"] == "eligible":
                positives.append(entry)
            else:
                negatives.append(entry)

        # Scan raw protocols for up to 3 eligible + 2 ineligible from same cancer type
        for r in cands:
            nid = r["nct_id"]
            if nid in seen:
                continue
            raw = load_raw(nid)
            if not raw:
                continue
            lbl, reason, quote = assess_raw_eligibility(raw, spec)
            if lbl == "eligible" and len(positives) < 3:
                seen.add(nid)
                positives.append({
                    "nct_id": nid,
                    "title": clean_ws(raw.get("brief_title") or ""),
                    "expected_label": "eligible",
                    "reason": reason,
                    "protocol_quote": quote,
                    "quote_source": "raw_trials_json",
                    "review_status": "needs human review",
                })
            elif lbl == "ineligible" and len(negatives) < 3:
                seen.add(nid)
                negatives.append({
                    "nct_id": nid,
                    "title": clean_ws(raw.get("brief_title") or ""),
                    "expected_label": "ineligible",
                    "reason": reason,
                    "protocol_quote": quote,
                    "quote_source": "raw_trials_json",
                    "review_status": "needs human review",
                })
            if len(positives) >= 3 and len(negatives) >= 3:
                break

        # Ensure every profile has at least 1 wrong-cancer negative control if fewer than 2 negatives
        if len(negatives) < 2:
            other_cat = "Prostate" if spec["cancer_type"] != "Prostate" else "Breast"
            if spec["sex"] == "FEMALE" and other_cat == "Prostate":
                other_cat = "Prostate"
            ctrl_row = conn.execute(
                "SELECT nct_id FROM trials WHERE status='RECRUITING' AND study_type='INTERVENTIONAL' AND cancer_categories LIKE ? AND cancer_categories NOT LIKE ? LIMIT 1",
                (f'%"{other_cat}"%', f'%"{spec["cancer_type"]}"%'),
            ).fetchone()
            if ctrl_row and ctrl_row["nct_id"] not in seen:
                raw = load_raw(ctrl_row["nct_id"])
                if raw:
                    seen.add(ctrl_row["nct_id"])
                    lbl, reason, quote = assess_raw_eligibility(raw, spec)
                    negatives.append({
                        "nct_id": ctrl_row["nct_id"],
                        "title": clean_ws(raw.get("brief_title") or ""),
                        "expected_label": "ineligible",
                        "reason": reason if lbl == "ineligible" else f"Wrong primary cancer type ({other_cat} trial vs {spec['cancer_type']} patient).",
                        "protocol_quote": quote,
                        "quote_source": "raw_trials_json",
                        "review_status": "needs human review",
                    })

        total_pos += len(positives)
        total_neg += len(negatives)
        profiles_out.append({
            "profile_id": spec["id"],
            "label": spec["label"],
            "tags": spec.get("tags", []),
            "review_status": "needs human review",
            "patient": {
                "cancer_type": spec["cancer_type"],
                "stage": spec["stage"],
                "biomarkers": spec["biomarkers"],
                "age": spec["age"],
                "sex": spec["sex"],
                "ecog": spec["ecog"],
                "prior_treatments": spec["prior_treatments"],
                "zip_code": spec["zip_code"],
                "max_miles": spec["max_miles"],
                "de_only": bool(spec.get("de_only", False)),
                "include_pediatric": bool(spec.get("include_pediatric", False)),
                "include_active_not_recruiting": False,
            },
            "expected_trials": positives + negatives,
        })

    assert len(profiles_out) == 50, f"Expected 50 profiles, got {len(profiles_out)}"
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "raw ClinicalTrials.gov v2 protocol JSONs (NOT generated from matcher output)",
        "review_status": "needs human review",
        "published": False,
        "profile_count": len(profiles_out),
        "total_expected_eligible": total_pos,
        "total_expected_ineligible": total_neg,
        "profiles": profiles_out,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {len(profiles_out)} profiles ({total_pos} eligible, {total_neg} ineligible) -> {OUT_PATH}")


if __name__ == "__main__":
    main()
