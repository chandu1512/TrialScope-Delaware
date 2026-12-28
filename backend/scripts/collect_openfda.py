"""
collect_openfda.py — Fetch structured oncology drug labels & FAERS adverse events
directly from the public openFDA JSON API (no API key required).

Replaces broken hardcoded PDF URLs with clean, structured, citable data.
Output: backend/data/fda_openfda/drugs.json
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

OUTPUT_DIR = Path(__file__).parent.parent / "data" / "fda_openfda"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

LABEL_API = "https://api.fda.gov/drug/label.json"
EVENT_API = "https://api.fda.gov/drug/event.json"

ONCOLOGY_DRUGS = [
    {"generic": "pembrolizumab", "brand": "Keytruda", "class": "PD-1 Checkpoint Inhibitor", "cancers": ["lung cancer", "breast cancer", "TNBC", "melanoma", "colorectal cancer", "head and neck cancer", "bladder cancer"]},
    {"generic": "nivolumab", "brand": "Opdivo", "class": "PD-1 Checkpoint Inhibitor", "cancers": ["lung cancer", "melanoma", "kidney cancer", "colorectal cancer", "liver cancer"]},
    {"generic": "trastuzumab deruxtecan", "brand": "Enhertu", "class": "HER2 Antibody-Drug Conjugate", "cancers": ["breast cancer", "lung cancer", "gastric cancer"]},
    {"generic": "sacituzumab govitecan", "brand": "Trodelvy", "class": "TROP2 Antibody-Drug Conjugate", "cancers": ["TNBC", "breast cancer", "bladder cancer"]},
    {"generic": "osimertinib", "brand": "Tagrisso", "class": "EGFR Tyrosine Kinase Inhibitor", "cancers": ["lung cancer"]},
    {"generic": "sotorasib", "brand": "Lumakras", "class": "KRAS G12C Inhibitor", "cancers": ["lung cancer"]},
    {"generic": "olaparib", "brand": "Lynparza", "class": "PARP Inhibitor", "cancers": ["breast cancer", "ovarian cancer", "prostate cancer", "pancreatic cancer"]},
    {"generic": "palbociclib", "brand": "Ibrance", "class": "CDK4/6 Inhibitor", "cancers": ["breast cancer"]},
    {"generic": "abemaciclib", "brand": "Verzenio", "class": "CDK4/6 Inhibitor", "cancers": ["breast cancer"]},
    {"generic": "ribociclib", "brand": "Kisqali", "class": "CDK4/6 Inhibitor", "cancers": ["breast cancer"]},
    {"generic": "enzalutamide", "brand": "Xtandi", "class": "Androgen Receptor Inhibitor", "cancers": ["prostate cancer"]},
    {"generic": "regorafenib", "brand": "Stivarga", "class": "Multi-Kinase Inhibitor", "cancers": ["colorectal cancer", "liver cancer"]},
    {"generic": "durvalumab", "brand": "Imfinzi", "class": "PD-L1 Checkpoint Inhibitor", "cancers": ["lung cancer", "liver cancer", "bladder cancer"]},
    {"generic": "atezolizumab", "brand": "Tecentriq", "class": "PD-L1 Checkpoint Inhibitor", "cancers": ["lung cancer", "liver cancer", "melanoma"]},
    {"generic": "ipilimumab", "brand": "Yervoy", "class": "CTLA-4 Checkpoint Inhibitor", "cancers": ["melanoma", "kidney cancer", "lung cancer", "colorectal cancer"]},
    {"generic": "dostarlimab", "brand": "Jemperli", "class": "PD-1 Checkpoint Inhibitor", "cancers": ["endometrial cancer", "colorectal cancer"]},
    {"generic": "tucatinib", "brand": "Tukysa", "class": "HER2 Tyrosine Kinase Inhibitor", "cancers": ["breast cancer", "colorectal cancer"]},
    {"generic": "amivantamab", "brand": "Rybrevant", "class": "EGFR/MET Bispecific Antibody", "cancers": ["lung cancer"]},
    {"generic": "capivasertib", "brand": "Truqap", "class": "AKT Inhibitor", "cancers": ["breast cancer"]},
    {"generic": "trastuzumab", "brand": "Herceptin", "class": "HER2 Monoclonal Antibody", "cancers": ["breast cancer", "gastric cancer"]},
]


def clean_text(raw: list[str] | str | None, max_len: int = 2400) -> str:
    if not raw:
        return ""
    text = " ".join(raw) if isinstance(raw, list) else str(raw)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0] + "..."
    return text


def fetch_drug_label(generic: str, brand: str) -> dict | None:
    queries = [
        f'openfda.generic_name:"{generic}"',
        f'openfda.brand_name:"{brand}"',
        f'openfda.substance_name:"{generic.upper()}"',
    ]
    for q in queries:
        try:
            resp = requests.get(LABEL_API, params={"search": q, "limit": 1}, timeout=20)
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                if results:
                    return results[0]
        except Exception:
            continue
    return None


def fetch_faers_top_reactions(generic: str, brand: str) -> dict:
    queries = [
        f'patient.drug.openfda.generic_name:"{generic}"',
        f'patient.drug.openfda.brand_name:"{brand}"',
    ]
    for q in queries:
        try:
            resp = requests.get(
                EVENT_API,
                params={
                    "search": q,
                    "count": "patient.reaction.reactionmeddrapt.exact",
                    "limit": 12,
                },
                timeout=20,
            )
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                if results:
                    total_resp = requests.get(EVENT_API, params={"search": q, "limit": 1}, timeout=20)
                    total = 0
                    if total_resp.status_code == 200:
                        total = total_resp.json().get("meta", {}).get("results", {}).get("total", 0)
                    return {
                        "total_reports": total,
                        "top_reactions": [
                            {"term": r["term"].title(), "count": r["count"]}
                            for r in results[:10]
                        ],
                    }
        except Exception:
            continue
    return {"total_reports": 0, "top_reactions": []}


def main() -> None:
    print("TrialScope DE — Fetching structured oncology data from openFDA...")
    drugs_out = []

    for idx, drug in enumerate(ONCOLOGY_DRUGS, 1):
        generic, brand = drug["generic"], drug["brand"]
        print(f"[{idx}/{len(ONCOLOGY_DRUGS)}] {brand} ({generic})...")
        label = fetch_drug_label(generic, brand)
        faers = fetch_faers_top_reactions(generic, brand)

        if not label:
            print(f"  WARNING: no label found for {brand}")
            continue

        openfda = label.get("openfda", {})
        manufacturer = ", ".join(openfda.get("manufacturer_name", [])[:2]) or "N/A"
        set_id = label.get("set_id", "")
        effective_time = label.get("effective_time", "")

        entry = {
            "generic_name": generic,
            "brand_name": brand,
            "drug_class": drug["class"],
            "cancer_types": drug["cancers"],
            "manufacturer": manufacturer,
            "fda_set_id": set_id,
            "effective_time": effective_time,
            "source_url": f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}" if set_id else "https://open.fda.gov/",
            "sections": {
                "indications_and_usage": clean_text(label.get("indications_and_usage"), 2600),
                "boxed_warning": clean_text(label.get("boxed_warning"), 1500),
                "dosage_and_administration": clean_text(label.get("dosage_and_administration"), 1600),
                "warnings_and_precautions": clean_text(label.get("warnings_and_cautions") or label.get("warnings"), 2200),
                "adverse_reactions": clean_text(label.get("adverse_reactions"), 2400),
                "mechanism_of_action": clean_text(label.get("mechanism_of_action"), 1400),
                "clinical_studies": clean_text(label.get("clinical_studies"), 1800),
            },
            "faers": faers,
        }
        drugs_out.append(entry)
        print(f"  OK | {len([v for v in entry['sections'].values() if v])} sections | FAERS reports: {faers['total_reports']:,}")
        time.sleep(0.2)

    payload = {
        "source": "openFDA Drug Label & FAERS Adverse Events API",
        "source_url": "https://open.fda.gov/",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "total_drugs": len(drugs_out),
        "drugs": drugs_out,
    }
    out_file = OUTPUT_DIR / "drugs.json"
    out_file.write_text(json.dumps(payload, indent=2))
    print(f"\nSaved {len(drugs_out)} structured oncology drug profiles -> {out_file}")


if __name__ == "__main__":
    main()
