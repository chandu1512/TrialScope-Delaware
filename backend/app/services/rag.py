"""
Grounded RAG Generation & Post-Generation Citation Verification Service.

Free-tier LLM fallback chain:
1. Groq (Llama 3.3 70B — blazing fast free tier) if GROQ_API_KEY is set
2. Google Gemini (gemini-2.5-flash — free tier) if GEMINI_API_KEY is set
3. Grounded Extractive Synthesis (zero API key required — guarantees the live demo
   and CI tests always produce accurate, verified, citation-backed answers!)
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Generator, Optional

import httpx

from app.config import settings
from app.models.schemas import (
    AskRequest,
    AskResponse,
    GroundingReport,
    SourceCitation,
    TrialSummaryCard,
)
from app.services.db import fetch_trial_cards
from app.services.retriever import retriever

CITE_NCT_RE = re.compile(r"\bNCT\d{8}\b", re.I)
CITE_PMID_RE = re.compile(r"PMID[:\s]*(\d{6,9})", re.I)
CITE_FDA_RE = re.compile(r"\[FDA:\s*([a-zA-Z0-9 _-]+?)\]", re.I)
CITE_DE_RE = re.compile(r"\[DE-SCP:([^\]]+)\]", re.I)

SYSTEM_PROMPT = """You are TrialScope Delaware, a warm, helpful clinical trial guide who talks like a caring, knowledgeable person — NOT a database printout.

HOW TO TALK:
- Write naturally in plain, everyday English like a real chat assistant (friendly, calm, clear, and easy to read).
- If someone shares a diagnosis or sounds overwhelmed (for example, "I have liver cancer and don't know where to go"), start with a brief, genuine empathetic line and answer their actual question FIRST before listing any trials.
- Be concise and easy to scan: usually 1–2 short conversational paragraphs plus 2–4 short plain-English bullets when listing trials or clinics. Never write giant essays, Markdown tables, or HTML tags like <br>.
- Translate medical jargon into normal words: say "immunotherapy", "targeted therapy", or "chemo" instead of dumping raw trial-drug strings alone, and skip technical codes like "ECOG 0-1", "Child-Pugh A", or "PK" unless the user specifically asks about eligibility details.
- When the user asks "where to go" or "which clinics are open", name the real Delaware cancer centers from [DE-CENTERS] first (such as Helen F. Graham Cancer Center in Newark, Bayhealth Cancer Institute in Dover, or Beebe Medical Center in Lewes), then mention the most relevant open trials nearby (prefer closest recruiting sites over distant ones).
- End with one short, natural follow-up question when helpful (e.g., asking for their ZIP code or stage to narrow options down).
- Skip robotic headings like "How to take the next step", "Important note", or "Bottom line".

GROUNDING RULES:
1. Use ONLY the provided retrieved context. Never invent NCT IDs, statistics, doctor names, phone numbers, or eligibility rules.
2. Cite each source inline ONCE using standard square brackets from the context: [NCT01234567], [PMID:12345678], [FDA:pembrolizumab], [DE-SCP:Site:metric], or [DE-CENTERS]. NEVER repeat an ID at the end of a bullet and NEVER use 【...】 brackets.
3. Never diagnose, prescribe, or guarantee eligibility.
4. COST & FINANCIAL QUESTIONS: Never say a trial, drug, or study visit is "free", "at no charge", "no cost", or "covered" unless the retrieved context literally states those words about billing/cost (do NOT confuse "cancer-free" or "progression-free" with cost). If asked about cost or having no money, explain kindly that these records don't confirm coverage or out-of-pocket costs and suggest asking the study coordinator whether study drugs are supplied and about financial assistance.
5. EXACT SITES, DISTANCES & HONEST STATUS: Copy hospital/site names verbatim from the "Nearest site" / "Other sites" lines in the context. If a site says "(Not yet recruiting)", do NOT call it "recruiting" — say honestly that it is not open yet there. ONLY state a mileage if it appears verbatim next to that exact site; never estimate or guess distances for other cities."""

# Phrases that could indicate ungrounded "free trial" claims (excluding survival terms)
_UNGROUNDED_COST_CLAIM_RE = re.compile(
    r"([^.\n]*\b(?:at no charge|no charge to|provided free|free of charge|at no cost|"
    r"no cost to participants?|zero cost|no out[- ]of[- ]pocket(?:\s+cost)?|"
    r"treatment and study visits are provided at no charge|treatment is free|"
    r"study visits are free|completely free|free treatment|covered by the trial|"
    r"patients? do not pay|won't have to pay|will not have to pay)\b[^.\n]*\.?)",
    re.I,
)
_CONTEXT_COST_CONFIRM_RE = re.compile(
    r"\b(?:at no charge|free of charge|no cost to|provided free|without charge|"
    r"financial assistance|reimburs\w*|out-of-pocket|cost of (?:the )?(?:study|drug|treatment)|"
    r"no fee|paid for by the sponsor)\b",
    re.I,
)
_FOLLOWUP_REF_WORDS = (
    "they", "them", "their", "those", "these", "that", "it", "its", "ones",
    "location", "locations", "where", "site", "sites", "hospital", "center",
    "treatment", "treatments", "drug", "drugs", "therapy", "how many",
    "cost", "free", "money", "charge", "pay", "afford", "financial",
    "eligible", "eligibility", "qualify", "detail", "details", "phase",
    "status", "closer", "nearer", "other", "others", "more", "else", "also",
    "summary", "list",
)


def _source_url(st: str, sid: str, meta: dict[str, Any]) -> str:
    if st == "clinical_trial":
        return f"https://clinicaltrials.gov/study/{sid}"
    if st == "pubmed":
        return meta.get("pubmed_url") or f"https://pubmed.ncbi.nlm.nih.gov/{sid}/"
    if st == "fda_drug":
        return meta.get("source_url") or "https://open.fda.gov/"
    return meta.get("source_url") or "https://statecancerprofiles.cancer.gov/"


def _source_label(st: str, sid: str) -> str:
    if st == "clinical_trial":
        return f"[{sid}]"
    if st == "pubmed":
        return f"[PMID:{sid}]"
    if st == "fda_drug":
        return f"[FDA:{sid}]"
    return f"[{sid}]"


def _build_context_and_sources(
    results: list[dict[str, Any]],
    card_map: Optional[dict[str, dict[str, Any]]] = None,
) -> tuple[str, list[SourceCitation], set[str], dict[str, str]]:
    context_parts: list[str] = []
    sources: list[SourceCitation] = []
    allowed_ids: set[str] = set()
    alias_to_canonical: dict[str, str] = {}

    for r in results:
        st = r["source_type"]
        sid = r["source_id"]
        label = _source_label(st, sid)
        meta = r.get("metadata", {})
        canon = sid.upper()
        allowed_ids.add(canon)
        alias_to_canonical[canon] = canon
        if st == "fda_drug":
            bn = (meta.get("brand_name") or "").upper().strip()
            if bn:
                allowed_ids.add(bn)
                alias_to_canonical[bn] = canon
        sources.append(
            SourceCitation(
                type="trial" if st == "clinical_trial" else ("pubmed" if st == "pubmed" else ("fda" if st == "fda_drug" else "epidemiology")),
                id=sid,
                label=label,
                title=r["title"],
                section=r.get("section", ""),
                score=r.get("score", 0.0),
                url=_source_url(st, sid, meta),
                status=r.get("status"),
                has_de_site=r.get("has_de_site", False),
            )
        )
        header = f"{label} ({r['title']})"
        if st == "clinical_trial" and card_map and sid in card_map:
            card = card_map[sid]
            top_sites = card.get("top_sites") or ([card["nearest_site"]] if card.get("nearest_site") else [])
            nearest = top_sites[0] if top_sites else "Not listed"
            dist_note = f" ({card['distance_miles']} mi)" if card.get("distance_miles") is not None else ""
            others = "; ".join(top_sites[1:]) if len(top_sites) > 1 else ""
            upd_str = card.get("last_updated") or "unknown"
            live_tag = f"Checked live at {card['checked_live_at']}" if card.get("checked_live") and card.get("checked_live_at") else "Snapshot (not checked live)"
            header += (
                f"\nStatus: {card.get('status', 'UNKNOWN')} | Phase: {card.get('phase', 'N/A')} | Updated: {upd_str} | {live_tag}"
                f"\nNearest site (exact): {nearest}{dist_note}"
            )
            if card.get("de_site_status"):
                header += f"\nDelaware site status: {card['de_site_status']}"
            if card.get("why_stopped"):
                header += f"\nWhy stopped: {card['why_stopped'][:200]}"
            contacts = card.get("central_contacts") or []
            if contacts:
                c0 = contacts[0]
                c_parts = [p for p in [c0.get("name"), c0.get("phone"), c0.get("email")] if p]
                if c_parts:
                    header += f"\nCentral contact: {' · '.join(c_parts)}"
            if others:
                header += f"\nOther sites (distance not calculated): {others}"
        context_parts.append(f"{header}\n{r['text'][:1600]}")

    return "\n\n---\n\n".join(context_parts), sources, allowed_ids, alias_to_canonical


def _verify_citations(
    answer: str,
    sources: list[SourceCitation],
    allowed_ids: set[str],
    alias_to_canonical: Optional[dict[str, str]] = None,
) -> tuple[list[str], list[str], list[str], float]:
    cited: list[str] = []
    for m in CITE_NCT_RE.findall(answer):
        cited.append(m.upper())
    for m in CITE_PMID_RE.findall(answer):
        cited.append(m)
    for m in CITE_FDA_RE.findall(answer):
        cited.append(m.strip().upper())
    for m in CITE_DE_RE.findall(answer):
        cited.append(f"DE-SCP:{m.strip()}".upper())
    if "[DE-CENTERS]" in answer.upper():
        cited.append("DE-CENTERS")

    # Deduplicate preserving order
    unique_cited = list(dict.fromkeys(cited))
    verified = [cid for cid in unique_cited if cid in allowed_ids]
    unverified = [cid for cid in unique_cited if cid not in allowed_ids]
    precision = round(len(verified) / len(unique_cited), 3) if unique_cited else 1.0

    canon_map = alias_to_canonical or {}
    verified_canon = {canon_map.get(cid, cid) for cid in verified}
    for s in sources:
        if s.id.upper() in verified_canon:
            s.verified_in_answer = True

    return unique_cited, verified, unverified, precision


def _sanitize_cost_claims(answer: str, context: str) -> tuple[str, bool]:
    """Guardrail: strip ungrounded 'free / no charge' claims not supported by retrieved text."""
    if _CONTEXT_COST_CONFIRM_RE.search(context):
        return answer, False
    if not _UNGROUNDED_COST_CLAIM_RE.search(answer):
        return answer, False

    cleaned = _UNGROUNDED_COST_CLAIM_RE.sub("", answer)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    note = (
        "\n\n*Cost note:* The retrieved trial records do not state whether study drugs or visits are free "
        "or covered. Ask the site's study coordinator about sponsor-supplied therapy, routine-care billing, "
        "and financial assistance programs."
    )
    return (cleaned + note).strip(), True


_MILEAGE_RE = re.compile(r"\s*\((?:about|approx\.?|roughly|~|≈)?\s*(\d+(?:\.\d+)?)\s*(?:mi|miles?)(?:\s+away|\s+from[^)]*)?\)|\b(?:about|approx\.?|roughly|~|≈)\s*(\d+(?:\.\d+)?)\s*(?:mi|miles?)\b", re.I)


def _verify_distances(answer: str, card_map: dict[str, dict[str, Any]]) -> tuple[str, bool]:
    """Guardrail: remove hallucinated/mismatched mileage claims not within ±1.2 mi of computed DB distances."""
    valid_miles: list[float] = []
    for c in card_map.values():
        dm = c.get("distance_miles")
        if dm is not None:
            valid_miles.append(float(dm))

    flagged = False

    def _check(m: re.Match[str]) -> str:
        nonlocal flagged
        raw = m.group(1) or m.group(2)
        try:
            val = float(raw)
        except ValueError:
            return m.group(0)
        if valid_miles and any(abs(val - vm) <= 1.2 for vm in valid_miles):
            return m.group(0)
        flagged = True
        return ""

    cleaned = _MILEAGE_RE.sub(_check, answer)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip(), flagged


def _extractive_fallback(
    question: str,
    results: list[dict[str, Any]],
    card_map: Optional[dict[str, dict[str, Any]]] = None,
) -> str:
    """Zero-API-key grounded synthesizer that formats real retrieved evidence cleanly."""
    if not results:
        return (
            "I couldn't find matching records for that specific query in the current Delaware oncology corpus. "
            "Try broadening your filters (for example, unchecking 'Delaware only' to include nearby PA, MD, and NJ centers), "
            "or ask your oncologist to check ClinicalTrials.gov directly."
        )

    trials = [r for r in results if r["source_type"] == "clinical_trial"]
    pubmed = [r for r in results if r["source_type"] == "pubmed"]
    fda = [r for r in results if r["source_type"] == "fda_drug"]
    epi = [r for r in results if r["source_type"] == "de_epidemiology"]

    parts: list[str] = []
    parts.append(
        f"Here is what I found across **TrialScope Delaware's verified database** for *\"{question}\"*:"
    )

    if trials:
        parts.append("\n### Relevant Clinical Trials")
        for r in trials[:4]:
            meta = r.get("metadata", {})
            de_badge = " · **Delaware site**" if r.get("has_de_site") else ""
            status_str = r.get("status", "UNKNOWN").replace("_", " ").title()
            phase_str = meta.get("phase", "N/A")
            site_note = ""
            if card_map and r["source_id"] in card_map and card_map[r["source_id"]].get("nearest_site"):
                site_note = f" — {card_map[r['source_id']]['nearest_site']}"
            bms = f" · Biomarkers: {', '.join(r['biomarkers'][:4])}" if r.get("biomarkers") else ""
            excerpt = r["text"].replace("\n", " ").strip()
            if len(excerpt) > 260:
                excerpt = excerpt[:260].rsplit(" ", 1)[0] + "..."
            parts.append(f"- **[{r['source_id']}] {meta.get('title', r['title'])}** ({status_str}, {phase_str}{de_badge}{bms}){site_note}\n  {excerpt}")

    if fda:
        parts.append("\n### FDA Drug Label & Safety Information")
        for r in fda[:3]:
            excerpt = r["text"].replace("\n", " ").strip()
            if len(excerpt) > 300:
                excerpt = excerpt[:300].rsplit(" ", 1)[0] + "..."
            parts.append(f"- **[FDA:{r['source_id']}] {r['title']}**: {excerpt}")

    if epi:
        parts.append("\n### Delaware Public Health Statistics (NCI/CDC)")
        for r in epi[:2]:
            lines = r["text"].splitlines()[:7]
            parts.append(f"**[{r['source_id']}] {r['title']}**\n" + "\n".join(lines[1:]))

    if pubmed:
        parts.append("\n### Supporting Peer-Reviewed Research")
        for r in pubmed[:3]:
            meta = r.get("metadata", {})
            excerpt = r["text"].replace("\n", " ").strip()
            if len(excerpt) > 240:
                excerpt = excerpt[:240].rsplit(" ", 1)[0] + "..."
            parts.append(f"- **[PMID:{r['source_id']}] {r['title']}** *({meta.get('journal', '')} {meta.get('publication_date', '')})*\n  {excerpt}")

    return "\n\n".join(parts)


def _is_followup_query(question: str) -> bool:
    """Return True when a question references the prior turn (short OR voice follow-up)."""
    from app.services.retriever import detect_cancer_types, detect_query_intent

    ql = question.strip().lower()
    words = ql.split()
    intent = detect_query_intent(question)

    # Explicit new topic anchor -> do NOT carry over prior turn
    if intent["nct_ids"] or intent["wants_drug"] or intent["wants_epi"]:
        return False
    if detect_cancer_types(question):
        return False

    if ql.startswith(("and ", "what about ", "how about ", "any other", "tell me more")):
        return True
    if any(re.search(rf"\b{re.escape(m)}\b", ql) for m in _FOLLOWUP_REF_WORDS):
        return True
    return len(words) <= 5


def _fetch_prior_trial_results(nct_ids: list[str], top_k: int = 6) -> list[dict[str, Any]]:
    """Load exact trials cited in the previous assistant turn so follow-ups stay 100% locked on them."""
    from app.services.db import get_conn

    unique_ids = list(dict.fromkeys([n.upper() for n in nct_ids]))[:top_k]
    if not unique_ids:
        return []
    conn = get_conn()
    ph = ",".join("?" for _ in unique_ids)
    rows = conn.execute(
        f"SELECT * FROM chunks WHERE source_type='clinical_trial' AND source_id IN ({ph})",
        unique_ids,
    ).fetchall()
    by_nct: dict[str, dict[str, Any]] = {}
    for r in rows:
        sid = r["source_id"]
        entry = by_nct.get(sid)
        if not entry:
            by_nct[sid] = {
                "chunk_id": r["chunk_id"],
                "source_type": "clinical_trial",
                "source_id": sid,
                "section": r["section"] or "overview",
                "title": r["title"] or "",
                "text": r["text"] or "",
                "status": r["status"] or "",
                "has_de_site": bool(r["has_de_site"]),
                "cancer_categories": json.loads(r["cancer_categories"] or "[]"),
                "biomarkers": json.loads(r["biomarkers"] or "[]"),
                "metadata": json.loads(r["metadata_json"] or "{}"),
                "score": 0.99,
            }
        else:
            # Combine overview + locations_outcomes so follow-up questions about treatment/location have both
            if r["section"] in ("overview", "locations_outcomes") and r["text"]:
                entry["text"] = f"{entry['text']}\n\n{r['text']}"
    return [by_nct[nid] for nid in unique_ids if nid in by_nct]


def _call_groq(messages: list[dict[str, str]]) -> tuple[str, str]:
    from groq import Groq

    client = Groq(api_key=settings.GROQ_API_KEY)
    candidates = list(dict.fromkeys([
        settings.GROQ_MODEL,
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
    ]))
    last_exc: Exception | None = None
    for model_id in candidates:
        try:
            resp = client.chat.completions.create(
                model=model_id,
                messages=messages,
                max_tokens=1600,
                temperature=0.2,
            )
            content = resp.choices[0].message.content or ""
            if content.strip():
                return content, model_id
        except Exception as exc:
            last_exc = exc
            print(f"[TrialScope LLM] Groq model '{model_id}' failed ({type(exc).__name__}): {exc}", flush=True)
    raise last_exc or RuntimeError("All Groq models returned empty content")


def _call_gemini(system: str, user_content: str) -> str:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY}"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user_content}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1600},
    }
    resp = httpx.post(url, json=payload, timeout=30.0)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _generate_answer(
    question: str,
    context: str,
    results: list[dict[str, Any]],
    history: list[dict[str, str]],
    card_map: Optional[dict[str, dict[str, Any]]] = None,
) -> tuple[str, str, str, str]:
    user_prompt = f"RETRIEVED CONTEXT:\n{context}\n\nUSER QUESTION: {question}"
    errors: list[str] = []

    if settings.GROQ_API_KEY:
        try:
            msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
            for h in history[-4:]:
                msgs.append({"role": h["role"], "content": h["content"][:800]})
            msgs.append({"role": "user", "content": user_prompt})
            text, used_model = _call_groq(msgs)
            return text, "groq", used_model, ""
        except Exception as exc:
            err_type = type(exc).__name__
            errors.append(f"groq:{err_type}")
            print(f"[TrialScope LLM] Groq call failed ({err_type}): {exc}", flush=True)

    if settings.GEMINI_API_KEY:
        try:
            hist_prefix = ""
            if history:
                hist_prefix = "CONVERSATION SO FAR:\n" + "\n".join(
                    f"{h['role'].upper()}: {h['content'][:400]}" for h in history[-4:]
                ) + "\n\n"
            return _call_gemini(SYSTEM_PROMPT, hist_prefix + user_prompt), "gemini", settings.GEMINI_MODEL, ""
        except Exception as exc:
            err_type = type(exc).__name__
            errors.append(f"gemini:{err_type}")
            print(f"[TrialScope LLM] Gemini call failed ({err_type}): {exc}", flush=True)

    note = f"Fallback used ({', '.join(errors)})." if errors else "No LLM key configured on server."
    return _extractive_fallback(question, results, card_map=card_map), "extractive_fallback", "fts5-grounded-summary", note


def answer_question(req: AskRequest) -> AskResponse:
    t0 = time.perf_counter()

    zip_code = req.filters.zip_code if req.filters else None
    retrieval_query = req.question
    followup_active = bool(req.history and _is_followup_query(req.question))
    ql = req.question.lower()

    results: list[dict[str, Any]] = []
    retrieval_ms = 0.0
    expanded_query: Optional[str] = None

    if followup_active:
        last_assistant = next((m.content for m in reversed(req.history) if m.role == "assistant"), "")
        prior_ncts = list(dict.fromkeys(m.upper() for m in CITE_NCT_RE.findall(last_assistant)))
        asks_about_prior_trials = bool(prior_ncts) and any(
            p in ql
            for p in (
                "they", "them", "those", "these", "location", "where", "site",
                "treatment", "drug", "how many", "cost", "free", "charge",
                "eligible", "qualify", "detail", "phase", "status", "summary",
            )
        ) and not any(p in ql for p in ("other", "others", "more option", "different", "another"))

        if asks_about_prior_trials:
            t_r = time.perf_counter()
            results = _fetch_prior_trial_results(prior_ncts, top_k=min(req.top_k, 6))
            retrieval_ms = round((time.perf_counter() - t_r) * 1000, 1)
            expanded_query = f"Follow-up on {', '.join(prior_ncts[:6])}"
        else:
            from app.services.retriever import extract_clinical_entities

            # Walk back across recent user turns so Turn 3 never drops Turn 1's cancer type or stage
            prior_cancer_terms: list[str] = []
            prior_stage: Optional[str] = None
            prior_biomarkers: list[str] = []
            last_user = ""
            for m in reversed(req.history):
                if m.role != "user":
                    continue
                if not last_user:
                    last_user = m.content
                ent = extract_clinical_entities(m.content)
                if ent["cancer_types"] and not prior_cancer_terms:
                    prior_cancer_terms = ent["cancer_types"]
                if ent["stage"] and not prior_stage:
                    prior_stage = ent["stage"]
                if ent["biomarkers"] and not prior_biomarkers:
                    prior_biomarkers = ent["biomarkers"]
            carry_parts = []
            if prior_cancer_terms:
                carry_parts.append(" ".join(f"{c.lower()} cancer" for c in prior_cancer_terms))
            if prior_biomarkers:
                carry_parts.append(" ".join(prior_biomarkers))
            if prior_stage:
                carry_parts.append(prior_stage)
            if carry_parts:
                retrieval_query = f"{' '.join(carry_parts)} {req.question}"
            elif last_user:
                retrieval_query = f"{last_user} {req.question}"

    if not results:
        search_out = retriever.search(retrieval_query, top_k=req.top_k, filters=req.filters)
        results = search_out["results"]
        retrieval_ms = search_out["retrieval_time_ms"]
        expanded_query = search_out.get("expanded_query")

    from app.services.db import get_freshness_info
    from app.services.live_ctgov import (
        CLOSED_STATUSES,
        apply_live_overlay_to_card,
        fetch_live_batch,
        format_live_note,
        live_record_to_card,
        search_live_missing_recruiting,
    )
    from app.services.retriever import extract_clinical_entities as _extract_ent_pre

    fresh = get_freshness_info()
    snapshot_date = fresh["newest_trial_update"]
    de_only_flag = bool(req.filters.de_only) if req.filters else False
    q_ent = _extract_ent_pre(retrieval_query)
    wants_historical = bool(re.search(r"\bNCT\d{8}\b", req.question, re.I)) or any(
        w in ql for w in ("completed", "past trial", "closed", "terminated", "withdrawn", "previous", "history", "results of")
    )
    wants_open_trials = (not wants_historical) and any(
        r["source_type"] == "clinical_trial" for r in results
    )

    # Pre-fetch standardized trial cards
    retrieved_trial_ids = [r["source_id"] for r in results if r["source_type"] == "clinical_trial"]
    score_map = {r["source_id"]: r["score"] for r in results if r["source_type"] == "clinical_trial"}
    raw_retrieved_cards = fetch_trial_cards(retrieved_trial_ids, zip_code=zip_code, scores=score_map)
    card_map = {c["nct_id"]: c for c in raw_retrieved_cards}

    # Live batch check via ONE filter.ids call (15-min cache, 3s timeout)
    checked_live = False
    checked_live_at: Optional[str] = None
    live_records: dict[str, dict[str, Any]] = {}
    dropped_closed = 0

    if retrieved_trial_ids:
        live_res = fetch_live_batch(retrieved_trial_ids)
        if live_res["ok"]:
            checked_live = True
            checked_live_at = live_res["checked_live_at"]
            live_records = live_res["records"]

            live_filtered_results: list[dict[str, Any]] = []
            for r in results:
                if r["source_type"] != "clinical_trial":
                    live_filtered_results.append(r)
                    continue
                nid = r["source_id"]
                rec = live_records.get(nid)
                if rec:
                    if nid in card_map:
                        card_map[nid] = apply_live_overlay_to_card(
                            card_map[nid], rec, zip_code=zip_code, de_only=de_only_flag
                        )
                    live_st = (rec.get("overall_status") or "").upper()
                    r = dict(r)
                    r["status"] = live_st or r.get("status")
                    if not rec.get("not_found"):
                        r["has_de_site"] = bool(rec.get("has_de_site"))
                        if r.get("section") == "eligibility" and rec.get("eligibility_raw"):
                            r["text"] = rec["eligibility_raw"][:2000]
                    if wants_open_trials and live_st in CLOSED_STATUSES:
                        dropped_closed += 1
                        card_map.pop(nid, None)
                        continue
                live_filtered_results.append(r)
            results = live_filtered_results

    # Privacy-safe live search for newly posted recruiting trials missing from DB
    if wants_open_trials and q_ent["cancer_types"] and checked_live:
        disc = search_live_missing_recruiting(
            cancer_types=q_ent["cancer_types"],
            biomarkers=q_ent["biomarkers"],
            state="Delaware",
            exclude_ids=set(card_map.keys()) | set(retrieved_trial_ids),
            limit=3,
        )
        if disc["ok"] and disc["items"]:
            for rec in disc["items"]:
                nid = rec["nct_id"]
                card = live_record_to_card(rec, zip_code=zip_code, score=0.92, de_only=de_only_flag)
                card_map[nid] = card
                results.insert(0, {
                    "chunk_id": f"live_{nid}",
                    "source_type": "clinical_trial",
                    "source_id": nid,
                    "section": "live_overview",
                    "title": rec["title"],
                    "text": (
                        f"Trial (newly posted, fetched live): {rec['title']} ({nid}). "
                        f"Status: {rec['overall_status']}. Phase: {rec.get('phase', 'N/A')}. "
                        f"Summary: {(rec.get('summary') or '')[:700]}"
                    ),
                    "status": rec["overall_status"],
                    "has_de_site": bool(rec.get("has_de_site")),
                    "cancer_categories": q_ent["cancer_types"],
                    "biomarkers": q_ent["biomarkers"],
                    "metadata": {"title": rec["title"], "phase": rec.get("phase", "N/A")},
                    "score": 0.92,
                })

    live_status_note = format_live_note(checked_live, checked_live_at, snapshot_date)
    context, sources, allowed_ids, alias_to_canonical = _build_context_and_sources(results, card_map=card_map)

    hist_dicts = [{"role": m.role, "content": m.content} for m in req.history]
    answer_text, provider, model, llm_note = _generate_answer(
        req.question, context, results, hist_dicts, card_map=card_map
    )
    answer_text = re.sub(r"\s*<br\s*/?>\s*", " · ", answer_text, flags=re.I).strip()
    # Normalize/strip duplicate lenticular citation brackets (e.g. 【NCT05929768】) emitted by some models
    answer_text = re.sub(r"\s*【[^】]+】", "", answer_text).strip()
    answer_text, cost_sanitized = _sanitize_cost_claims(answer_text, context)
    answer_text, dist_sanitized = _verify_distances(answer_text, card_map)

    # Proactive factual cost caveat if patient asked about cost/no money and record lacks billing details
    from app.services.retriever import extract_clinical_entities as _extract_ent
    if (
        _extract_ent(req.question)["wants_cost"]
        and not _CONTEXT_COST_CONFIRM_RE.search(context)
        and "coordinator" not in answer_text.lower()
        and "cost note:" not in answer_text.lower()
    ):
        answer_text = (
            answer_text
            + "\n\n*Cost note:* These trial records do not confirm whether treatment or visits are free "
            "or covered. Ask the site's study coordinator about sponsor-supplied drugs and financial assistance."
        )

    cited, verified, unverified, precision = _verify_citations(
        answer_text, sources, allowed_ids, alias_to_canonical=alias_to_canonical
    )
    # Include DE-CENTERS source chip when retrieved and the answer names Delaware cancer centers from it
    if (
        "DE-CENTERS" in allowed_ids
        and "DE-CENTERS" not in verified
        and any(h in answer_text.lower() for h in ("helen f. graham", "helen f graham", "bayhealth cancer", "beebe medical center"))
    ):
        if "DE-CENTERS" not in cited:
            cited.append("DE-CENTERS")
        verified.append("DE-CENTERS")
        for s in sources:
            if s.id.upper() == "DE-CENTERS":
                s.verified_in_answer = True

    safety_note = (
        f"Verified {len(verified)}/{len(cited)} cited source IDs against retrieved context."
        if cited
        else "Grounded synthesis from retrieved sources."
    )
    if dropped_closed > 0:
        safety_note += f" Dropped {dropped_closed} newly closed trial(s) after live check."
    if unverified:
        safety_note += f" Warning: {len(unverified)} unverified ID(s) flagged."
    if cost_sanitized:
        safety_note += " Removed unverified free/no-cost claim not present in trial record."
    if dist_sanitized:
        safety_note += " Removed unverified distance estimate not matching computed site mileage."
    if llm_note:
        safety_note += f" {llm_note}"

    # SINGLE SOURCE OF TRUTH: drive citations and right-rail trial cards from the verified cited IDs in the answer
    verified_canon_order: list[str] = []
    for cid in verified:
        canon = alias_to_canonical.get(cid, cid)
        if canon not in verified_canon_order:
            verified_canon_order.append(canon)

    if verified_canon_order:
        source_by_canon = {s.id.upper(): s for s in sources}
        aligned_sources = [source_by_canon[cid] for cid in verified_canon_order if cid in source_by_canon]
        cited_ncts = [cid for cid in verified_canon_order if cid.startswith("NCT")]
        if cited_ncts:
            trial_cards = [TrialSummaryCard(**card_map[nid]) for nid in cited_ncts if nid in card_map]
        else:
            # Answer cited only non-trial sources (e.g. FDA or DE epi) -> keep right rail clean
            trial_cards = []
    else:
        aligned_sources = sources
        trial_cards = [TrialSummaryCard(**c) for c in card_map.values()]

    return AskResponse(
        answer=answer_text,
        sources=aligned_sources,
        trial_cards=trial_cards,
        grounding=GroundingReport(
            provider=provider,
            model=model,
            cited_ids=cited,
            verified_ids=verified,
            unverified_ids=unverified,
            citation_precision=precision,
            safety_note=safety_note,
            checked_live=checked_live,
            checked_live_at=checked_live_at,
            live_status_note=live_status_note,
            snapshot_date=snapshot_date,
        ),
        retrieval_time_ms=retrieval_ms,
        total_time_s=round(time.perf_counter() - t0, 2),
        query_expanded=expanded_query,
    )


def stream_answer(req: AskRequest) -> Generator[str, None, None]:
    """SSE event generator for smooth streaming UX in the React frontend."""
    resp = answer_question(req)
    # Emit metadata/sources/trial cards first so the UI populates instantaneously
    meta_payload = {
        "sources": [s.model_dump() for s in resp.sources],
        "trial_cards": [c.model_dump() for c in resp.trial_cards],
        "retrieval_time_ms": resp.retrieval_time_ms,
        "query_expanded": resp.query_expanded,
    }
    yield f"event: meta\ndata: {json.dumps(meta_payload)}\n\n"

    # Stream answer in smooth word chunks
    words = resp.answer.split(" ")
    step = 6
    for i in range(0, len(words), step):
        chunk = (" " if i > 0 else "") + " ".join(words[i : i + step])
        yield f"event: token\ndata: {json.dumps({'text': chunk})}\n\n"

    done_payload = {
        "grounding": resp.grounding.model_dump(),
        "total_time_s": resp.total_time_s,
        "disclaimer": resp.disclaimer,
    }
    yield f"event: done\ndata: {json.dumps(done_payload)}\n\n"
