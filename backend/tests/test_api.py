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
