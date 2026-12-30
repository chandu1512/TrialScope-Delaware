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

SYSTEM_PROMPT = """You are TrialScope Delaware, a plain-English clinical trial navigator for Delaware patients and clinicians.

RESPONSE STYLE (IMPORTANT — keep it short and easy to scan):
- Give a direct, pinpointed answer in roughly 3–6 concise lines (or 3–5 tight bullet points). Do NOT write long essays or walls of text.
- Match the length to the question. Skip generic filler headings like "How to take the next step", "Important note", "Bottom line", or "What you can do next" — the app already shows a disclaimer.
- Do NOT use Markdown tables and NEVER output HTML tags like <br>.
- For clinical trial questions, use one crisp bullet per matching trial (top 3–5 only) with only the facts a patient needs:
  - **[NCT01234567]** — What it tests in plain English (Phase, Status) — exact site/hospital & city. Mention a key eligibility note if listed.
- For statistics, drug safety, or general questions, answer in 3–5 tight lines citing the exact numbers or main side effects, and state plainly in one sentence if the retrieved data does not cover a cause.

GROUNDING RULES:
1. Use ONLY the provided retrieved context. Never invent NCT IDs, statistics, doctor names, phone numbers, or eligibility rules.
2. Cite sources inline with the exact bracket IDs from the context: [NCT01234567], [PMID:12345678], [FDA:pembrolizumab], [DE-SCP:Site:metric], or [DE-CENTERS].
3. Never diagnose, prescribe, or guarantee eligibility."""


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
) -> tuple[str, list[SourceCitation], set[str]]:
    context_parts: list[str] = []
    sources: list[SourceCitation] = []
    allowed_ids: set[str] = set()

    for r in results:
        st = r["source_type"]
        sid = r["source_id"]
        label = _source_label(st, sid)
        meta = r.get("metadata", {})
        allowed_ids.add(sid.upper())
        if st == "fda_drug":
            allowed_ids.add(meta.get("brand_name", "").upper())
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
        context_parts.append(f"{label} ({r['title']})\n{r['text'][:1600]}")

    return "\n\n---\n\n".join(context_parts), sources, allowed_ids


def _verify_citations(
    answer: str, sources: list[SourceCitation], allowed_ids: set[str]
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

    verified_set = set(verified)
    for s in sources:
        if s.id.upper() in verified_set:
            s.verified_in_answer = True

    return unique_cited, verified, unverified, precision


def _extractive_fallback(question: str, results: list[dict[str, Any]]) -> str:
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
            bms = f" · Biomarkers: {', '.join(r['biomarkers'][:4])}" if r.get("biomarkers") else ""
            excerpt = r["text"].replace("\n", " ").strip()
            if len(excerpt) > 300:
                excerpt = excerpt[:300].rsplit(" ", 1)[0] + "..."
            parts.append(f"- **[{r['source_id']}] {meta.get('title', r['title'])}** ({status_str}, {phase_str}{de_badge}{bms})\n  {excerpt}")

    if fda:
        parts.append("\n### FDA Drug Label & Safety Information")
        for r in fda[:3]:
            meta = r.get("metadata", {})
            excerpt = r["text"].replace("\n", " ").strip()
            if len(excerpt) > 340:
                excerpt = excerpt[:340].rsplit(" ", 1)[0] + "..."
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
            if len(excerpt) > 260:
                excerpt = excerpt[:260].rsplit(" ", 1)[0] + "..."
            parts.append(f"- **[PMID:{r['source_id']}] {r['title']}** *({meta.get('journal', '')} {meta.get('publication_date', '')})*\n  {excerpt}")

    return "\n\n".join(parts)


def _is_followup_query(question: str) -> bool:
    """Return True only when a short question clearly references the prior turn."""
    ql = question.strip().lower()
    words = ql.split()
    if len(words) > 6:
        return False
    # Self-contained topic shifts should NOT inherit the prior question
    followup_markers = (
        "it", "they", "them", "those", "these", "that", "one", "ones",
        "else", "also", "more details", "tell me more", "what about",
        "how about", "and ", "any others", "other options", "closer",
    )
    if ql.startswith(("and ", "what about ", "how about ", "any other")):
        return True
    return any(f" {m} " in f" {ql} " for m in followup_markers) and len(words) <= 5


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
    question: str, context: str, results: list[dict[str, Any]], history: list[dict[str, str]]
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
    return _extractive_fallback(question, results), "extractive_fallback", "fts5-grounded-summary", note


def answer_question(req: AskRequest) -> AskResponse:
    t0 = time.perf_counter()

    # Only augment short, clearly elliptical follow-ups (avoids leaking prior topics)
    retrieval_query = req.question
    if req.history and _is_followup_query(req.question):
        last_user = next((m.content for m in reversed(req.history) if m.role == "user"), "")
        if last_user:
            retrieval_query = f"{last_user} {req.question}"

    search_out = retriever.search(retrieval_query, top_k=req.top_k, filters=req.filters)
    results = search_out["results"]
    context, sources, allowed_ids = _build_context_and_sources(results)

    hist_dicts = [{"role": m.role, "content": m.content} for m in req.history]
    answer_text, provider, model, llm_note = _generate_answer(req.question, context, results, hist_dicts)
    answer_text = re.sub(r"\s*<br\s*/?>\s*", " · ", answer_text, flags=re.I).strip()

    cited, verified, unverified, precision = _verify_citations(answer_text, sources, allowed_ids)
    safety_note = (
        f"Verified {len(verified)}/{len(cited)} cited source IDs against retrieved context."
        if cited
        else "Grounded synthesis from retrieved sources."
    )
    if unverified:
        safety_note += f" Warning: {len(unverified)} unverified ID(s) flagged."
    if llm_note:
        safety_note += f" {llm_note}"

    # Build rich Trial Summary Cards from retrieved trial results
    trial_ids = [r["source_id"] for r in results if r["source_type"] == "clinical_trial"]
    score_map = {r["source_id"]: r["score"] for r in results if r["source_type"] == "clinical_trial"}
    zip_code = req.filters.zip_code if req.filters else None
    raw_cards = fetch_trial_cards(trial_ids[:6], zip_code=zip_code, scores=score_map)
    trial_cards = [TrialSummaryCard(**c) for c in raw_cards]

    return AskResponse(
        answer=answer_text,
        sources=sources,
        trial_cards=trial_cards,
        grounding=GroundingReport(
            provider=provider,
            model=model,
            cited_ids=cited,
            verified_ids=verified,
            unverified_ids=unverified,
            citation_precision=precision,
            safety_note=safety_note,
        ),
        retrieval_time_ms=search_out["retrieval_time_ms"],
        total_time_s=round(time.perf_counter() - t0, 2),
        query_expanded=search_out.get("expanded_query"),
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
