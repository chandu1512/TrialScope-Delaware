# TrialScope Delaware

**A production-grade, 100% free-tier Hybrid RAG Oncology Clinical Trial Navigator for Delaware patients, clinicians, and researchers.**

Built by **Chandra Darapaneni** (M.S., University of Delaware).

> **Why Delaware?** Delaware faces one of the highest age-adjusted cancer incidence rates in the United States (**479.7 vs. 453.4** per 100k, NCI/CDC 2019–2023) and elevated mortality (**154.7 vs. 143.2** per 100k, 2020–2024; #15 nationally). TrialScope turns fragmented clinical trial protocols, PubMed research, openFDA drug safety reports, and county-level public health data into a unified, verified decision-support tool — hosted at **\$0/month**.

---

## What makes this more than a basic RAG chatbot

| Capability | Details |
|---|---|
| **4-Source Verified Corpus** | **16,103** ClinicalTrials.gov v2 oncology trials across DE, MD, PA, and NJ (**1,305** in Delaware, **144** actively recruiting at a Delaware site; includes `NOT_YET_RECRUITING`, `TERMINATED`, `WITHDRAWN`, and `SUSPENDED` records), **937** deduplicated PubMed papers, **20** structured openFDA oncology drug labels + **FAERS** adverse event counts, and **250** NCI/CDC Delaware county cancer statistics records → **36,615 semantic chunks**. |
| **Hybrid RRF Retrieval Engine** | Fuses **SQLite FTS5 BM25** (porter stemming + exact NCT/drug/biomarker match), **45k Bigram TF-IDF Cosine**, and **128-dim LSA Dense Vectors** via **Reciprocal Rank Fusion** + oncology synonym expansion (`TNBC`, `NSCLC`, `Keytruda`, `Enhertu`, `Helen F. Graham`, `Nemours`, etc.) + clinical metadata reranking. |
| **Hard Pre-Filters & Geo Distance** | Offline Haversine mileage from any DE/PA/MD/NJ ZIP code, recruiting status, Delaware-only toggle, county tagging (`New Castle`, `Kent`, `Sussex`), cancer category, biomarker, and pediatric flag. |
| **Structured Eligibility Matcher** | Guided patient profile (cancer type, stage, biomarkers, age, sex, ECOG, prior therapies, radius) → ranked recruiting trials with **hard mismatch guards** (primary cancer, early vs. metastatic/basket, prior-tx/pCR/residual, receptor conflicts) + protocol quotes + **printable Oncologist Visit Brief**. |
| **Live ClinicalTrials.gov Checks** | Before chat, search, or matcher responses return trials, top candidates are batch-verified against ClinicalTrials.gov v2 using `filter.ids` (15-min TTL cache, 3s timeout, rate-limit spacing). Live status, Delaware site status, contacts, and `why_stopped` overlay **before** final ranking and LLM synthesis; closed trials are dropped from recruiting lists. Outbound discovery searches send **only** cancer type, biomarker, and state — never age, ZIP code, or free text. If the API is unavailable, cards clearly say `"Not checked live, data from [date]"`. |
| **Post-Generation Citation Verifier** | Every `[NCT...]`, `[PMID:...]`, `[FDA:...]`, and `[DE-SCP:...]` citation is verified against retrieved context. Answer, citation chips, and right-rail trial cards share a single verified source list and exact standardized site names; ungrounded `"free / no charge"` cost claims are blocked automatically. |
| **Zero-Cost LLM Fallback Chain** | Uses **Groq (`openai/gpt-oss-120b` → `openai/gpt-oss-20b`)** free tier → **Google Gemini (`gemini-2.5-flash`)** free tier → **Grounded Extractive Synthesis** when no API key is configured. |
| **Automated Daily Sync Pipeline** | One orchestrator (`backend/scripts/sync_and_rebuild.py`) syncs from ClinicalTrials.gov v2 using exact `AREA[LocationState]` queries (no page cap, backoff retries, full NCT rechecks, atomic swap), rebuilds & compacts `trialscope.db.gz`, enforces quality gates (blocks if trial count drops >5%, newest update is >7 days old, or tests fail), and publishes the asset to GitHub Release `db-latest` via `.github/workflows/sync-data.yml` (daily incremental with 3-day overlap + weekly full refresh). `scripts/fetch_db.sh` downloads and checksum-verifies it during the Vercel build. |

---

## Automated Evaluation Scorecard

Run locally or in CI with `VECTOR_INDEX_DIR=/tmp/no_vec_dir python3 backend/evals/run_evals.py` (serverless FTS5 + clinical metadata rerank mode, matching live Vercel production):

| Metric | Scope |
|---|---|
| **Source Retrieval @5** *(expected doc in top 5)* | **Source retrieval only** — 30 curated queries (`run_evals.py`). Does **not** measure clinical answer accuracy or patient eligibility accuracy. |
| **Source Retrieval @10** *(expected doc in top 10)* | **Source retrieval only** — 30 curated queries. |
| **Inline Citation ID Match** | Checks that cited IDs in the generated answer exist in the retrieved context records (not clinical validity). |

> **Matcher accuracy status:** A 50-profile synthetic evaluation harness (`backend/evals/matcher_eval_profiles.json` + `backend/evals/eval_matcher.py`) has been drafted from raw ClinicalTrials.gov protocols with verbatim quotes. Every profile is currently marked **`needs human review`** — no matcher accuracy number is published on the site or README until the labels are reviewed by a human.

---

## Architecture

```text
  ClinicalTrials.gov v2 (16,103 trials)   PubMed E-utilities (937 papers)
  openFDA Labels + FAERS (20 drugs)       NCI/CDC State Cancer Profiles (250 rows)
                     \                         /
                      v                       v
         backend/scripts/sync_and_rebuild.py (Daily GH Actions)
         ┌──────────────────────────────────────────────────────┐
         │ AREA[LocationState] full/incremental sync + rechecks │
         │ SQLite FTS5 BM25 + 45k TF-IDF + 128d LSA             │
         │ 36,615 structured semantic chunks                    │
         │ Quality gates → GitHub Release `db-latest` asset     │
         └──────────────────────────┬───────────────────────────┘
                                    v
            FastAPI Backend (backend/app/)
            ├── Live filter.ids Batch Verifier (15-min cache, 3s timeout)
            ├── Privacy-Strict Discovery Search (cancer, biomarker, state only)
            ├── Hybrid RRF Retriever + Synonym Expansion
            ├── Deterministic Eligibility Pre-Screener
            ├── Groq / Gemini / Extractive Fallback RAG
            ├── Post-Generation Citation Verifier
            └── SSE Streaming (/api/ask/stream)
                                    v
        React 19 + Tailwind v4 + Recharts (frontend/src/)
        ├── Tab 1: AI Navigator (streaming cited chat + live status badges)
        ├── Tab 2: Trial Matcher (checklist + printable visit brief)
        ├── Tab 3: DE & FDA Explorer (interactive DE county map + FAERS)
        └── Tab 4: Architecture & Evals (source-retrieval benchmarks)
```

---

## Data pipeline fixes from v1 → v3

1. **Exact state queries (`AREA[LocationState]`):** Earlier `query.locn=New Jersey` missed ~4,000 NJ trials and `query.locn=Delaware` fuzzy-matched Delaware County, PA. Full refresh raised coverage from **10,980 → 16,103** trials and added `NOT_YET_RECRUITING`, `TERMINATED`, `WITHDRAWN`, and `SUSPENDED` statuses.
2. **Official update dates & honest freshness:** Uses `lastUpdatePostDateStruct.date` and exposes `last_sync_at`, `newest_trial_update`, and `data_age_days` separately from `built_at` on `/api/health` and the homepage, with a warning banner when data is >3 days old.
3. **Trial chunks schema mismatch (v2):** Fixed `process_documents.py` vs. flattened summary parsing so trial chunks contain real semantic content (**35,556** trial chunks).
4. **PubMed deduplication (v2):** Deduplicated `1,786` entries cleanly to **937** unique articles (**893** chunks).
5. **FDA & Epidemiology APIs (v2):** Live openFDA JSON labels + FAERS (**20 drugs**, **145 chunks**) and NCI/CDC State Cancer Profiles (**250 rows**, **21 chunks**).

---

## Run Locally (\$0)

### 1. Backend
```bash
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# Refresh ClinicalTrials.gov v2 (incremental with 3-day overlap; add --mode full for full recheck)
python scripts/sync_and_rebuild.py --mode incremental

# Build unified SQLite FTS5 + Hybrid Vector DB + export compressed snapshot
python scripts/build_database.py
python scripts/export_vercel_db.py

# Optional: add free GROQ_API_KEY or GEMINI_API_KEY in .env (works without keys too!)
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
# Open http://localhost:5173
```

### 3. Tests & Automated Evals
```bash
DISABLE_LIVE_CTGOV=1 pytest backend/tests/test_api.py backend/tests/test_live_and_sync.py -v
VECTOR_INDEX_DIR=/tmp/no_vec_dir python backend/evals/run_evals.py
DISABLE_LIVE_CTGOV=1 python backend/evals/eval_matcher.py   # draft; needs human review
npm --prefix frontend run build
```

---

## Deploy 100% Free (\$0/month)

| Platform | How | Free Tier |
|---|---|---|
| **Vercel (Full-stack)** | Root `vercel.json` runs `bash scripts/fetch_db.sh && cd frontend && npm run build` to pull the latest `trialscope.db.gz` from GitHub Release `db-latest`, then serves FastAPI via `api/index.py`. Set optional `GROQ_API_KEY` in Vercel and `VERCEL_DEPLOY_HOOK_URL` in GitHub Secrets so daily syncs trigger a rebuild. | Free Hobby tier |
| **Hugging Face Spaces** | Create a new **Docker** Space linked to this repo (`Dockerfile` builds both React SPA and FastAPI on port `7860`). Add optional `GROQ_API_KEY` secret in Space Settings. | 2 vCPU, **16 GB RAM**, free HTTPS URL |
| **Render** | One-click Blueprint using `render.yaml` (`healthCheckPath: /api/health`). | Free Docker web service |

---

## Disclaimer

TrialScope Delaware is an **informational research and navigation tool**, not medical advice. Always verify trial eligibility, current recruitment status, and treatment options with your oncology care team — the study team confirms final eligibility.
