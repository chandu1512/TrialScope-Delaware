#!/usr/bin/env python3
"""Evaluate the TrialScope eligibility matcher against the 50 synthetic profiles.

Draft evaluation only — DO NOT publish these numbers until every profile in
matcher_eval_profiles.json has been reviewed by a human. DO NOT tune on this set.

Reports precision, recall, and false eligible matches separately, and lists
every failure for human review.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Default to offline snapshot evaluation for reproducibility unless explicitly overridden
os.environ.setdefault("DISABLE_LIVE_CTGOV", "1")

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.models.schemas import PatientProfile  # noqa: E402
from app.services.eligibility import match_patient_to_trials  # noqa: E402

PROFILES_PATH = REPO_ROOT / "backend" / "evals" / "matcher_eval_profiles.json"
OUT_PATH = REPO_ROOT / "backend" / "evals" / "matcher_eval_results.json"


def run_evaluation() -> dict[str, Any]:
    data = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
    profiles = data["profiles"]

    tp = 0  # expected eligible AND predicted eligible (strong_match / possible_match)
    fp = 0  # expected ineligible AND predicted eligible (false eligible match!)
    fn = 0  # expected eligible AND NOT predicted eligible (missed or demoted to needs_review)
    tn = 0  # expected ineligible AND NOT predicted eligible

    false_eligible_matches: list[dict[str, Any]] = []
    missed_eligible_matches: list[dict[str, Any]] = []
    per_profile: list[dict[str, Any]] = []

    for entry in profiles:
        pid = entry["profile_id"]
        p_dict = dict(entry["patient"])
        # Ask for enough matches including needs_review so we can see exact scores
        p_dict["limit"] = 50
        p_dict["include_needs_review"] = True
        p_dict["max_miles"] = max(float(p_dict.get("max_miles", 60)), 150.0)
        profile = PatientProfile(**p_dict)
        result = match_patient_to_trials(profile)

        pred_map = {m.trial.nct_id: m for m in result.matches}
        p_tp = p_fp = p_fn = p_tn = 0

        for exp in entry["expected_trials"]:
            nid = exp["nct_id"]
            label = exp["expected_label"]
            matched = pred_map.get(nid)
            pred_fit = matched.overall_fit if matched else "not_returned"
            pred_score = matched.match_score if matched else None
            predicted_eligible = pred_fit in ("strong_match", "possible_match")

            if label == "eligible":
                if predicted_eligible:
                    tp += 1
                    p_tp += 1
                else:
                    fn += 1
                    p_fn += 1
                    missed_eligible_matches.append({
                        "profile_id": pid,
                        "profile_label": entry["label"],
                        "nct_id": nid,
                        "trial_title": exp["title"],
                        "predicted_fit": pred_fit,
                        "predicted_score": pred_score,
                        "expected_reason": exp["reason"],
                        "protocol_quote": exp["protocol_quote"],
                        "review_status": "needs human review",
                    })
            elif label == "ineligible":
                if predicted_eligible:
                    fp += 1
                    p_fp += 1
                    false_eligible_matches.append({
                        "profile_id": pid,
                        "profile_label": entry["label"],
                        "nct_id": nid,
                        "trial_title": exp["title"],
                        "predicted_fit": pred_fit,
                        "predicted_score": pred_score,
                        "expected_reason": exp["reason"],
                        "protocol_quote": exp["protocol_quote"],
                        "review_status": "needs human review",
                    })
                else:
                    tn += 1
                    p_tn += 1

        per_profile.append({
            "profile_id": pid,
            "label": entry["label"],
            "cancer_type": p_dict["cancer_type"],
            "tp": p_tp,
            "fp": p_fp,
            "fn": p_fn,
            "tn": p_tn,
            "review_status": "needs human review",
        })

    precision = round(tp / (tp + fp), 4) if (tp + fp) else 0.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) else 0.0

    report = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "status": "draft_needs_human_review",
        "published": False,
        "note": "Draft evaluation on synthetic profiles marked 'needs human review'. Do NOT publish any accuracy number on the website or README until a human reviews the labels.",
        "profile_count": len(profiles),
        "counts": {
            "true_positives": tp,
            "false_eligible_matches": fp,
            "missed_eligible_matches": fn,
            "true_negatives": tn,
            "total_labeled_pairs": tp + fp + fn + tn,
        },
        "metrics": {
            "precision": precision,
            "recall": recall,
            "false_eligible_count": fp,
        },
        "false_eligible_matches": false_eligible_matches,
        "missed_eligible_matches": missed_eligible_matches,
        "per_profile": per_profile,
    }
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    report = run_evaluation()
    m = report["metrics"]
    c = report["counts"]
    print("=" * 68)
    print("MATCHER EVAL (DRAFT — NEEDS HUMAN REVIEW — DO NOT PUBLISH)")
    print("=" * 68)
    print(f"Profiles: {report['profile_count']} | Labeled pairs: {c['total_labeled_pairs']}")
    print(f"TP={c['true_positives']}  FP(false eligible)={c['false_eligible_matches']}  FN(missed)={c['missed_eligible_matches']}  TN={c['true_negatives']}")
    print(f"Precision:              {m['precision']*100:.1f}%")
    print(f"Recall:                 {m['recall']*100:.1f}%")
    print(f"False eligible matches: {m['false_eligible_count']}")
    print("-" * 68)
    if report["false_eligible_matches"]:
        print(f"FALSE ELIGIBLE MATCHES ({len(report['false_eligible_matches'])}):")
        for f in report["false_eligible_matches"]:
            print(f"  [{f['profile_id']}] {f['nct_id']} -> {f['predicted_fit']} ({f['predicted_score']}) | {f['expected_reason']}")
    if report["missed_eligible_matches"]:
        print(f"\nMISSED ELIGIBLE MATCHES ({len(report['missed_eligible_matches'])}):")
        for f in report["missed_eligible_matches"]:
            print(f"  [{f['profile_id']}] {f['nct_id']} -> {f['predicted_fit']} ({f['predicted_score']}) | {f['profile_label']}")
    print(f"\nSaved -> {OUT_PATH}")


if __name__ == "__main__":
    main()
