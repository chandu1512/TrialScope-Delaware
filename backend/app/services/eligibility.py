"""
Honest, Protocol-Cited Eligibility Pre-Screener for TrialScope Delaware v2.

Enforces hard clinical guards so scores never inflate mismatched trials:
1. Primary cancer type must match trial title/conditions (not incidental mentions).
2. Stage / metastatic conflicts (e.g., Stage II patient vs. metastatic-only trial)
   are explicitly flagged and capped below 50 (needs_review).
3. Biomarker conflicts (e.g., TNBC vs. ER+/HR+/HER2+ trial) are explicitly flagged
   and capped below 45; missing required biomarker matches cap below 50.
4. Exclusion criteria are never counted as positive biomarker matches.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.models.schemas import (
    CriterionCheck,
    MatchedTrial,
    MatchResponse,
    PatientProfile,
    TrialSummaryCard,
)
from app.services.db import get_conn
from app.utils.geo import haversine_miles, resolve_coords

# Strict primary cancer patterns checked against title + conditions (not full exclusion text)
CANCER_PRIMARY_RE: dict[str, re.Pattern[str]] = {
    "breast": re.compile(r"\bbreast\b|\btnbc\b|\bductal carcinoma\b|\blobular carcinoma\b|\bdcis\b", re.I),
    "lung": re.compile(r"\blung\b|\bnsclc\b|\bsclc\b|\bmesothelioma\b|\bnon-small[- ]cell\b|\bsmall[- ]cell lung\b", re.I),
    "colorectal": re.compile(r"\bcolorectal\b|\bcolon\b|\brectal\b|\bcrc\b", re.I),
    "prostate": re.compile(r"\bprostate\b|\bprostatic\b|\bmcrpc\b", re.I),
    "melanoma": re.compile(r"\bmelanoma\b", re.I),
    "pancreatic": re.compile(r"\bpancrea\w*\b|\bpdac\b", re.I),
    "ovarian": re.compile(r"\bovari\w*\b|\bfallopian\b|\bperitoneal\b", re.I),
    "leukemia": re.compile(r"\bleukemi\w*\b|\baml\b|\bcll\b|\bcml\b|\bacute lymphoblastic\b", re.I),
    "lymphoma": re.compile(r"\blymphoma\b|\bhodgkin\b|\bdlbcl\b|\bmyeloma\b", re.I),
    "bladder": re.compile(r"\bbladder\b|\burothelial\b", re.I),
    "kidney": re.compile(r"\bkidney\b|\brenal cell\b|\brcc\b", re.I),
    "liver": re.compile(r"\bliver\b|\bhepatocellular\b|\bhcc\b|\bbiliary\b|\bcholangiocarcinoma\b", re.I),
    "brain": re.compile(r"\bbrain\b|\bglioblastoma\b|\bglioma\b|\bastrocytoma\b", re.I),
    "head & neck": re.compile(r"\bhead and neck\b|\boropharyngeal\b|\blaryngeal\b|\bhnscc\b|\boral cavity\b", re.I),
    "thyroid": re.compile(r"\bthyroid\b", re.I),
    "endometrial": re.compile(r"\bendometrial\b|\buterine\b|\bcervical\b", re.I),
    "gastric": re.compile(r"\bgastric\b|\bstomach\b|\besophageal\b", re.I),
}

# Positive-inclusion biomarker patterns (checked against title + conditions + inclusion text ONLY)
BM_MATCH_RE: dict[str, re.Pattern[str]] = {
    "TNBC": re.compile(r"\btriple[- ]negative\b|\btnbc\b|\ber[- ]?negative.{0,30}her[- ]?2[- ]?negative\b", re.I),
    "HER2+": re.compile(r"\bher[- ]?2[- ]?(?:positive|\+|overexpress|amplif)\b", re.I),
    "HR+/ER+": re.compile(r"\b(?:hr|er|pr)[- ]?(?:positive|\+)\b|\bhormone[- ]receptor[- ]positive\b|\bhormone[- ]sensitive\b|\bestrogen[- ]receptor[- ]positive\b", re.I),
    "BRCA1/2": re.compile(r"\bbrca\s?[12]?\b", re.I),
    "EGFR": re.compile(r"\begfr\b", re.I),
    "KRAS": re.compile(r"\bkras\b|\bg12c\b", re.I),
    "ALK": re.compile(r"\balk[- ]?(?:positive|\+|rearrang|fusion|mutat)\b", re.I),
    "ROS1": re.compile(r"\bros[- ]?1\b", re.I),
    "BRAF": re.compile(r"\bbraf\b|\bv600e\b", re.I),
    "PD-L1/PD-1": re.compile(r"\bpd[- ]?l?1\b|\bpembrolizumab\b|\bnivolumab\b|\bimmunotherap\w*\b|\bcheckpoint\b", re.I),
    "MSI-H/dMMR": re.compile(r"\bmsi[- ]?h\b|\bdmmr\b|\bmismatch repair\b|\bmicrosatellite instability\b", re.I),
    "PIK3CA": re.compile(r"\bpik3ca\b|\bpten\b|\bakt1?\b", re.I),
}

METASTATIC_TITLE_RE = re.compile(
    r"(?<!non-)(?<!non )\bmetastatic\b|\bstage\s*(?:iv|4)\b|\badvanced solid\b|\bunresectable\b|\brelapsed\s*/\s*refractory\b|\badvanced or metastatic\b|\bcannot be treated with curative intent\b|\badvanced\s+(?:triple[- ]negative|tnbc|breast|lung|nsclc|sclc|colorectal|prostate|pancreatic|ovarian|melanoma|liver|hcc)\b",
    re.I,
)
DEEP_METASTATIC_RE = re.compile(
    r"(?<!non-)(?<!non )\b(?:locally recurrent unresectable or metastatic|stage\s*(?:iv|4)\s+invasive|stage\s*(?:iv|4)\s+(?:breast|lung|colorectal|prostate|tnbc)|cannot be treated with curative intent|distant metastas[ei]s\s+present|has spread to other parts|advanced\s+(?:triple[- ]negative|tnbc|breast|lung|nsclc|sclc|disease|malignancy)|unresectable,?\s*recurrent|metastatic\s+(?:triple[- ]negative|tnbc|breast|lung|nsclc|sclc|disease|cancer))\b",
    re.I,
)
PRIOR_TX_REQUIRED_RE = re.compile(
    r"\b(?:"
    r"pathologic(?:al)?\s+complete\s+response|"
    r"did\s+not\s+achieve\s+pcr|"
    r"who\s+(?:had|achieved|did\s+not\s+achieve)\s+(?:a\s+)?(?:pathologic(?:al)?\s+complete\s+response|pcr)|"
    r"residual\s+invasive\s+(?:breast|triple|tnbc|disease|cancer)|"
    r"residual\s+(?:disease|cancer)\s+(?:in\s+the\s+breast|after\s+(?:surgery|neoadjuvant|preoperative))|"
    r"exceptional\s+responders?\s+to\s+neoadjuvant|"
    r"(?:following|after)\s+(?:surgery\s+and\s+)?(?:neoadjuvant|preoperative)\s+(?:chemotherapy|systemic\s+therapy|therapy)|"
    r"completed\s+(?:prior\s+|standard\s+)?(?:therapy|chemotherapy|treatment)\s+for\s+primary|"
    r"progressed\s+(?:after|on|following)\s+(?:at\s+least\s+one|>=?\s*1|prior)|"
    r"(?:must\s+have\s+received|received)\s+at\s+least\s+(?:one|1|two|2)\s+prior|"
    r"given\s+after\s+surgery\b"
    r")\b",
    re.I,
)
NON_TX_STUDY_RE = re.compile(
    r"\b(?:biobank|tissue\s+(?:and\s+blood\s+)?samples?|biospecimen\s+collection|case[- ]control|observational\s+(?:study|case)|surveillance\s+markers|liquid\s+biopsy|molecular\s+residual\s+disease\s+detection|collects\s+(?:multiple\s+)?(?:tissue|blood)|cross[- ]sectional\s+study|cognitive\s+(?:function|training)|breast\s+cancer\s+screening|\bcesm\b|\bbpet\b|\bpet-dbt\b|gammapod\s+registry|cannabis/cannabinoid\s+use)\b",
    re.I,
)
DCIS_ONLY_RE = re.compile(r"\bdcis\b|ductal carcinoma in situ", re.I)
EARLY_TITLE_RE = re.compile(
    r"\bearly[- ]stage\b|\bearly\b|\bstage\s*(?:i|ii|iii|1|2|3)\b|\bneoadjuvant\b|\badjuvant\b|\bnon[- ]metastatic\b|\bresectable\b|\boperative\b|\blocalized\b|\bdcis\b",
    re.I,
)
BASKET_TITLE_RE = re.compile(
    r"\badvanced solid tumors?\b|\bsolid tumors?\b|\bmultiple (?:solid )?tumors?\b|\bpan[- ]cancer\b|\bbasket\b",
    re.I,
)

# Mutually exclusive breast receptor conflicts
ER_HER2_POS_RE = re.compile(
    r"\ber[- ]?positive\b|\ber\+|\ber\+her2[- ]|\bhr[- ]?positive\b|\bhr\+|\bhormone[- ]receptor[- ]positive\b|\bhormone[- ]sensitive\b|\bendocrine therapy\b|\bher[- ]?2[- ]?positive\b|\bher[- ]?2\+",
    re.I,
)
TNBC_TITLE_RE = re.compile(r"\btriple[- ]negative\b|\btnbc\b", re.I)


def _positive_protocol_match(text: str, pattern: re.Pattern[str]) -> re.Match[str] | None:
    """Find first match NOT immediately negated (e.g. skip 'no evidence of metastatic', 'non-metastatic')."""
    neg_rx = re.compile(r"\b(?:no|not|without|non|never|no\s+evidence\s+of|absence\s+of|exclude[sd]?|free\s+of)\s*[- ]?\s*$", re.I)
    for m in pattern.finditer(text or ""):
        prefix = (text or "")[max(0, m.start() - 32) : m.start()]
        if neg_rx.search(prefix):
            continue
        return m
    return None

EXCLUSION_FLAGS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "Prior treatment restrictions",
        re.compile(r"prior\s+(?:anti[- ]?pd[- ]?1|immunotherap|checkpoint|chemotherapy|targeted|systemic)\w*", re.I),
        "Ask your oncologist whether your previous treatments count as excluded prior therapy.",
    ),
    (
        "Brain / CNS metastases",
        re.compile(r"(?:active|untreated|symptomatic)\s+(?:brain|cns|central nervous system)\s+metastas", re.I),
        "Check if imaging is required to rule out active CNS metastases.",
    ),
    (
        "Organ function & labs",
        re.compile(r"(?:adequate|normal)\s+(?:organ|hematologic|hepatic|renal|bone marrow)\s+function", re.I),
        "Confirm recent CBC, liver, and kidney lab values meet protocol thresholds.",
    ),
    (
        "Autoimmune / steroid exclusions",
        re.compile(r"autoimmune\s+disease|systemic\s+corticosteroid", re.I),
        "Discuss any autoimmune history or current steroid medications.",
    ),
]


def _clean_ct_text(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\\([><=_\[\]()*#-])", r"\1", text)


def _extract_snippet(text: str, pattern: re.Pattern[str], window: int = 110) -> str:
    if not text:
        return ""
    cleaned = _clean_ct_text(text)
    m = pattern.search(cleaned)
    if not m:
        return ""
    start = max(0, m.start() - 40)
    end = min(len(cleaned), m.end() + window)
    snippet = re.sub(r"\s+", " ", cleaned[start:end]).strip()
    return f"...{snippet}..." if start > 0 else f"{snippet}..."


def match_patient_to_trials(profile: PatientProfile) -> MatchResponse:
    conn = get_conn()
    allowed_statuses = (
        ("RECRUITING", "ENROLLING_BY_INVITATION", "ACTIVE_NOT_RECRUITING")
        if profile.include_active_not_recruiting
        else ("RECRUITING", "ENROLLING_BY_INVITATION")
    )
    ph = ",".join("?" for _ in allowed_statuses)
    cancer_q = profile.cancer_type.strip().lower()
    primary_rx = CANCER_PRIMARY_RE.get(cancer_q, re.compile(re.escape(cancer_q), re.I))

    de_sql = "AND has_de_site = 1" if profile.de_only else ""
    rows = conn.execute(
        f"""
        SELECT * FROM trials
        WHERE status IN ({ph})
          {de_sql}
          AND (lower(cancer_categories) LIKE ? OR lower(conditions) LIKE ? OR lower(title) LIKE ?)
        """,
        (*allowed_statuses, f"%{cancer_q}%", f"%{cancer_q}%", f"%{cancer_q}%"),
    ).fetchall()

    # Fetch sites for candidates
    nids = [r["nct_id"] for r in rows]
    site_map: dict[str, list[Any]] = {}
    for i in range(0, len(nids), 500):
        batch = nids[i : i + 500]
        sph = ",".join("?" for _ in batch)
        for sr in conn.execute(
            f"SELECT * FROM trial_sites WHERE nct_id IN ({sph})", batch
        ).fetchall():
            site_map.setdefault(sr["nct_id"], []).append(sr)

    origin = resolve_coords(zip_code=profile.zip_code)
    patient_bms = [b.strip() for b in profile.biomarkers if b.strip()]
    patient_bms_upper = {b.upper() for b in patient_bms}
    stage_token = (profile.stage or "").strip().lower()
    patient_is_early = any(s in stage_token for s in ("stage i", "stage ii", "stage iii", "stage 1", "stage 2", "stage 3")) and "iv" not in stage_token and "metastatic" not in stage_token
    patient_is_metastatic = ("iv" in stage_token) or ("4" in stage_token) or ("metastatic" in stage_token)
    prior_tx_lower = [t.strip().lower() for t in profile.prior_treatments if t.strip()]

    results: list[MatchedTrial] = []
    screened = 0

    for r in rows:
        nid = r["nct_id"]
        title = r["title"] or ""
        conds = json.loads(r["conditions"] or "[]")
        primary_blob = f"{title} {' '.join(conds)}"
        has_de = bool(r["has_de_site"])

        if profile.de_only and not has_de:
            continue
        is_ped = bool(r["is_pediatric"])
        if is_ped and not profile.include_pediatric and (profile.age is None or profile.age >= 21):
            continue

        screened += 1

        # Hard Filter #1: Primary cancer type MUST match title or conditions
        primary_cancer_match = bool(primary_rx.search(primary_blob))
        is_basket = bool(BASKET_TITLE_RE.search(primary_blob)) and not primary_cancer_match
        if not primary_cancer_match and not is_basket:
            continue

        # Nearest active site distance calculation (never point a patient to a terminated/withdrawn/completed site)
        sites = site_map.get(nid, [])
        if profile.de_only:
            sites = [s for s in sites if (s["state"] or "").lower() == "delaware"]
            if not sites:
                continue
        closed_site_statuses = {"TERMINATED", "WITHDRAWN", "COMPLETED", "SUSPENDED", "NO_LONGER_AVAILABLE"}
        open_sites = [s for s in sites if (s["status"] or "").upper() not in closed_site_statuses]
        candidate_sites = open_sites if open_sites else []
        if not candidate_sites and r["status"] in ("RECRUITING", "ENROLLING_BY_INVITATION") and sites:
            # All known sites are individually closed — do not surface as a recruiting match
            continue

        best_tier = 99
        best_dist = None
        nearest_site = None
        for s in (candidate_sites if candidate_sites else sites):
            fac = (s["facility"] or "Clinical Site").strip()
            is_url = fac.lower().startswith(("http://", "https://", "www."))
            if is_url:
                fac = "Multiple / Remote Sites"
            is_generic = is_url or fac.lower() in ("research site", "clinical site", "study site", "multiple / remote sites", "")
            s_status = (s["status"] or "").upper()
            label = f"{fac} — {s['city']}, {s['state']}"
            if s_status and s_status != "RECRUITING":
                label += f" ({s_status.replace('_', ' ').title()})"
            d = None
            if origin and s["lat"] is not None and s["lon"] is not None:
                d = haversine_miles(origin, (s["lat"], s["lon"]))
            if d is not None and d > profile.max_miles:
                continue
            tier = (
                0 if (s_status == "RECRUITING" and not is_generic)
                else 1 if (s_status == "RECRUITING")
                else 2 if not is_generic
                else 3
            )
            if (tier < best_tier) or (
                tier == best_tier and d is not None and (best_dist is None or d < best_dist)
            ) or (nearest_site is None and d is None):
                best_tier = tier
                if d is not None:
                    best_dist = d
                nearest_site = label

        if origin and sites and nearest_site is None:
            # Every open site was outside max_miles
            continue

        # Age / Sex hard disqualifiers
        min_a, max_a = r["min_age_years"], r["max_age_years"]
        if profile.age is not None and (
            (min_a is not None and profile.age < min_a) or (max_a is not None and profile.age > max_a)
        ):
            continue
        trial_sex = (r["sex"] or "ALL").upper()
        if profile.sex and profile.sex != "ALL" and trial_sex not in {"ALL", profile.sex}:
            continue

        score = 0
        score_cap = 99
        hard_mismatch = False
        checks: list[CriterionCheck] = []
        questions: list[str] = []

        # 1. Recruitment status
        if r["status"] == "RECRUITING":
            score += 18
            checks.append(CriterionCheck(criterion="Status", status="pass", detail="Currently recruiting"))
        elif r["status"] == "ENROLLING_BY_INVITATION":
            score += 10
            checks.append(CriterionCheck(criterion="Status", status="review", detail="By invitation — physician referral required"))
            questions.append("Can our team request an invitation/referral to this study?")
        else:
            score += 5
            checks.append(CriterionCheck(criterion="Status", status="warn", detail="Active, not recruiting new patients"))

        # 2. Location / Distance
        if best_dist is not None:
            if best_dist <= 20:
                score += 18
                checks.append(CriterionCheck(criterion="Distance", status="pass", detail=f"~{best_dist:.1f} mi ({nearest_site})"))
            elif best_dist <= 45:
                score += 14
                checks.append(CriterionCheck(criterion="Distance", status="pass", detail=f"~{best_dist:.1f} mi ({nearest_site})"))
            else:
                score += 9
                checks.append(CriterionCheck(criterion="Distance", status="review", detail=f"~{best_dist:.1f} mi — consider travel frequency"))
        elif has_de:
            score += 16
            checks.append(CriterionCheck(criterion="Distance", status="pass", detail=f"Delaware site ({nearest_site})"))
        else:
            score += 8
            checks.append(CriterionCheck(criterion="Distance", status="review", detail=f"Corridor site: {nearest_site or 'See protocol'}"))

        # 3. Primary Cancer Type
        if primary_cancer_match:
            score += 20
            checks.append(CriterionCheck(criterion="Cancer type", status="pass", detail=f"Primary focus includes {profile.cancer_type} ({', '.join(conds[:2])})"))
        else:
            # Basket/pan-tumor trial — cap honestly so it never outranks dedicated trials
            score += 4
            score_cap = min(score_cap, 49)
            hard_mismatch = True
            checks.append(CriterionCheck(criterion="Cancer type", status="warn", detail=f"Multi-tumor basket study ({', '.join(conds[:2])}) — confirm {profile.cancer_type} cohort is open"))

        # 4. Age & Sex (already filtered above)
        score += 10
        checks.append(CriterionCheck(criterion="Age", status="pass", detail=f"Range: {r['min_age_raw'] or 'Any'} – {r['max_age_raw'] or 'Any'}"))
        score += 6
        checks.append(CriterionCheck(criterion="Sex", status="pass", detail=f"Eligibility: {trial_sex}"))

        # 5. Stage / Metastatic / Prior-Treatment (pCR, residual) / Observational HARD GATES
        inc_text = r["inclusion_text"] or ""
        exc_text = r["exclusion_text"] or ""
        summary_text = r["summary"] or ""
        study_type = (r["study_type"] or "").upper()
        elig_text = r["eligibility_raw"] or f"{inc_text}\n\n{exc_text}".strip()
        deep_stage_blob = f"{primary_blob}\n{summary_text[:700]}\n{inc_text[:1200]}"
        prior_req_blob = f"{title}\n{summary_text[:600]}\n{inc_text[:1600]}"
        non_tx_blob = f"{title}\n{summary_text[:450]}"

        title_is_meta = bool(_positive_protocol_match(primary_blob, METASTATIC_TITLE_RE))
        deep_meta_match = _positive_protocol_match(deep_stage_blob, DEEP_METASTATIC_RE)
        title_is_early = bool(EARLY_TITLE_RE.search(primary_blob))
        is_solid_basket = bool(BASKET_TITLE_RE.search(title)) and len(conds) >= 2
        is_observational = (study_type == "OBSERVATIONAL") or bool(NON_TX_STUDY_RE.search(non_tx_blob))

        # 5a. Observational / Biobank / Tissue-collection / Surveillance gate
        if is_observational:
            score_cap = min(score_cap, 48)
            hard_mismatch = True
            checks.append(
                CriterionCheck(
                    criterion="Study type",
                    status="warn",
                    detail="Observational, biobank, imaging, or monitoring study — not a drug treatment trial",
                    evidence=_extract_snippet(non_tx_blob, NON_TX_STUDY_RE),
                )
            )
        elif DCIS_ONLY_RE.search(title) and stage_token and any(s in stage_token for s in ("ii", "iii", "iv", "2", "3", "4")):
            score_cap = min(score_cap, 44)
            hard_mismatch = True
            checks.append(
                CriterionCheck(
                    criterion="Stage",
                    status="warn",
                    detail="Trial focuses on DCIS (Stage 0 non-invasive), not invasive disease",
                    evidence=_extract_snippet(title, DCIS_ONLY_RE),
                )
            )

        # 5b. Stage & Deep Metastatic HARD GATE (checks title, summary, AND inclusion criteria)
        if stage_token:
            stage_label = profile.stage if (profile.stage or "").lower().startswith("stage") else f"Stage {profile.stage}"
            st_num = re.search(r"(iv|iii|ii|i|[1-4])", stage_token)
            stage_pat = re.compile(rf"\bstage\s*{re.escape(st_num.group(1))}\b" if st_num else re.escape(stage_token), re.I)

            if patient_is_early and (title_is_meta or deep_meta_match):
                score_cap = min(score_cap, 40)
                hard_mismatch = True
                ev_text = (
                    _extract_snippet(primary_blob, METASTATIC_TITLE_RE)
                    if title_is_meta
                    else _extract_snippet(deep_stage_blob, DEEP_METASTATIC_RE)
                )
                checks.append(
                    CriterionCheck(
                        criterion="Stage",
                        status="fail",
                        detail=f"Trial targets metastatic, unresectable, or advanced disease — does NOT fit {stage_label}",
                        evidence=ev_text,
                    )
                )
            elif patient_is_early and is_solid_basket:
                score_cap = min(score_cap, 46)
                hard_mismatch = True
                checks.append(
                    CriterionCheck(
                        criterion="Stage",
                        status="warn",
                        detail=f"Advanced solid-tumor basket study — verify whether {stage_label} is eligible",
                    )
                )
            elif patient_is_metastatic and (title_is_early and not title_is_meta and not deep_meta_match):
                score_cap = min(score_cap, 45)
                hard_mismatch = True
                checks.append(
                    CriterionCheck(
                        criterion="Stage",
                        status="warn",
                        detail=f"Trial targets early-stage/localized disease — confirm whether {stage_label} is excluded",
                        evidence=_extract_snippet(primary_blob, EARLY_TITLE_RE),
                    )
                )
            elif stage_pat.search(primary_blob + " " + inc_text):
                score += 10
                checks.append(
                    CriterionCheck(
                        criterion="Stage",
                        status="pass",
                        detail=f"{stage_label} referenced in protocol",
                        evidence=_extract_snippet(inc_text or summary_text, stage_pat),
                    )
                )
            elif patient_is_early and title_is_early:
                score += 8
                checks.append(CriterionCheck(criterion="Stage", status="pass", detail=f"Early-stage/curative protocol — verify {stage_label} specifically"))
            elif patient_is_metastatic and (title_is_meta or deep_meta_match):
                score += 9
                checks.append(CriterionCheck(criterion="Stage", status="pass", detail="Protocol explicitly targets metastatic/advanced disease"))
            else:
                score += 3
                checks.append(CriterionCheck(criterion="Stage", status="review", detail=f"Verify whether {stage_label} meets protocol criteria"))

        # 5c. Prior-treatment / pCR / Residual-disease / Post-neoadjuvant HARD GATE
        if not prior_tx_lower:
            prior_req_hit = _positive_protocol_match(prior_req_blob, PRIOR_TX_REQUIRED_RE)
            if prior_req_hit:
                score_cap = min(score_cap, 44)
                hard_mismatch = True
                checks.append(
                    CriterionCheck(
                        criterion="Prior therapy",
                        status="fail",
                        detail="Requires prior treatment, surgery, pCR, or residual disease after neoadjuvant therapy",
                        evidence=_extract_snippet(prior_req_blob, PRIOR_TX_REQUIRED_RE),
                    )
                )

        # 6. Biomarker Alignment & HARD CONFLICT GUARD (checked on title + conditions + summary opening + inclusion!)
        positive_bio_blob = f"{primary_blob} {inc_text[:2500]}"
        conflict_bio_blob = f"{primary_blob} {summary_text[:400]}"
        detected_title_bms = [k for k, rx in BM_MATCH_RE.items() if rx.search(primary_blob)]

        if patient_bms:
            matched_bms = [
                bm for bm in patient_bms
                if (BM_MATCH_RE.get(bm) and BM_MATCH_RE[bm].search(positive_bio_blob))
                or re.search(re.escape(bm.replace("+", "")), positive_bio_blob, re.I)
            ]
            # Explicit mutually exclusive breast receptor conflicts in title/conditions/summary opening
            tnbc_conflict = (
                "TNBC" in patient_bms_upper
                and bool(ER_HER2_POS_RE.search(conflict_bio_blob))
                and not bool(TNBC_TITLE_RE.search(primary_blob))
            )
            non_tnbc_conflict = (
                ("HER2+" in patient_bms_upper or "HR+/ER+" in patient_bms_upper)
                and "TNBC" not in patient_bms_upper
                and bool(TNBC_TITLE_RE.search(primary_blob))
                and not bool(ER_HER2_POS_RE.search(primary_blob))
            )
            if tnbc_conflict:
                score_cap = min(score_cap, 38)
                hard_mismatch = True
                checks.append(
                    CriterionCheck(
                        criterion="Biomarkers",
                        status="fail",
                        detail="Receptor conflict: trial targets ER+/HR+/HER2+ disease, not TNBC",
                        evidence=_extract_snippet(primary_blob, ER_HER2_POS_RE),
                    )
                )
            elif non_tnbc_conflict:
                score_cap = min(score_cap, 38)
                hard_mismatch = True
                checks.append(
                    CriterionCheck(
                        criterion="Biomarkers",
                        status="fail",
                        detail="Receptor conflict: trial targets triple-negative (TNBC) disease, not ER+/HR+/HER2+",
                        evidence=_extract_snippet(primary_blob, TNBC_TITLE_RE),
                    )
                )
            elif matched_bms:
                # Extra credit when biomarker is in the trial's primary title/conditions
                in_title = any(
                    (BM_MATCH_RE.get(bm) and BM_MATCH_RE[bm].search(primary_blob))
                    for bm in matched_bms
                )
                score += 18 if in_title else 12
                ev_pat = BM_MATCH_RE.get(matched_bms[0]) or re.compile(re.escape(matched_bms[0]), re.I)
                checks.append(
                    CriterionCheck(
                        criterion="Biomarkers",
                        status="pass",
                        detail=f"Matches {', '.join(matched_bms)}",
                        evidence=_extract_snippet(inc_text or primary_blob, ev_pat),
                    )
                )
            else:
                # Requested biomarker did NOT match — cap honestly below 50!
                score_cap = min(score_cap, 48)
                hard_mismatch = True
                other_txt = f" (trial mentions {', '.join(detected_title_bms[:3])})" if detected_title_bms else ""
                checks.append(
                    CriterionCheck(
                        criterion="Biomarkers",
                        status="warn",
                        detail=f"No confirmed match for {', '.join(patient_bms)}{other_txt}",
                    )
                )
                questions.append(f"Does this study accept {', '.join(patient_bms)} tumors?")
        else:
            score += 8
            if detected_title_bms:
                checks.append(CriterionCheck(criterion="Biomarkers", status="review", detail=f"Mentions {', '.join(detected_title_bms[:3])} — verify molecular testing"))
                questions.append(f"Have I had biomarker testing for {', '.join(detected_title_bms[:3])}?")
            else:
                checks.append(CriterionCheck(criterion="Biomarkers", status="pass", detail="No biomarker restriction specified"))

        # 7. ECOG & Prior therapy check (handles "0-2", "0, 1, or 2", "<= 2", "0 or 1")
        if profile.ecog is not None:
            ecog_m = re.search(r"ecog[^.\n]{0,55}?(?:<=|≤|of|score|status)?\s*([0-4](?:\s*(?:,|or|[-–]|to)\s*[0-4])*)", inc_text, re.I)
            if ecog_m:
                ecog_nums = [int(d) for d in re.findall(r"[0-4]", ecog_m.group(1))]
                max_ecog = max(ecog_nums) if ecog_nums else None
                if max_ecog is not None and profile.ecog <= max_ecog:
                    score += 4
                    checks.append(CriterionCheck(criterion="ECOG", status="pass", detail=f"ECOG {profile.ecog} fits threshold (<= {max_ecog})", evidence=ecog_m.group(0)[:100]))
                elif max_ecog is not None:
                    score_cap = min(score_cap, 48)
                    hard_mismatch = True
                    checks.append(CriterionCheck(criterion="ECOG", status="warn", detail=f"ECOG {profile.ecog} may exceed limit (<= {max_ecog})", evidence=ecog_m.group(0)[:100]))

        if prior_tx_lower and exc_text:
            for tx in prior_tx_lower:
                if f"prior {tx}" in exc_text.lower():
                    score_cap = min(score_cap, 52)
                    checks.append(
                        CriterionCheck(
                            criterion="Prior therapy",
                            status="warn",
                            detail=f"Exclusions mention prior '{tx}' — review with oncologist",
                            evidence=_extract_snippet(exc_text, re.compile(re.escape(tx), re.I)),
                        )
                    )
                    questions.append(f"Does my prior {tx} treatment exclude me from {nid}?")
                    break

        for _, rx, q_text in EXCLUSION_FLAGS:
            if rx.search(exc_text) and len(questions) < 3:
                questions.append(q_text)
                break
        if not questions:
            questions.append(f"Is {nid} currently accepting new patients at the nearest site?")

        # Hide outright receptor-conflict fails unless nothing else exists; cap any hard mismatch < 50
        final_score = max(15, min(score_cap, score))
        fit = (
            "strong_match" if (final_score >= 76 and not hard_mismatch)
            else ("possible_match" if (final_score >= 55 and not hard_mismatch) else "needs_review")
        )

        # Clean displayed categories using primary cancer check (avoids 'all' -> Leukemia bug)
        clean_cats = [k.title() for k, rx in CANCER_PRIMARY_RE.items() if rx.search(primary_blob)]
        clean_bms = [k for k, rx in BM_MATCH_RE.items() if rx.search(positive_bio_blob)]

        card = TrialSummaryCard(
            nct_id=nid,
            title=title,
            status=r["status"],
            phase=r["phase_display"] or "N/A",
            cancer_categories=clean_cats or json.loads(r["cancer_categories"] or "[]"),
            biomarkers=clean_bms,
            has_de_site=has_de,
            de_counties=json.loads(r["de_counties"] or "[]"),
            states=json.loads(r["states"] or "[]"),
            nearest_site=nearest_site,
            distance_miles=round(best_dist, 1) if best_dist is not None else None,
            sponsor=r["sponsor"] or "",
            enrollment=r["enrollment"] or 0,
            last_updated=r["last_updated"] or "",
            is_pediatric=is_ped,
            score=final_score / 100.0,
            url=f"https://clinicaltrials.gov/study/{nid}",
        )
        results.append(
            MatchedTrial(
                trial=card,
                match_score=final_score,
                overall_fit=fit,
                checks=checks,
                questions_for_doctor=questions[:3],
            )
        )

    # Sort: strong_match -> possible_match -> needs_review, then score, DE site, distance
    tier_order = {"strong_match": 0, "possible_match": 1, "needs_review": 2}
    results.sort(
        key=lambda m: (
            tier_order[m.overall_fit],
            -m.match_score,
            -(1 if m.trial.has_de_site else 0),
            m.trial.distance_miles if m.trial.distance_miles is not None else 999,
        )
    )

    # Live batch verification on top candidates BEFORE final ranking (privacy-safe: only NCT IDs + cancer/biomarker/state)
    from app.services.db import get_freshness_info
    from app.services.live_ctgov import (
        CLOSED_STATUSES,
        apply_live_overlay_to_card,
        fetch_live_batch,
        format_live_note,
        live_record_to_card,
        search_live_missing_recruiting,
    )

    fresh = get_freshness_info()
    snapshot_date = fresh["newest_trial_update"]
    check_pool = results[: max(profile.limit * 2, 40)]
    live_res = fetch_live_batch([m.trial.nct_id for m in check_pool])
    checked_live = bool(live_res["ok"])
    checked_live_at = live_res["checked_live_at"] if checked_live else None
    live_records = live_res["records"]
    dropped_closed = 0

    if checked_live:
        verified_results: list[MatchedTrial] = []
        for m in results:
            rec = live_records.get(m.trial.nct_id)
            if rec:
                updated_dict = apply_live_overlay_to_card(
                    m.trial.model_dump(), rec, zip_code=profile.zip_code, de_only=profile.de_only
                )
                live_st = (updated_dict.get("status") or "").upper()
                if not profile.include_active_not_recruiting and live_st in CLOSED_STATUSES:
                    dropped_closed += 1
                    continue
                if profile.de_only and not updated_dict.get("has_de_site"):
                    dropped_closed += 1
                    continue
                if profile.de_only and not updated_dict.get("nearest_site"):
                    dropped_closed += 1
                    continue
                m = m.model_copy(update={"trial": TrialSummaryCard(**updated_dict)})
            verified_results.append(m)
        results = verified_results

        # Privacy-safe live search for newly posted recruiting DE trials missing from DB
        existing_ncts = {m.trial.nct_id for m in results} | set(nids)
        disc = search_live_missing_recruiting(
            cancer_types=[profile.cancer_type],
            biomarkers=profile.biomarkers,
            state="Delaware",
            exclude_ids=existing_ncts,
            limit=3,
        )
        if disc["ok"] and disc["items"]:
            for rec in disc["items"]:
                card_d = live_record_to_card(rec, zip_code=profile.zip_code, score=0.60, de_only=profile.de_only)
                if profile.de_only and not card_d.get("nearest_site"):
                    continue
                results.append(
                    MatchedTrial(
                        trial=TrialSummaryCard(**card_d),
                        match_score=60,
                        overall_fit="possible_match",
                        checks=[
                            CriterionCheck(criterion="Status", status="pass", detail=f"Newly posted live ({rec['overall_status']})"),
                            CriterionCheck(criterion="Protocol review", status="review", detail="Fetched live from ClinicalTrials.gov — review full eligibility on the official record"),
                        ],
                        questions_for_doctor=[f"Does this newly updated study ({rec['nct_id']}) fit my diagnosis and prior treatments?"],
                    )
                )

    results.sort(
        key=lambda m: (
            tier_order[m.overall_fit],
            -m.match_score,
            -(1 if m.trial.has_de_site else 0),
            m.trial.distance_miles if m.trial.distance_miles is not None else 999,
        )
    )

    actionable = [m for m in results if m.overall_fit != "needs_review"]
    review_only = [m for m in results if m.overall_fit == "needs_review"]
    displayed = results if profile.include_needs_review else actionable
    live_status_note = format_live_note(checked_live, checked_live_at, snapshot_date)

    return MatchResponse(
        profile_summary=profile.model_dump(),
        total_candidates_screened=screened,
        hidden_review_count=0 if profile.include_needs_review else len(review_only),
        dropped_closed_count=dropped_closed,
        checked_live=checked_live,
        checked_live_at=checked_live_at,
        live_status_note=live_status_note,
        snapshot_date=snapshot_date,
        matches=displayed[: profile.limit],
        disclaimer=(
            "Pre-screening checks protocol titles, metadata, and inclusion/exclusion text — it is NOT a clinical "
            "eligibility decision. Confirm every criterion with your oncology team or study coordinator."
        ),
    )
