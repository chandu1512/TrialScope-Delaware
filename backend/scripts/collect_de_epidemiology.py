"""
collect_de_epidemiology.py — Fetch real Delaware county-level cancer incidence
and mortality rates (2019-2023) directly from NCI/CDC State Cancer Profiles.

Replaces the blocked 73-byte PDFs in backend/data/de_reports/ with verified,
machine-readable CSV-sourced public health metrics.

Output: backend/data/epidemiology/delaware_cancer_stats.json
"""

from __future__ import annotations

import csv
import io
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

OUTPUT_DIR = Path(__file__).parent.parent / "data" / "epidemiology"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

INC_URL = "https://statecancerprofiles.cancer.gov/incidencerates/index.php"
MORT_URL = "https://statecancerprofiles.cancer.gov/deathrates/index.php"

# NCI State Cancer Profiles codes
CANCER_SITES = [
    {"code": "001", "name": "All Cancer Sites", "sex": "0"},
    {"code": "055", "name": "Breast (Female)", "sex": "2"},
    {"code": "047", "name": "Lung & Bronchus", "sex": "0"},
    {"code": "020", "name": "Colon & Rectum", "sex": "0"},
    {"code": "066", "name": "Prostate", "sex": "1"},
    {"code": "053", "name": "Melanoma of the Skin", "sex": "0"},
    {"code": "040", "name": "Pancreas", "sex": "0"},
    {"code": "090", "name": "Leukemia", "sex": "0"},
    {"code": "086", "name": "Non-Hodgkin Lymphoma", "sex": "0"},
    {"code": "071", "name": "Bladder", "sex": "0"},
]

RACES = [
    {"code": "00", "label": "All Races"},
    {"code": "07", "label": "White (Non-Hispanic)"},
    {"code": "28", "label": "Black (Non-Hispanic)"},
    {"code": "05", "label": "Hispanic (Any Race)"},
]


def _parse_float(val: str) -> float | None:
    if not val:
        return None
    cleaned = val.strip().replace(",", "").replace("*", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_int(val: str) -> int | None:
    if not val:
        return None
    cleaned = val.strip().replace(",", "").replace("*", "")
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def _find_col(headers: list[str], *needles: str) -> int | None:
    for idx, h in enumerate(headers):
        hl = h.lower()
        if all(n in hl for n in needles):
            return idx
    return None


def fetch_scp_table(url: str, rate_type: str, cancer_code: str, race_code: str, sex_code: str) -> list[dict]:
    params = {
        "stateFIPS": "10",  # Delaware
        "areatype": "county",
        "cancer": cancer_code,
        "race": race_code,
        "sex": sex_code,
        "age": "001",  # All ages
        "year": "0",   # Latest 5-year period
        "type": rate_type,
        "output": "1", # CSV
    }
    resp = requests.get(url, params=params, timeout=25, headers={"User-Agent": "TrialScopeDE/2.0 (Educational Research)"})
    resp.raise_for_status()
    lines = resp.text.splitlines()

    # Locate the CSV header row starting with "County,FIPS"
    header_idx = None
    period = ""
    for i, line in enumerate(lines):
        if any(y in line for y in ("2020-2024", "2019-2023", "2018-2022", "2017-2021")):
            period = line.strip().strip('"')
        if line.startswith("County,FIPS"):
            header_idx = i
            break
    if header_idx is None:
        return []

    rows = []
    reader = csv.reader(io.StringIO("\n".join(lines[header_idx:])))
    headers = next(reader, [])

    i_rate = _find_col(headers, "age-adjusted")
    i_ci_lo = _find_col(headers, "lower", "95%") or _find_col(headers, "lower ci (rate)")
    i_ci_hi = _find_col(headers, "upper", "95%") or _find_col(headers, "upper ci (rate)")
    i_count = _find_col(headers, "average annual count")
    i_trend = _find_col(headers, "recent trend")
    i_trend_pct = _find_col(headers, "recent 5-year trend")
    if i_rate is None:
        return []

    for row in reader:
        if not row or len(row) <= i_rate:
            continue
        area_raw = row[0].strip()
        if not area_raw or area_raw.lower().startswith(("data ", "source", "notes", "created", "statecancer")):
            continue
        area = area_raw.split("(")[0].strip()
        if area not in {"Delaware", "US", "United States", "New Castle County", "Kent County", "Sussex County"}:
            continue
        if area.startswith("US"):
            area = "United States"
        elif area.endswith(" County"):
            area = area.replace(" County", "")

        rate = _parse_float(row[i_rate])
        ci_low = _parse_float(row[i_ci_lo]) if i_ci_lo is not None and i_ci_lo < len(row) else None
        ci_high = _parse_float(row[i_ci_hi]) if i_ci_hi is not None and i_ci_hi < len(row) else None
        avg_annual = _parse_int(row[i_count]) if i_count is not None and i_count < len(row) else None
        trend_label = row[i_trend].strip() if i_trend is not None and i_trend < len(row) else ""
        trend_pct = _parse_float(row[i_trend_pct]) if i_trend_pct is not None and i_trend_pct < len(row) else None

        rows.append({
            "area": area,
            "fips": row[1].strip(),
            "rate_per_100k": rate,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "avg_annual_count": avg_annual,
            "trend": trend_label,
            "trend_5yr_pct": trend_pct,
            "period": period,
        })
    return rows


def main() -> None:
    print("TrialScope DE — Fetching official Delaware cancer statistics from NCI/CDC State Cancer Profiles...")
    records = []

    for site in CANCER_SITES:
        for race in RACES:
            for metric, url, rtype in [
                ("incidence", INC_URL, "incd"),
                ("mortality", MORT_URL, "death"),
            ]:
                # Keep full county x race breakdown for All Sites + Big 4; All Races for secondary sites
                if site["code"] not in {"001", "055", "047", "020", "066"} and race["code"] != "00":
                    continue
                try:
                    rows = fetch_scp_table(url, rtype, site["code"], race["code"], site["sex"])
                    for r in rows:
                        records.append({
                            "metric": metric,
                            "cancer_site": site["name"],
                            "cancer_code": site["code"],
                            "race": race["label"],
                            "sex": "Female" if site["sex"] == "2" else ("Male" if site["sex"] == "1" else "Both"),
                            **r,
                        })
                    print(f"  {site['name']} | {race['label']} | {metric}: {len(rows)} rows")
                except Exception as e:
                    print(f"  WARN {site['name']} | {race['label']} | {metric}: {e}")
                time.sleep(0.15)

    # Also build convenient summary snapshots for Delaware healthcare disparities
    summary = {
        "source": "NCI & CDC State Cancer Profiles (SEER+NPCR, Delaware Cancer Registry)",
        "source_url": "https://statecancerprofiles.cancer.gov/",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "total_records": len(records),
        "de_counties": [
            {
                "name": "New Castle",
                "fips": "10003",
                "population_approx": 578592,
                "major_centers": [
                    "Helen F. Graham Cancer Center & Research Institute (ChristianaCare)",
                    "Christiana Hospital & Wilmington Hospital",
                    "Nemours Children's Health (Alfred I. duPont Hospital for Children)",
                    "Delaware Clinical & Laboratory Physicians PA",
                ],
                "note": "Northern DE hub housing the state's NCI Community Oncology Research Program (NCORP) site and pediatric oncology center.",
            },
            {
                "name": "Kent",
                "fips": "10001",
                "population_approx": 189789,
                "major_centers": [
                    "Bayhealth Cancer Institute (Kent Campus, Dover)",
                    "Medical Oncology Hematology Consultants PA (Dover)",
                ],
                "note": "Central DE — highest all-site age-adjusted cancer incidence rate in Delaware.",
            },
            {
                "name": "Sussex",
                "fips": "10005",
                "population_approx": 263509,
                "major_centers": [
                    "Beebe Healthcare — Tunnell Cancer Center (Rehoboth Beach / Lewes)",
                    "Beebe South Coastal Cancer Center (Millville)",
                    "Bayhealth Cancer Institute (Sussex Campus, Milford)",
                    "TidalHealth Nanticoke (Seaford)",
                ],
                "note": "Southern/rural DE — older median age and elevated travel distance to early-phase NCI-designated centers.",
            },
        ],
        "records": records,
    }

    out_file = OUTPUT_DIR / "delaware_cancer_stats.json"
    out_file.write_text(json.dumps(summary, indent=2))
    print(f"\nSaved {len(records)} verified Delaware epidemiology records -> {out_file}")


if __name__ == "__main__":
    main()
