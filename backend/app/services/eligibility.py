"""
Deterministic + Protocol-Cited Eligibility Pre-Screener for TrialScope Delaware v2.

Screens recruiting/active oncology trials against a structured patient profile across
7 explicit criteria and quotes real inclusion/exclusion snippets for oncology review.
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

# Common clinical exclusion phrases to surface as transparent review warnings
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

    rows = conn.execute(
        f"""
        SELECT * FROM trials
        WHERE status IN ({ph})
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
    patient_bms = {b.strip().upper() for b in profile.biomarkers if b.strip()}
    stage_token = (profile.stage or "").strip().lower()
    prior_tx_lower = [t.strip().lower() for t in profile.prior_treatments if t.strip()]

    results: list[MatchedTrial] = []
    screened = 0

    for r in rows:
        screened += 1
        nid = r["nct_id"]
        has_de = bool(r["has_de_site"])
        if profile.de_only and not has_de:
            continue
        is_ped = bool(r["is_pediatric"])
        if is_ped and not profile.include_pediatric and (profile.age is None or profile.age >= 21):
            continue

        # Nearest site distance calculation
        sites = site_map.get(nid, [])
        best_dist = None
        nearest_site = None
        for s in sites:
            label = f"{s['facility'] or 'Clinical Site'} — {s['city']}, {s['state']}"
            if origin and s["lat"] is not None and s["lon"] is not None:
                d = haversine_miles(origin, (s["lat"], s["lon"]))
                if best_dist is None or d < best_dist:
                    best_dist = d
                    nearest_site = label
            elif nearest_site is None:
                nearest_site = label

        if best_dist is not None and best_dist > profile.max_miles:
            continue

        score = 0
        checks: list[CriterionCheck] = []
        questions: list[str] = []

        # 1. Recruitment status
        if r["status"] == "RECRUITING":
            score += 20
            checks.append(CriterionCheck(criterion="Status", status="pass", detail="Currently recruiting new participants"))
        elif r["status"] == "ENROLLING_BY_INVITATION":
            score += 12
            checks.append(CriterionCheck(criterion="Status", status="review", detail="Enrolling by invitation only — physician referral required"))
            questions.append("Can our team request an invitation/referral to this study?")
        else:
            score += 6
            checks.append(CriterionCheck(criterion="Status", status="warn", detail="Active, not currently recruiting new patients"))

        # 2. Location / Distance
        if best_dist is not None:
            if best_dist <= 20:
                score += 20
                checks.append(CriterionCheck(criterion="Distance", status="pass", detail=f"Site is ~{best_dist:.1f} miles away ({nearest_site})"))
            elif best_dist <= 45:
                score += 15
                checks.append(CriterionCheck(criterion="Distance", status="pass", detail=f"Site is ~{best_dist:.1f} miles away ({nearest_site})"))
            else:
                score += 9
                checks.append(CriterionCheck(criterion="Distance", status="review", detail=f"Site is ~{best_dist:.1f} miles away — consider travel frequency"))
        elif has_de:
            score += 18
            checks.append(CriterionCheck(criterion="Distance", status="pass", detail=f"Delaware site available ({nearest_site})"))
        else:
            score += 8
            checks.append(CriterionCheck(criterion="Distance", status="review", detail=f"Corridor site: {nearest_site or 'See protocol'}"))

        # 3. Cancer type match
        cats = json.loads(r["cancer_categories"] or "[]")
        conds = json.loads(r["conditions"] or "[]")
        if any(cancer_q in c.lower() for c in cats):
            score += 18
            checks.append(CriterionCheck(criterion="Cancer Type", status="pass", detail=f"Matches {profile.cancer_type} ({', '.join(conds[:2])})"))
        else:
            score += 10
            checks.append(CriterionCheck(criterion="Cancer Type", status="review", detail=f"Lists conditions: {', '.join(conds[:3])}"))

        # 4. Age check
        min_a, max_a = r["min_age_years"], r["max_age_years"]
        if profile.age is not None:
            if (min_a is not None and profile.age < min_a) or (max_a is not None and profile.age > max_a):
                checks.append(
                    CriterionCheck(
                        criterion="Age",
                        status="fail",
                        detail=f"Patient age {profile.age} is outside protocol range ({r['min_age_raw'] or 'Any'} – {r['max_age_raw'] or 'Any'})",
                    )
                )
                score -= 30
            else:
                score += 12
                checks.append(
                    CriterionCheck(
                        criterion="Age",
                        status="pass",
                        detail=f"Age {profile.age} fits protocol range ({r['min_age_raw'] or 'Any'} – {r['max_age_raw'] or 'Any'})",
                    )
                )
        else:
            score += 6
            checks.append(CriterionCheck(criterion="Age", status="review", detail=f"Protocol range: {r['min_age_raw'] or 'Any'} – {r['max_age_raw'] or 'Any'}"))

        # 5. Sex check
        trial_sex = (r["sex"] or "ALL").upper()
        if profile.sex and profile.sex != "ALL" and trial_sex not in {"ALL", profile.sex}:
            checks.append(CriterionCheck(criterion="Sex", status="fail", detail=f"Protocol restricts enrollment to {trial_sex}"))
            score -= 35
        else:
            score += 8
            checks.append(CriterionCheck(criterion="Sex", status="pass", detail=f"Protocol sex eligibility: {trial_sex}"))

        # 6. Biomarker alignment
        trial_bms = json.loads(r["biomarkers"] or "[]")
        trial_bms_upper = {b.upper() for b in trial_bms}
        if patient_bms:
            overlap = sorted(
                b for b in profile.biomarkers
                if any(b.upper() in tb or tb in b.upper() for tb in trial_bms_upper)
            )
            if overlap:
                score += 16
                ev = _extract_snippet(r["inclusion_text"] or r["summary"], re.compile("|".join(re.escape(o.replace("+", "")) for o in overlap), re.I))
                checks.append(CriterionCheck(criterion="Biomarkers", status="pass", detail=f"Matches selected biomarker(s): {', '.join(overlap)}", evidence=ev))
            elif trial_bms:
                score += 4
                checks.append(CriterionCheck(criterion="Biomarkers", status="review", detail=f"Trial mentions {', '.join(trial_bms[:4])} — verify molecular testing"))
                questions.append(f"Does my tumor testing match the biomarkers required ({', '.join(trial_bms[:3])})?")
            else:
                score += 8
                checks.append(CriterionCheck(criterion="Biomarkers", status="review", detail="No specific biomarker restriction detected in summary"))
        else:
            score += 8
            if trial_bms:
                checks.append(CriterionCheck(criterion="Biomarkers", status="review", detail=f"Biomarker-related trial ({', '.join(trial_bms[:4])})"))
                questions.append(f"Have I had biomarker testing for {', '.join(trial_bms[:3])}?")
            else:
                checks.append(CriterionCheck(criterion="Biomarkers", status="pass", detail="Open / non-biomarker-restricted screening"))

        # 7. Stage, ECOG & Exclusion Keyword Review
        inc_text = r["inclusion_text"] or ""
        exc_text = r["exclusion_text"] or ""
        elig_text = r["eligibility_raw"] or f"{inc_text}\n\n{exc_text}".strip()
        if stage_token:
            stage_label = profile.stage if (profile.stage or "").lower().startswith("stage") else f"Stage {profile.stage}"
            st_num = re.search(r"(iv|iii|ii|i|[1-4])", stage_token)
            stage_pat = re.compile(rf"\bstage\s*{re.escape(st_num.group(1))}\b" if st_num else re.escape(stage_token), re.I)
            if stage_pat.search(elig_text + " " + (r["title"] or "")):
                score += 6
                checks.append(
                    CriterionCheck(
                        criterion="Stage",
                        status="pass",
                        detail=f"{stage_label} referenced in protocol",
                        evidence=_extract_snippet(inc_text or r["summary"] or "", stage_pat),
                    )
                )
            elif "metastatic" in stage_token and "metastatic" in (elig_text + " " + (r["title"] or "")).lower():
                score += 5
                checks.append(CriterionCheck(criterion="Stage", status="pass", detail="Protocol explicitly includes metastatic disease"))
            else:
                checks.append(CriterionCheck(criterion="Stage", status="review", detail=f"Verify whether {stage_label} meets protocol criteria"))

        if profile.ecog is not None:
            ecog_m = re.search(r"ecog[^.\n]{0,40}?([0-4])\s*(?:or\s*less|[-–to]+\s*([0-4]))?", inc_text, re.I)
            if ecog_m:
                max_ecog = int(ecog_m.group(2) or ecog_m.group(1))
                if profile.ecog <= max_ecog:
                    score += 4
                    checks.append(CriterionCheck(criterion="ECOG Status", status="pass", detail=f"ECOG {profile.ecog} within protocol threshold (<= {max_ecog})", evidence=ecog_m.group(0)[:100]))
                else:
                    score -= 10
                    checks.append(CriterionCheck(criterion="ECOG Status", status="warn", detail=f"ECOG {profile.ecog} may exceed protocol threshold (<= {max_ecog})", evidence=ecog_m.group(0)[:100]))

        # Flag prior treatment mentions & safety exclusions
        if prior_tx_lower and exc_text:
            for tx in prior_tx_lower:
                if f"prior {tx}" in exc_text.lower():
                    checks.append(
                        CriterionCheck(
                            criterion="Prior Therapy",
                            status="warn",
                            detail=f"Exclusion criteria mention prior '{tx}' — confirm eligibility carefully",
                            evidence=_extract_snippet(exc_text, re.compile(re.escape(tx), re.I)),
                        )
                    )
                    score -= 6
                    questions.append(f"Does my prior {tx} treatment exclude me from {nid}?")
                    break

        for label, rx, q_text in EXCLUSION_FLAGS:
            if rx.search(exc_text) and len(questions) < 4:
                questions.append(q_text)
                break

        if not questions:
            questions.append(f"Could you check whether {nid} is actively enrolling at the nearest site?")

        # Exclude definite age/sex mismatches unless user asks broadly
        if any(c.status == "fail" for c in checks):
            continue

        clamped = max(10, min(99, score))
        fit = "strong_match" if clamped >= 76 else ("possible_match" if clamped >= 56 else "needs_review")

        card = TrialSummaryCard(
            nct_id=nid,
            title=r["title"],
            status=r["status"],
            phase=r["phase_display"] or "N/A",
            cancer_categories=cats,
            biomarkers=trial_bms,
            has_de_site=has_de,
            de_counties=json.loads(r["de_counties"] or "[]"),
            states=json.loads(r["states"] or "[]"),
            nearest_site=nearest_site,
            distance_miles=round(best_dist, 1) if best_dist is not None else None,
            sponsor=r["sponsor"] or "",
            enrollment=r["enrollment"] or 0,
            last_updated=r["last_updated"] or "",
            is_pediatric=is_ped,
            score=clamped / 100.0,
            url=f"https://clinicaltrials.gov/study/{nid}",
        )
        results.append(
            MatchedTrial(
                trial=card,
                match_score=clamped,
                overall_fit=fit,
                checks=checks,
                questions_for_doctor=questions[:4],
            )
        )

    results.sort(key=lambda m: (-m.match_score, -(1 if m.trial.has_de_site else 0), m.trial.distance_miles or 999))

    return MatchResponse(
        profile_summary=profile.model_dump(),
        total_candidates_screened=screened,
        matches=results[: profile.limit],
        disclaimer=(
            "This pre-screening tool checks protocol metadata and keyword criteria only — it is NOT a clinical "
            "eligibility determination. Bring these NCT IDs and questions to your oncologist or trial coordinator."
        ),
    )
