"""Integration and unit tests for TrialScope Delaware v2 API."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app
from app.utils.geo import classify_de_county, haversine_miles, resolve_coords

client = TestClient(app)


def test_geo_utilities():
    assert classify_de_county("Newark", "19713") == "New Castle"
    assert classify_de_county("Dover", "19901") == "Kent"
    assert classify_de_county("Lewes", "19958") == "Sussex"
    c1 = resolve_coords(zip_code="19713")
    c2 = resolve_coords(city="Philadelphia", state="PA")
    assert c1 and c2
    dist = haversine_miles(c1, c2)
    assert 20 < dist < 50


def test_health_and_stats():
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["trials"] >= 10000
    assert data["de_trials"] >= 1000

    s = client.get("/api/stats")
    assert s.status_code == 200
    sd = s.json()
    assert sd["totals"]["pubmed_articles"] > 900
    assert sd["totals"]["fda_drugs"] >= 15
    assert sd["totals"]["epi_records"] >= 200


def test_ask_and_legacy_endpoint():
    r = client.post("/api/ask", json={"question": "breast cancer trials in Newark Delaware"})
    assert r.status_code == 200
    data = r.json()
    assert len(data["answer"]) > 50
    assert len(data["sources"]) > 0
    assert data["grounding"]["citation_precision"] == 1.0
    assert len(data["trial_cards"]) > 0

    legacy = client.post("/ask", json={"question": "side effects of pembrolizumab"})
    assert legacy.status_code == 200
    assert any(s["type"] == "fda" for s in legacy.json()["sources"])


def test_ask_stream_sse():
    r = client.post("/api/ask/stream", json={"question": "lung cancer trials in Delaware"})
    assert r.status_code == 200
    body = r.text
    assert "event: meta" in body
    assert "event: token" in body
    assert "event: done" in body


def test_trials_filter_and_detail():
    r = client.get("/api/trials?de_only=true&status=RECRUITING&limit=10")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] > 100
    assert len(data["items"]) == 10
    nct = data["items"][0]["nct_id"]
    d = client.get(f"/api/trials/{nct}?zip_code=19713")
    assert d.status_code == 200
    assert d.json()["nct_id"] == nct
    assert len(d.json()["sites"]) > 0


def test_eligibility_matcher():
    payload = {
        "cancer_type": "Breast",
        "stage": "Stage II",
        "biomarkers": ["TNBC"],
        "age": 52,
        "sex": "FEMALE",
        "ecog": 1,
        "zip_code": "19713",
        "max_miles": 75,
        "limit": 10,
    }
    r = client.post("/api/match", json=payload)
    assert r.status_code == 200
    data = r.json()
    assert data["total_candidates_screened"] > 0
    assert len(data["matches"]) > 0
    first = data["matches"][0]
    assert 0 <= first["match_score"] <= 100
    assert len(first["checks"]) >= 4


def test_drugs_and_epidemiology():
    r = client.get("/api/drugs")
    assert r.status_code == 200
    assert len(r.json()["items"]) >= 15

    d = client.get("/api/drugs/pembrolizumab")
    assert d.status_code == 200
    assert d.json()["faers_total_reports"] > 50000

    e = client.get("/api/epidemiology")
    assert e.status_code == 200
    counties = {c["name"] for c in e.json()["counties"]}
    assert counties == {"New Castle", "Kent", "Sussex"}


def test_eligibility_hard_guards_tnbc_stage_ii():
    """Stage II TNBC hides needs_review tail by default, caps forbidden trials <50, and fixes DE-only count & sites."""
    base = {
        "cancer_type": "Breast",
        "stage": "Stage II",
        "biomarkers": ["TNBC"],
        "age": 54,
        "sex": "FEMALE",
        "ecog": 1,
        "zip_code": "19713",
        "max_miles": 60,
        "limit": 50,
    }
    # Default: only strong/possible matches returned, weak review tail hidden
    r_def = client.post("/api/match", json=base)
    assert r_def.status_code == 200
    d_def = r_def.json()
    assert d_def["hidden_review_count"] > 0
    assert all(m["overall_fit"] != "needs_review" for m in d_def["matches"])
    assert d_def["matches"][0]["trial"]["nct_id"] == "NCT05929768"
    assert d_def["matches"][0]["overall_fit"] == "strong_match"
    assert "Leukemia" not in d_def["matches"][0]["trial"]["cancer_categories"]

    # With include_needs_review=True: verify every forbidden trial stays < 50
    r = client.post("/api/match", json={**base, "include_needs_review": True})
    assert r.status_code == 200
    forbidden_high = {
        "NCT04468061", "NCT06876714", "NCT05879926", "NCT05720117",  # metastatic / HER2+ / ER+ / solid basket
        "NCT05812807", "NCT05633654", "NCT06393374", "NCT04434040",  # pCR / residual disease after chemo
        "NCT06841354", "NCT03971409", "NCT04314401",                 # metastatic / biobank
    }
    for m in r.json()["matches"]:
        nid = m["trial"]["nct_id"]
        if nid in forbidden_high:
            assert m["match_score"] < 50, f"{nid} should be capped <50, got {m['match_score']}"
            assert m["overall_fit"] == "needs_review"

    # Delaware-only: smaller screened count AND every nearest_site is in Delaware (never Paoli, PA)
    r_de = client.post("/api/match", json={**base, "de_only": True, "include_needs_review": True})
    assert r_de.status_code == 200
    d_de = r_de.json()
    assert d_de["total_candidates_screened"] < d_def["total_candidates_screened"]
    for m in d_de["matches"]:
        ns = m["trial"]["nearest_site"] or ""
        assert "Delaware" in ns, f"DE-only card showed non-DE site: {ns}"


def test_voice_lung_query_and_followup_carryover():
    """Turn 1 conversational lung query and Turn 2 follow-up stay locked on lung trials and sync cards/citations."""
    t1 = client.post(
        "/api/ask",
        json={
            "question": (
                "Hey hi I just want to know I have a lung cancer and it's in the second stage "
                "and I don't have any money with me so I just want some clinical trials"
            )
        },
    )
    assert t1.status_code == 200
    d1 = t1.json()
    assert d1["grounding"]["citation_precision"] == 1.0
    assert len(d1["trial_cards"]) > 0
    # Verify single source of truth: trial cards match verified NCT citations
    card_ids_1 = [c["nct_id"] for c in d1["trial_cards"]]
    cited_ncts_1 = [s["id"] for s in d1["sources"] if s["type"] == "trial"]
    assert card_ids_1 == cited_ncts_1
    # Top trials should be lung cancer related
    assert any("lung" in c["title"].lower() or "nsclc" in c["title"].lower() for c in d1["trial_cards"][:2])

    # Turn 2 voice follow-up referencing prior results without repeating "lung cancer"
    t2 = client.post(
        "/api/ask",
        json={
            "question": "I just want the location and the treatment they are doing and how many trials I have",
            "history": [
                {"role": "user", "content": "I have lung cancer stage two and want clinical trials"},
                {"role": "assistant", "content": d1["answer"]},
            ],
        },
    )
    assert t2.status_code == 200
    d2 = t2.json()
    assert d2["grounding"]["citation_precision"] == 1.0
    assert d2["query_expanded"] and "Follow-up on" in d2["query_expanded"]
    card_ids_2 = [c["nct_id"] for c in d2["trial_cards"]]
    assert set(card_ids_2).issubset(set(card_ids_1))


def test_cost_hallucination_guardrail():
    from app.services.rag import _sanitize_cost_claims

    fake = "[NCT06623422] — Pembrolizumab in NSCLC. Treatment and study visits are provided at no charge to participants."
    ctx = "Phase 3 study of pembrolizumab. Primary endpoint: disease-free survival."
    cleaned, flagged = _sanitize_cost_claims(fake, ctx)
    assert flagged is True
    assert "at no charge" not in cleaned.lower()
    assert "Cost note:" in cleaned

    # When context genuinely states cost coverage, do NOT strip
    cleaned2, flagged2 = _sanitize_cost_claims(fake, "Study drug and visits are provided at no charge.")
    assert flagged2 is False
    assert "at no charge" in cleaned2.lower()


def test_distance_hallucination_guardrail():
    from app.services.rag import _verify_distances

    cards = {"NCT06686771": {"distance_miles": 35.4}}
    bad = "Recruiting in Easton, PA (≈30 mi) and Philadelphia (35.4 mi)."
    cleaned, flagged = _verify_distances(bad, cards)
    assert flagged is True
    assert "30 mi" not in cleaned
    assert "35.4 mi" in cleaned


def test_bidirectional_breast_receptor_conflict():
    """HER2+ patient must not get TNBC-only trials marked as strong/possible matches."""
    r = client.post(
        "/api/match",
        json={
            "cancer_type": "Breast",
            "stage": "Stage II",
            "biomarkers": ["HER2+"],
            "age": 52,
            "sex": "FEMALE",
            "ecog": 1,
            "zip_code": "19713",
            "max_miles": 60,
            "limit": 50,
        },
    )
    assert r.status_code == 200
    for m in r.json()["matches"]:
        title_l = m["trial"]["title"].lower()
        if "triple-negative" in title_l or "triple negative" in title_l or "tnbc" in title_l:
            assert m["match_score"] < 50
            assert m["overall_fit"] == "needs_review"


def test_lung_treatment_query_demotes_surveys():
    """Generic lung cancer treatment query must not put community-engagement surveys at #1."""
    r = client.post(
        "/api/ask",
        json={
            "question": (
                "I'm 25 years old and I have lung cancer and hospital treatment is very expensive "
                "so suggest clinical trials so I can get treatment"
            )
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert "Cost note:" in data["answer"]
    assert len(data["trial_cards"]) > 0
    assert "community engagement" not in data["trial_cards"][0]["title"].lower()


