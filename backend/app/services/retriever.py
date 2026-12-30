"""
Hybrid Retrieval Engine for TrialScope Delaware v2.

Combines three complementary signals via Reciprocal Rank Fusion (RRF):
1. Lexical BM25 via SQLite FTS5 (porter stemming + exact drug/NCT/biomarker match)
2. Sparse Bigram TF-IDF Cosine Similarity (45k oncology-weighted vocabulary)
3. Dense Semantic LSA Similarity (128-dim SVD projection)

Plus:
- Oncology synonym & Delaware-entity query expansion
- Hard metadata filtering (recruiting only, DE only, cancer type, biomarker, phase, ZIP radius)
- Clinical metadata boosting (recruiting status, Delaware sites, section relevance)
- Source diversity & NCT deduplication so results cover distinct trials/sources
"""

from __future__ import annotations

import json
import pickle
import re
import sqlite3
import time
from typing import Any, Optional

from app.config import settings
from app.models.schemas import SearchFilters
from app.services.db import get_conn
from app.utils.geo import haversine_miles, resolve_coords

# Oncology synonym expansion map (improves recall on patient & clinician phrasing)
SYNONYM_MAP: dict[str, list[str]] = {
    "tnbc": ["triple negative breast cancer", "triple-negative"],
    "triple negative": ["tnbc", "triple-negative breast cancer"],
    "nsclc": ["non-small cell lung cancer", "lung adenocarcinoma"],
    "sclc": ["small cell lung cancer"],
    "crc": ["colorectal cancer", "colon cancer", "rectal cancer"],
    "colon cancer": ["colorectal"],
    "keytruda": ["pembrolizumab", "pd-1"],
    "opdivo": ["nivolumab", "pd-1"],
    "enhertu": ["trastuzumab deruxtecan", "her2"],
    "trodelvy": ["sacituzumab govitecan", "tnbc"],
    "tagrisso": ["osimertinib", "egfr"],
    "lumakras": ["sotorasib", "kras"],
    "lynparza": ["olaparib", "parp", "brca"],
    "ibrance": ["palbociclib", "cdk4"],
    "verzenio": ["abemaciclib", "cdk4"],
    "kisqali": ["ribociclib", "cdk4"],
    "xtandi": ["enzalutamide", "prostate"],
    "stivarga": ["regorafenib", "colorectal"],
    "imfinzi": ["durvalumab", "pd-l1"],
    "tecentriq": ["atezolizumab", "pd-l1"],
    "yervoy": ["ipilimumab", "ctla-4"],
    "herceptin": ["trastuzumab", "her2"],
    "jemperli": ["dostarlimab", "dmmr"],
    "tukysa": ["tucatinib", "her2"],
    "rybrevant": ["amivantamab", "egfr"],
    "truqap": ["capivasertib", "pik3ca"],
    "christianacare": ["helen f graham", "christiana care", "christiana hospital"],
    "christiana care": ["helen f graham", "christianacare", "newark"],
    "graham": ["helen f graham", "christiana care"],
    "nemours": ["alfred i dupont", "children", "pediatric"],
    "beebe": ["tunnell", "lewes", "rehoboth", "sussex"],
    "bayhealth": ["dover", "milford", "kent"],
    "side effects": ["adverse reactions", "adverse events", "faers", "safety", "warnings"],
    "qualify": ["eligibility", "inclusion criteria", "exclusion criteria"],
    "eligible": ["eligibility", "inclusion criteria"],
    "mortality": ["death rate", "mortality rate", "deaths"],
    "hotspot": ["incidence", "kent county", "sussex county", "new castle county"],
}

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "to", "for",
    "of", "with", "and", "or", "by", "from", "about", "what", "which", "who",
    "where", "when", "how", "why", "can", "could", "should", "would", "do", "does",
    "did", "have", "has", "i", "me", "my", "you", "your", "there", "near",
    "delaware", "de", "tell", "give", "find", "list", "show", "explain", "any",
    "some", "that", "this", "these", "those", "be", "been", "being", "am",
    "im", "i'm", "currently", "please", "help", "much", "many", "more", "less",
    "most", "very", "high", "higher", "highest", "so", "than", "reason", "reasons",
    "hey", "hi", "hello", "just", "want", "won", "need", "know", "money", "cost",
    "free", "afford", "good", "really", "happening", "going", "go", "done", "doing",
    "getting", "looking", "second", "third", "first", "fourth", "stage", "thank",
    "thanks", "will", "only", "still", "right", "now", "like", "maybe", "think",
    "people", "person", "thing", "things", "lot", "better", "best", "it", "its",
    "they", "them", "their", "we", "our", "us", "also", "no", "not", "without",
    "charge", "pay", "paid", "treatment", "treatments",
}

CANCER_QUERY_MAP: dict[str, list[str]] = {
    "Breast": ["breast cancer", "breast", "tnbc", "triple negative", "triple-negative", "dcis"],
    "Lung": ["lung cancer", "lung", "nsclc", "sclc", "non-small cell", "mesothelioma"],
    "Colorectal": ["colorectal", "colon cancer", "colon", "rectal cancer", "rectal", "crc"],
    "Prostate": ["prostate cancer", "prostate", "mcrpc"],
    "Melanoma": ["melanoma", "skin cancer"],
    "Pancreatic": ["pancreatic", "pancreas", "pdac"],
    "Ovarian": ["ovarian", "ovary"],
    "Leukemia": ["leukemia", "aml", "cll", "cml", "acute lymphoblastic"],
    "Lymphoma": ["lymphoma", "hodgkin", "dlbcl", "myeloma"],
    "Bladder": ["bladder", "urothelial"],
    "Kidney": ["kidney cancer", "kidney", "renal cell", "rcc"],
    "Liver": ["liver cancer", "liver", "hepatocellular", "hcc", "cholangiocarcinoma"],
    "Brain": ["brain cancer", "brain", "glioblastoma", "glioma"],
    "Head & Neck": ["head and neck", "hnscc", "oropharyngeal", "laryngeal"],
    "Thyroid": ["thyroid cancer", "thyroid"],
    "Endometrial": ["endometrial", "uterine", "cervical"],
    "Gastric": ["gastric", "stomach cancer", "esophageal"],
    "Pediatric": ["pediatric", "childhood", "children", "dupont", "nemours", "neuroblastoma"],
}


def detect_cancer_types(query: str) -> list[str]:
    ql = query.lower()
    hits: list[str] = []
    for cat, phrases in CANCER_QUERY_MAP.items():
        if any(re.search(rf"\b{re.escape(p)}\b", ql) for p in phrases):
            hits.append(cat)
    return hits


BIOMARKER_QUERY_MAP: dict[str, list[str]] = {
    "TNBC": ["tnbc", "triple negative", "triple-negative"],
    "HER2+": ["her2", "her-2"],
    "HR+/ER+": ["er+", "er-positive", "hr+", "hormone receptor"],
    "BRCA1/2": ["brca", "brca1", "brca2"],
    "EGFR": ["egfr"],
    "KRAS": ["kras", "g12c"],
    "ALK": ["alk"],
    "ROS1": ["ros1"],
    "BRAF": ["braf"],
    "PD-L1/PD-1": ["pd-l1", "pd-1", "pdl1", "pd1"],
    "MSI-H/dMMR": ["msi-h", "dmmr", "mismatch repair"],
}

_COST_QUERY_RE = re.compile(
    r"\b(no money|any money|money|free|cost|costs|afford|affordable|price|pay|paying|insurance|financial|charge|expense|expensive|bill|bills|broke|uninsured)\b",
    re.I,
)


def extract_clinical_entities(query: str) -> dict[str, Any]:
    """Extract structured clinical entities before retrieval (cancer type, stage, biomarkers, cost intent)."""
    ql = query.lower()
    cancer_types = detect_cancer_types(query)
    biomarkers = [
        bm for bm, phrases in BIOMARKER_QUERY_MAP.items()
        if any(re.search(rf"\b{re.escape(p)}\b", ql) for p in phrases)
    ]
    stage = None
    if re.search(r"\b(stage\s*iv|stage\s*4|fourth stage|metastatic)\b", ql):
        stage = "stage iv"
    elif re.search(r"\b(stage\s*iii|stage\s*3|third stage)\b", ql):
        stage = "stage iii"
    elif re.search(r"\b(stage\s*ii|stage\s*2|second stage)\b", ql):
        stage = "stage ii"
    elif re.search(r"\b(stage\s*i\b|stage\s*1\b|first stage)\b", ql):
        stage = "stage i"
    return {
        "cancer_types": cancer_types,
        "biomarkers": biomarkers,
        "stage": stage,
        "wants_cost": bool(_COST_QUERY_RE.search(ql)),
    }


NCT_RE = re.compile(r"\bNCT\d{8}\b", re.I)


def expand_query(query: str) -> tuple[str, list[str]]:
    ql = query.lower()
    extras: list[str] = []
    for key, syns in SYNONYM_MAP.items():
        if key in ql:
            for s in syns:
                if s not in ql and s not in extras:
                    extras.append(s)
    # Normalize spoken stage numbers ("second stage" -> "stage ii")
    for spoken, canonical in (
        ("first stage", "stage i"),
        ("second stage", "stage ii"),
        ("third stage", "stage iii"),
        ("fourth stage", "stage iv"),
    ):
        if spoken in ql and canonical not in ql:
            extras.append(canonical)
    expanded = query if not extras else f"{query} {' '.join(extras[:6])}"
    return expanded, extras


def _tokenize_for_fts(text: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9+-]*", text.lower())
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        if len(tok) < 2 or tok in STOPWORDS:
            continue
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out[:14]


def detect_query_intent(query: str) -> dict[str, Any]:
    ql = query.lower()
    explicit_trials = any(
        w in ql
        for w in ("trial", "trials", "recruiting", "enrolling", "eligib", "qualify", "phase 1", "phase 2", "phase 3", "nct")
    )
    wants_centers = (not explicit_trials) and any(
        w in ql
        for w in (
            "treatment center", "cancer center", "hospital", "facility", "facilities",
            "where can i get treated", "major center",
        )
    )
    wants_epi = wants_centers or (
        not explicit_trials
        and any(
            w in ql
            for w in (
                "mortality", "death rate", "incidence", "disparit", "rate in delaware",
                "rates in delaware", "statistics", "stats", "county", "counties",
                "kent county", "sussex county", "new castle", "hotspot", "screening",
                "rank", "african american", "black ", "hispanic", "how common",
                "why cancer", "more cancer", "higher", "highest", "so high",
                "so many", "cancer rate", "cancer burden", "epidemiolog",
                "why is cancer", "why are cancer", "why does delaware",
            )
        )
    )
    wants_drug = any(
        w in ql
        for w in (
            "side effect", "adverse", "faers", "warning", "boxed warning",
            "dosage", "dosing", "fda", "mechanism of action", "safety",
            "pembrolizumab", "keytruda", "nivolumab", "opdivo", "enhertu",
            "trastuzumab", "trodelvy", "sacituzumab", "osimertinib", "tagrisso",
            "sotorasib", "lumakras", "olaparib", "lynparza", "palbociclib",
            "ibrance", "abemaciclib", "verzenio", "ribociclib", "kisqali",
            "enzalutamide", "xtandi", "regorafenib", "stivarga", "durvalumab",
            "imfinzi", "atezolizumab", "tecentriq", "ipilimumab", "yervoy",
            "dostarlimab", "tucatinib", "amivantamab", "capivasertib",
        )
    )
    wants_research = any(
        w in ql
        for w in (
            "what is ", "explain ", "research", "study shows", "pubmed",
            "evidence", "outcomes", "survival", "barrier", "enrollment barrier",
            "why do patients", "biomarker testing", "paper", "literature",
            "why cancer", "why is cancer", "why are cancer", "why does delaware",
            "cause", "risk factor", "environment", "pollution", "more cancer",
            "higher", "highest", "disparit",
        )
    )
    wants_trials = explicit_trials or any(
        w in ql
        for w in (
            "clinical", "near ", "running", "newark", "wilmington", "dover",
            "lewes", "rehoboth", "seaford", "graham", "christiana", "beebe",
            "bayhealth", "nemours", "dupont",
        )
    )
    wants_de = any(
        w in ql
        for w in (
            "delaware", " de ", " de?", "newark", "wilmington", "dover", "lewes",
            "rehoboth", "georgetown", "seaford", "christiana", "graham",
            "beebe", "bayhealth", "nemours", "dupont", "kent", "sussex",
            "new castle",
        )
    ) or ql.endswith(" de")
    wants_recruiting = any(
        w in ql
        for w in ("recruiting", "enrolling", "open trial", "currently open", "available", "near ", "qualify", "eligible")
    )
    cancer_types = detect_cancer_types(query)
    asks_where_to_go = bool(re.search(r"\bclinics?\b", ql)) or any(
        w in ql
        for w in (
            "where to go", "where i have to go", "where should i go",
            "where do i go", "where to get treatment", "where do i get treatment",
            "where i have to get", "where can i go", "where can i get treated",
            "which hospital", "which hospitals",
        )
    )
    return {
        "wants_epi": wants_epi,
        "wants_centers": wants_centers,
        "asks_where_to_go": asks_where_to_go,
        "wants_drug": wants_drug,
        "wants_research": wants_research,
        "wants_trials": wants_trials or (not wants_epi and not wants_drug and not wants_research),
        "wants_de": wants_de,
        "wants_recruiting": wants_recruiting,
        "cancer_types": cancer_types,
        "nct_ids": [m.upper() for m in NCT_RE.findall(query)],
    }


class HybridRetriever:
    """Lazy-loaded, thread-safe hybrid retriever (FTS5 BM25 + TF-IDF + LSA Dense)."""

    def __init__(self) -> None:
        self._loaded = False
        self._tfidf_matrix: Any = None
        self._dense_matrix: Any = None
        self._rowids: Any = None
        self._rowid_to_pos: dict[int, int] = {}
        self._vectorizer: Any = None
        self._svd: Any = None

    def ensure_loaded(self) -> None:
        if self._loaded:
            return
        vdir = settings.VECTOR_INDEX_DIR
        if (vdir / "tfidf_matrix.npz").exists():
            try:
                import numpy as np
                from scipy import sparse

                self._tfidf_matrix = sparse.load_npz(vdir / "tfidf_matrix.npz")
                self._dense_matrix = np.load(vdir / "dense_embeddings.npy")
                self._rowids = np.load(vdir / "chunk_rowids.npy")
                self._rowid_to_pos = {int(rid): i for i, rid in enumerate(self._rowids)}
                with open(vdir / "vectorizer.pkl", "rb") as f:
                    self._vectorizer = pickle.load(f)
                with open(vdir / "svd.pkl", "rb") as f:
                    self._svd = pickle.load(f)
            except ImportError:
                # Lightweight serverless runtime (e.g. Vercel): run FTS5 BM25 + synonym + metadata rerank
                self._tfidf_matrix = None
        self._loaded = True

    def _allowed_rowids(
        self, conn: sqlite3.Connection, filters: Optional[SearchFilters]
    ) -> Optional[set[int]]:
        if not filters:
            return None
        has_any = any([
            filters.states,
            filters.recruiting_only,
            filters.de_only,
            filters.cancer_types,
            filters.biomarkers,
            filters.phases,
            filters.pediatric_only,
            filters.zip_code and filters.max_miles,
        ])
        if not has_any:
            return None

        clauses = ["1=1"]
        params: list[Any] = []
        if filters.recruiting_only:
            clauses.append("t.status IN ('RECRUITING', 'ENROLLING_BY_INVITATION')")
        if filters.de_only:
            clauses.append("t.has_de_site = 1")
        if filters.pediatric_only:
            clauses.append("t.is_pediatric = 1")
        if filters.states:
            st_clauses = []
            for st in filters.states:
                st_clauses.append("lower(t.states) LIKE ?")
                params.append(f'%"{st.lower()}"%')
            clauses.append("(" + " OR ".join(st_clauses) + ")")
        if filters.cancer_types:
            c_clauses = []
            for ct in filters.cancer_types:
                c_clauses.append("lower(t.cancer_categories) LIKE ?")
                params.append(f'%"{ct.lower()}"%')
            clauses.append("(" + " OR ".join(c_clauses) + ")")
        if filters.biomarkers:
            b_clauses = []
            for bm in filters.biomarkers:
                b_clauses.append("lower(t.biomarkers) LIKE ?")
                params.append(f'%"{bm.lower()}"%')
            clauses.append("(" + " OR ".join(b_clauses) + ")")
        if filters.phases:
            p_clauses = []
            for ph in filters.phases:
                p_clauses.append("upper(t.phases) LIKE ?")
                params.append(f'%"{ph.upper()}"%')
            clauses.append("(" + " OR ".join(p_clauses) + ")")

        rows = conn.execute(
            f"SELECT t.nct_id FROM trials t WHERE {' AND '.join(clauses)}", params
        ).fetchall()
        allowed_ncts = {r["nct_id"] for r in rows}

        # Apply ZIP distance filter if requested
        if filters.zip_code and filters.max_miles and allowed_ncts:
            origin = resolve_coords(zip_code=filters.zip_code)
            if origin:
                nct_ok: set[str] = set()
                nlist = list(allowed_ncts)
                for i in range(0, len(nlist), 500):
                    batch = nlist[i : i + 500]
                    ph = ",".join("?" for _ in batch)
                    for sr in conn.execute(
                        f"SELECT nct_id, lat, lon FROM trial_sites WHERE nct_id IN ({ph})",
                        batch,
                    ).fetchall():
                        if sr["lat"] is not None and sr["lon"] is not None:
                            if haversine_miles(origin, (sr["lat"], sr["lon"])) <= filters.max_miles:
                                nct_ok.add(sr["nct_id"])
                allowed_ncts = nct_ok

        # Map allowed trials -> chunk rowids (plus always keep pubmed/fda/epi unless recruiting_only/de_only)
        keep_non_trial = not (filters.recruiting_only or filters.de_only or filters.pediatric_only or filters.phases)
        allowed_rowids: set[int] = set()
        if allowed_ncts:
            nlist = list(allowed_ncts)
            for i in range(0, len(nlist), 500):
                batch = nlist[i : i + 500]
                ph = ",".join("?" for _ in batch)
                for cr in conn.execute(
                    f"SELECT id FROM chunks WHERE source_type='clinical_trial' AND source_id IN ({ph})",
                    batch,
                ).fetchall():
                    allowed_rowids.add(int(cr["id"]))
        if keep_non_trial:
            for cr in conn.execute(
                "SELECT id FROM chunks WHERE source_type != 'clinical_trial'"
            ).fetchall():
                allowed_rowids.add(int(cr["id"]))
        return allowed_rowids

    def search(
        self,
        query: str,
        top_k: int = 8,
        filters: Optional[SearchFilters] = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        self.ensure_loaded()
        conn = get_conn()

        expanded_query, added_syns = expand_query(query)
        entities = extract_clinical_entities(query)
        intent = detect_query_intent(query)
        intent["entities"] = entities
        allowed = self._allowed_rowids(conn, filters)

        rrf_scores: dict[int, float] = {}
        K_RRF = 60.0

        # 0. Exact NCT ID hits jump straight to top
        if intent["nct_ids"]:
            ph = ",".join("?" for _ in intent["nct_ids"])
            for r in conn.execute(
                f"SELECT id FROM chunks WHERE source_type='clinical_trial' AND source_id IN ({ph})",
                intent["nct_ids"],
            ).fetchall():
                rrf_scores[int(r["id"])] = rrf_scores.get(int(r["id"]), 0.0) + 0.25

        # 1a. Focused pre-search FTS5 pass on extracted cancer/biomarker terms (prevents noisy voice filler from drowning hits)
        is_long_conversational = len(query.split()) > 10
        if entities["cancer_types"] and intent["wants_trials"] and not intent["nct_ids"] and not intent["wants_drug"] and not intent["wants_epi"] and is_long_conversational:
            entity_terms = []
            for ct in entities["cancer_types"]:
                entity_terms.extend(p for p in CANCER_QUERY_MAP.get(ct, [ct.lower()]) if " " not in p and "-" not in p)
            if entity_terms:
                ent_expr = " OR ".join(f'"{t}"' for t in list(dict.fromkeys(entity_terms))[:8])
                if entities["stage"] and entities["stage"] in ("stage i", "stage ii", "stage iii"):
                    ent_expr = f'({ent_expr}) AND ("{entities["stage"]}" OR "early" OR "resectable" OR "stage")'
                try:
                    ent_rows = conn.execute(
                        """
                        SELECT rowid, bm25(chunks_fts, 4.0, 1.0, 5.0, 2.5, 2.5) AS rank
                        FROM chunks_fts
                        WHERE chunks_fts MATCH ?
                        ORDER BY rank
                        LIMIT 80
                        """,
                        (ent_expr,),
                    ).fetchall()
                    pos = 0
                    for r in ent_rows:
                        rid = int(r[0])
                        if allowed is not None and rid not in allowed:
                            continue
                        pos += 1
                        rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 0.85 / (K_RRF + pos)
                except sqlite3.OperationalError:
                    pass

        # 1b. SQLite FTS5 BM25 search
        toks = _tokenize_for_fts(expanded_query)
        if toks:
            # Escape each token cleanly for FTS5 OR query
            fts_expr = " OR ".join(f'"{t}"' for t in toks)
            try:
                fts_rows = conn.execute(
                    """
                    SELECT rowid, bm25(chunks_fts, 4.0, 1.0, 5.0, 2.5, 2.5) AS rank
                    FROM chunks_fts
                    WHERE chunks_fts MATCH ?
                    ORDER BY rank
                    LIMIT 120
                    """,
                    (fts_expr,),
                ).fetchall()
                pos = 0
                for r in fts_rows:
                    rid = int(r[0])
                    if allowed is not None and rid not in allowed:
                        continue
                    pos += 1
                    rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 1.15 / (K_RRF + pos)
            except sqlite3.OperationalError:
                pass

        # 2. Sparse Bigram TF-IDF Cosine + 3. Dense LSA Cosine (optional when ML deps installed)
        if self._tfidf_matrix is not None and self._vectorizer is not None and self._rowids is not None:
            import numpy as np
            from sklearn.preprocessing import normalize

            q_tfidf = self._vectorizer.transform([expanded_query]).astype(np.float32)
            tfidf_scores = (self._tfidf_matrix @ q_tfidf.T).toarray().ravel()

            if tfidf_scores.size > 0:
                top_n = min(150, tfidf_scores.size)
                cand_idx = np.argpartition(tfidf_scores, -top_n)[-top_n:]
                cand_idx = cand_idx[np.argsort(tfidf_scores[cand_idx])[::-1]]
                pos = 0
                for idx in cand_idx:
                    if tfidf_scores[idx] <= 0.01:
                        break
                    rid = int(self._rowids[idx])
                    if allowed is not None and rid not in allowed:
                        continue
                    pos += 1
                    rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 1.0 / (K_RRF + pos)

            # Dense LSA semantic similarity
            if self._dense_matrix is not None and self._svd is not None:
                q_dense = normalize(self._svd.transform(q_tfidf).astype(np.float32))
                dense_scores = (self._dense_matrix @ q_dense.T).ravel()
                top_d = min(100, dense_scores.size)
                d_idx = np.argpartition(dense_scores, -top_d)[-top_d:]
                d_idx = d_idx[np.argsort(dense_scores[d_idx])[::-1]]
                pos = 0
                for idx in d_idx:
                    if dense_scores[idx] <= 0.08:
                        break
                    rid = int(self._rowids[idx])
                    if allowed is not None and rid not in allowed:
                        continue
                    pos += 1
                    rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 0.65 / (K_RRF + pos)

        # Fetch candidate chunk records for metadata reranking & diversity
        if not rrf_scores:
            return {
                "results": [],
                "intent": intent,
                "expanded_query": expanded_query if added_syns else None,
                "retrieval_time_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        # Ensure compact curated Delaware epidemiology records aren't drowned out by 24k trial chunks
        if intent["wants_epi"] and intent["wants_de"]:
            epi_rows = conn.execute(
                "SELECT id FROM chunks WHERE source_type = 'de_epidemiology'"
            ).fetchall()
            for er in epi_rows:
                eid = int(er["id"])
                if allowed is None or eid in allowed:
                    rrf_scores[eid] = rrf_scores.get(eid, 0.012)
        if intent.get("asks_where_to_go"):
            dc_row = conn.execute(
                "SELECT id FROM chunks WHERE source_id = 'DE-CENTERS' LIMIT 1"
            ).fetchone()
            if dc_row:
                did = int(dc_row["id"])
                if allowed is None or did in allowed:
                    rrf_scores[did] = max(rrf_scores.get(did, 0.0), 0.04)

        top_candidates = sorted(rrf_scores.items(), key=lambda x: -x[1])[:120]
        c_ids = [rid for rid, _ in top_candidates]
        ph = ",".join("?" for _ in c_ids)
        rows = conn.execute(f"SELECT * FROM chunks WHERE id IN ({ph})", c_ids).fetchall()
        row_map = {int(r["id"]): r for r in rows}

        # Clinical metadata & intent reranking
        reranked: list[tuple[float, dict[str, Any]]] = []
        for rid, base_score in top_candidates:
            r = row_map.get(rid)
            if not r:
                continue
            st = r["source_type"]
            score = base_score

            # Boost matching source types to user intent
            ql = query.lower()
            if intent.get("asks_where_to_go") and st == "de_epidemiology" and r["source_id"] == "DE-CENTERS":
                score *= 2.8
            elif intent["wants_epi"] and st == "de_epidemiology":
                score *= 2.45 if intent["wants_de"] else 1.85
                sid = r["source_id"] or ""
                if intent.get("wants_centers") and sid == "DE-CENTERS":
                    score *= 2.4
                elif not intent.get("wants_centers") and not intent["cancer_types"]:
                    # Prefer All Cancer Sites over organ-specific tables when no cancer type is named
                    if "All Cancer Sites" in sid:
                        if "mortality" in ql and sid.endswith(":mortality"):
                            score *= 2.2
                        elif "incidence" in ql and sid.endswith(":incidence"):
                            score *= 2.2
                        else:
                            score *= 1.65
                elif intent["cancer_types"]:
                    if any(ct.lower() in sid.lower() for ct in intent["cancer_types"]):
                        score *= 1.85
            elif intent["wants_drug"] and st == "fda_drug":
                score *= 1.80
                if "side effect" in ql or "adverse" in ql:
                    if r["section"] in {"faers_adverse_events", "adverse_reactions"}:
                        score *= 1.25
            elif intent["wants_research"] and st == "pubmed":
                score *= 1.45
            elif intent["wants_trials"] and st == "clinical_trial":
                score *= 1.35

            # Boost recruiting trials, DE sites, explicit hospitals & primary cancer match
            if st == "clinical_trial":
                title_l = (r["title"] or "").lower()
                text_l = (r["text"] or "").lower()
                if intent["cancer_types"]:
                    cats_l = [c.lower() for c in json.loads(r["cancer_categories"] or "[]")]
                    wants_l = [c.lower() for c in intent["cancer_types"]]
                    title_hit = any(
                        any(re.search(rf"\b{re.escape(p)}\b", title_l) for p in CANCER_QUERY_MAP.get(ct, [ct.lower()]))
                        for ct in intent["cancer_types"]
                    )
                    cat_hit = any(w in cats_l for w in wants_l)
                    if title_hit:
                        score *= 1.85
                    elif cat_hit:
                        score *= 1.15
                    else:
                        # Strongly demote off-topic cancer trials (e.g. breast/neuroblastoma on a lung question)
                        score *= 0.12
                for hosp in ("beebe", "helen f graham", "graham", "bayhealth", "nemours", "dupont", "christiana"):
                    if hosp in ql and hosp in text_l:
                        score *= 1.55
                        break
                names_other_state = any(
                    w in ql
                    for w in ("pennsylvania", "philadelphia", "philly", "pittsburgh", "maryland", "baltimore", "bethesda", "new jersey", "jersey", "new brunswick", "hackensack", "pa ", "md ", "nj ")
                )
                if intent["wants_de"] and r["has_de_site"]:
                    score *= 1.42
                elif intent["wants_trials"] and not intent["nct_ids"] and not names_other_state and r["has_de_site"]:
                    score *= 1.32
                wants_historical = bool(intent["nct_ids"]) or any(
                    w in ql for w in ("completed", "past trial", "closed", "terminated", "withdrawn", "previous", "history", "results of")
                )
                if intent["wants_recruiting"] and r["status"] == "RECRUITING":
                    score *= 1.55
                elif intent["wants_trials"] and not wants_historical:
                    if r["status"] == "RECRUITING":
                        score *= 1.65
                    elif r["status"] == "ENROLLING_BY_INVITATION":
                        score *= 1.25
                    elif r["status"] in ("COMPLETED", "TERMINATED", "WITHDRAWN", "SUSPENDED"):
                        score *= 0.65
                elif r["status"] == "RECRUITING":
                    score *= 1.15

                # When a patient asks for treatment trials, gently demote surveys/community-engagement studies
                asks_non_tx = any(
                    w in ql for w in ("survey", "questionnaire", "registry", "community engagement", "observational", "biobank", "quality of life", "adherence")
                )
                if intent["wants_trials"] and not asks_non_tx and not intent["nct_ids"]:
                    if any(w in title_l for w in ("community engagement", "questionnaire", "survey", "biobank", "specimen repository", "focus group")):
                        score *= 0.30

                # When user says generic "lung cancer" without specifying small-cell, avoid skewing 4:1 to SCLC (~15% of lung cancers)
                if "Lung" in intent["cancer_types"] and not any(w in ql for w in ("small cell", "small-cell", "sclc")):
                    is_sclc = bool(re.search(r"\bsmall[- ]cell\b|\bsclc\b", title_l)) and not bool(re.search(r"\bnon[- ]small[- ]cell\b|\bnsclc\b", title_l))
                    is_nsclc = bool(re.search(r"\bnon[- ]small[- ]cell\b|\bnsclc\b", title_l))
                    if is_nsclc:
                        score *= 1.18
                    elif is_sclc:
                        score *= 0.78

            # Normalize to readable 0..1 scale relative to top RRF (~0.045)
            meta = json.loads(r["metadata_json"] or "{}")
            reranked.append(
                (
                    score,
                    {
                        "chunk_id": r["chunk_id"],
                        "source_type": st,
                        "source_id": r["source_id"],
                        "section": r["section"] or "",
                        "title": r["title"] or "",
                        "text": r["text"],
                        "status": r["status"] or "",
                        "has_de_site": bool(r["has_de_site"]),
                        "cancer_categories": json.loads(r["cancer_categories"] or "[]"),
                        "biomarkers": json.loads(r["biomarkers"] or "[]"),
                        "metadata": meta,
                        "raw_score": score,
                    },
                )
            )

        reranked.sort(key=lambda x: -x[0])

        # Diversity deduplication: avoid returning 5 chunks from the same NCT ID or drug
        final: list[dict[str, Any]] = []
        seen_source_counts: dict[str, int] = {}
        max_score = reranked[0][0] if reranked else 1.0

        for sc, item in reranked:
            key = f"{item['source_type']}:{item['source_id']}"
            limit_per_source = 2 if item["source_type"] == "fda_drug" else 1
            if seen_source_counts.get(key, 0) >= limit_per_source:
                continue
            seen_source_counts[key] = seen_source_counts.get(key, 0) + 1
            item["score"] = round(min(0.99, sc / max_score), 3) if max_score > 0 else 0.0
            final.append(item)
            if len(final) >= top_k:
                break

        return {
            "results": final,
            "intent": intent,
            "expanded_query": expanded_query if added_syns else None,
            "retrieval_time_ms": round((time.perf_counter() - t0) * 1000, 1),
        }


retriever = HybridRetriever()
