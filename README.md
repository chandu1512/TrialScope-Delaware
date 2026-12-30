# TrialScope Delaware

**A production-grade, 100% free-tier Hybrid RAG Oncology Clinical Trial Navigator for Delaware patients, clinicians, and researchers.**

Built by **Chandra Darapaneni** (M.S., University of Delaware).

> **Why Delaware?** Delaware faces one of the highest age-adjusted cancer incidence rates in the United States (**479.7 vs. 453.4** per 100k, NCI/CDC 2019–2023) and elevated mortality (**154.7 vs. 143.2** per 100k, 2020–2024; #15 nationally). TrialScope turns fragmented clinical trial protocols, PubMed research, openFDA drug safety reports, and county-level public health data into a unified, verified decision-support tool — hosted at **\$0/month**.

---

## What makes this more than a basic RAG chatbot

| Capability | Details |
|---|---|
| **4-Source Verified Corpus** | **10,980** ClinicalTrials.gov v2 oncology trials (**1,107** in Delaware, **167** recruiting), **937** deduplicated PubMed papers, **20** structured openFDA oncology drug labels + **FAERS** adverse event counts, and **250** NCI/CDC Delaware county cancer statistics records → **25,790 semantic chunks**. |
| **Hybrid RRF Retrieval Engine** | Fuses **SQLite FTS5 BM25** (porter stemming + exact NCT/drug/biomarker match), **45k Bigram TF-IDF Cosine**, and **128-dim LSA Dense Vectors** via **Reciprocal Rank Fusion** + oncology synonym expansion (`TNBC`, `NSCLC`, `Keytruda`, `Enhertu`, `Helen F. Graham`, `Nemours`, etc.) + clinical metadata reranking. |
| **Hard Pre-Filters & Geo Distance** | Offline Haversine mileage from any DE/PA/MD/NJ ZIP code, recruiting status, Delaware-only toggle, county tagging (`New Castle`, `Kent`, `Sussex`), cancer category, biomarker, and pediatric flag. |
| **Structured Eligibility Matcher** | Guided patient profile (cancer type, stage, biomarkers, age, sex, ECOG, prior therapies, radius) → ranked recruiting trials with **hard mismatch guards** (primary cancer, early vs. metastatic/basket, receptor conflicts capped `< 50` / `needs_review`) + protocol quotes + **printable Oncologist Visit Brief**. |
| **Post-Generation Citation Verifier** | Every `[NCT...]`, `[PMID:...]`, `[FDA:...]`, and `[DE-SCP:...]` citation is verified against retrieved context. Answer, citation chips, and right-rail trial cards share a single verified source list and exact standardized site names; ungrounded `"free / no charge"` cost claims are blocked automatically. |
| **Zero-Cost LLM Fallback Chain** | Uses **Groq (`openai/gpt-oss-120b` → `openai/gpt-oss-20b`)** free tier → **Google Gemini (`gemini-2.5-flash`)** free tier → **Grounded Extractive Synthesis** when no API key is configured. |
| **Automated CI & RAG Benchmark** | 30-case strict evaluation suite (`backend/evals/run_evals.py`) requiring exact source IDs, primary-cancer titles, and DE-site matches where specified — measuring **Recall@5, Recall@10, MRR, NDCG@5, Citation Precision, and p50/p95 Latency**, synced live to the homepage and **How It Works** tab. |
| **Live Verification & Weekly Sync** | Slide-over Trial Detail Drawer includes URL deep links (`?tab=...`, `?trial=NCT...`) and a live **ClinicalTrials.gov v2 status & contact refresh** proxy (`/api/trials/{nct_id}/live`), plus a scheduled **GitHub Actions** cron (`sync-data.yml`) refreshing openFDA and NCI/CDC data every Monday. |

---

## Automated Evaluation Scorecard

Run locally or in CI with `VECTOR_INDEX_DIR=/tmp/no_vec_dir python3 backend/evals/run_evals.py` (serverless FTS5 + clinical metadata rerank mode, matching live Vercel production):

| Metric | Result (30 Curated Queries) |
|---|---|
| **Retrieval Recall@5** *(source in top 5)* | **100%** (`30 / 30`) |
| **Retrieval Recall@10** *(source in top 10)* | **100%** (`30 / 30`) |
| **MRR** | **0.961** |
| **NDCG@5** | **0.945** |
| **Citation Verification Precision** | **100%** (`1.000`) |
| **Retrieval Latency (p50 / p95)** | **29.1 ms / 59.4 ms** |

*Scope note:* These 30 curated queries measure **source retrieval** (whether an expected record appears in the top 5 results) and inline citation ID matching — **not** end-to-end clinical answer accuracy or patient eligibility validation.

*Category Recall@5:* DE Trials `1.00` (MRR `1.00`) · Biomarkers `1.00` (MRR `1.00`) · DE Epidemiology `1.00` (MRR `1.00`) · Exact NCT ID `1.00` (MRR `1.00`) · FDA Safety `1.00` (MRR `0.89`) · PubMed Research `1.00` (MRR `0.88`).

---

## Architecture

```text
  ClinicalTrials.gov v2 (10,980 trials)   PubMed E-utilities (937 papers)
  openFDA Labels + FAERS (20 drugs)       NCI/CDC State Cancer Profiles (250 rows)
                     \                         /
                      v                       v
          backend/scripts/build_database.py (Unified ETL)
         ┌───────────────────────────────────────────────┐
         │ SQLite DB (trials, sites, geo, fda, epi)      │
         │ SQLite FTS5 BM25 + 45k TF-IDF + 128d LSA      │
         │ 25,790 structured semantic chunks             │
         └───────────────────────┬───────────────────────┘
                                 v
            FastAPI Backend (backend/app/)
            ├── Hybrid RRF Retriever + Synonym Expansion
            ├── Deterministic Eligibility Pre-Screener
            ├── Groq / Gemini / Extractive Fallback RAG
            ├── Post-Generation Citation Verifier
            ├── Live ClinicalTrials.gov v2 Status Proxy
            └── SSE Streaming (/api/ask/stream)
                                 v
        React 19 + Tailwind v4 + Recharts (frontend/src/)
        ├── Tab 1: AI Navigator (streaming cited chat + trial cards)
        ├── Tab 2: Trial Matcher (checklist + printable visit brief)
        ├── Tab 3: DE & FDA Explorer (interactive DE county map + FAERS)
        └── Tab 4: Architecture & Evals (live benchmark scorecard)
```

---

## Data pipeline fixes from v1 → v2

Auditing the original v1 prototype surfaced four real data bugs that were fixed in v2:
1. **Trial chunks schema mismatch:** `process_documents.py` expected raw `protocolSection` JSON while `collect_trials.py` saved flattened summaries, causing all 10,980 v1 trial chunks to parse as `"Untitled / unknown"`. Fixed in `build_database.py` (which now supports both schemas and produces **24,731** real semantic chunks).
2. **PubMed ~2× duplication & lost categories:** v1 ingested both `all_pubmed_articles.json` and individual `PMID_*.json` files (`1,786` duplicates for `937` articles) and dropped `search_category`. Now deduplicated cleanly to **893** abstract chunks with categories preserved.
3. **FDA PDFs missing/unparsed:** Replaced 9 broken hardcoded FDA PDF URLs with live **openFDA JSON API** labels + **FAERS adverse event counts** for **20 major oncology drugs** (**145** structured chunks).
4. **Blocked Delaware DPH PDFs:** Replaced 11 73-byte HTTP block pages with **250 official NCI/CDC State Cancer Profiles** county × site × race records (**21** epidemiology chunks + interactive visualizations).

---

## Run Locally (\$0)

### 1. Backend
```bash
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# Refresh live public APIs (optional — openFDA & NCI/CDC JSONs are already committed)
python scripts/collect_openfda.py
python scripts/collect_de_epidemiology.py

# Build unified SQLite FTS5 + Hybrid Vector DB
python scripts/build_database.py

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
pytest backend/tests/test_api.py -v
python backend/evals/run_evals.py
npm --prefix frontend run build
```

---

## Deploy 100% Free (\$0/month)

| Platform | How | Free Tier |
|---|---|---|
| **Hugging Face Spaces (Recommended)** | Create a new **Docker** Space linked to this repo (`Dockerfile` builds both React SPA and FastAPI on port `7860`). Add optional `GROQ_API_KEY` secret in Space Settings. | 2 vCPU, **16 GB RAM**, free HTTPS URL |
| **Render** | One-click Blueprint using `render.yaml` (`healthCheckPath: /api/health`). | Free Docker web service |
| **Vercel (Frontend split)** | Import `frontend/` (uses `frontend/vercel.json`) and set `VITE_API_URL` to your backend URL. | Free global CDN |

---

## Disclaimer

TrialScope Delaware is an **informational research and navigation tool**, not medical advice. Always verify trial eligibility, current recruitment status, and treatment options with your oncology care team.
