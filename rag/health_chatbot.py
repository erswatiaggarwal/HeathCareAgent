"""
Health chatbot — Requirement 6.

Wraps the existing RAG pipeline (rag/retrieval_engine.py) with:
  - Patient context injection (profile + KPI evaluations + risk scores)
  - Emergency keyword detection (fires BEFORE the LLM call)
  - Richer system prompt (safety rules + patient data)

Design decisions:
  - generate_answer() from retrieval_engine is NOT reused directly — it uses a
    generic health system prompt. The chatbot needs a personalised system prompt
    that includes the patient's actual metric evaluations, so a new LLM call is
    made here with the enriched prompt.
  - search() from retrieval_engine IS reused unchanged — the retrieval pipeline
    (embedding → pgvector → BM25 → RRF) is correct as-is.
  - Emergency keywords are checked before any LLM call so the response is
    deterministic and cannot be softened by the model.
  - Chat history is stored in session_state only (not the DB) — adequate for a
    demo prototype. Schema migration for persistence can be added later.
  - Returns (answer, sources) so the UI can show a "Sources used" expander.
"""

from __future__ import annotations
import os

from openai import OpenAI

# search() is the full hybrid retrieval pipeline (embedding → pgvector → BM25 → RRF)
from rag.retrieval_engine import search, SearchResult
from clinician.emergency_gate import check_emergency


# ── Emergency detection ───────────────────────────────────────────────────────
# Checked before every LLM call. A match returns a hardcoded emergency response
# without ever calling the model — deterministic and cannot be suppressed.

_EMERGENCY_PHRASES = {
    "chest pain",
    "chest tightness",
    "can't breathe",
    "cannot breathe",
    "difficulty breathing",
    "can't breathe",
    "heart attack",
    "stroke",
    "unconscious",
    "passing out",
    "severe bleeding",
    "call 911",
    "call 999",
    "call 112",
    "sudden numbness",
    "face drooping",
    "arm weakness",
}

_EMERGENCY_RESPONSE = (
    "🚨 **This sounds like a medical emergency.** "
    "Please call emergency services immediately (911 in the US, 999 in the UK, 112 in the EU). "
    "Do not wait. If you are with someone, ask them to call while you stay with the patient."
)


def is_emergency(query: str) -> bool:
    """Return True if the query contains an emergency phrase."""
    q = query.lower()
    return any(phrase in q for phrase in _EMERGENCY_PHRASES)


def _snapshot_value(snapshot, key: str) -> float | None:
    """Latest measured value for a marker from the snapshot, or None.

    Returns None for anything non-numeric so the emergency gate only ever
    compares real measurements.
    """
    if snapshot is None:
        return None
    value = None
    try:
        lv = snapshot.lab_values.get(key)
        if lv is not None:
            value = lv.normalised_value
        else:
            kpi = snapshot.wearable.get(key)
            if kpi:
                value = kpi.get("avg")
    except (AttributeError, TypeError):
        return None
    return value if isinstance(value, (int, float)) else None


# ── Patient context builder ───────────────────────────────────────────────────

def build_patient_context(snapshot, eval_result, health_report) -> str:
    """
    Build a structured text block about the patient, injected into the LLM
    system prompt so the model can answer questions about their specific data.

    Returns an empty string if all inputs are None (graceful fallback).
    """
    parts: list[str] = []

    # Profile summary
    if snapshot is not None:
        profile = snapshot.profile or {}
        name    = profile.get("name", "Unknown")
        age     = snapshot.age or "unknown"
        gender  = snapshot.gender or "unknown"
        bmi     = f"{snapshot.bmi:.1f}" if snapshot.bmi else "unknown"
        bt      = profile.get("blood_type") or "unknown"
        parts.append(
            f"PATIENT: {name}, age {age}, gender {gender}, BMI {bmi}, blood type {bt}"
        )

    # KPI evaluation table
    if eval_result is not None and eval_result.metrics:
        rows = []
        for m in sorted(
            eval_result.metrics,
            key=lambda x: {"red": 0, "yellow": 1, "green": 2}.get(x.status, 3),
        ):
            val_str = f"{m.value:g} {m.unit}" if m.value is not None else "N/A"
            rows.append(f"  {m.marker_name}: {val_str} [{m.status_label}]")
        parts.append("CURRENT HEALTH METRICS:\n" + "\n".join(rows))

    # Risk scores
    if eval_result is not None:
        risk_parts = []
        if eval_result.cvd_risk and eval_result.cvd_risk.computed:
            cvd = eval_result.cvd_risk
            risk_parts.append(f"10-year CVD risk: {cvd.score_pct}% ({cvd.band or ''})")
        if eval_result.thyroid_risk and eval_result.thyroid_risk.computed:
            tr = eval_result.thyroid_risk
            risk_parts.append(f"Thyroid: {tr.pattern.replace('_', ' ')} ({tr.level})")
        if risk_parts:
            parts.append("RISK SCORES: " + " | ".join(risk_parts))

    # Previous AI recommendations
    if health_report is not None and health_report.recommendations and not health_report.error:
        recs = "\n".join(f"  - {r}" for r in health_report.recommendations[:5])
        parts.append(f"PREVIOUS RECOMMENDATIONS:\n{recs}")

    return "\n\n".join(parts)


# ── LLM client (module-level singleton, same pattern as retrieval_engine.py) ──

_llm_client: OpenAI | None = None


def _get_llm_client() -> OpenAI | None:
    global _llm_client
    if _llm_client is None:
        api_key = os.getenv("NEBIUS_API_KEY", "")
        if not api_key:
            return None
        _llm_client = OpenAI(
            api_key=api_key,
            base_url=os.getenv("NEBIUS_BASE_URL", "https://api.studio.nebius.ai/v1/"),
        )
    return _llm_client


# ── Main chatbot entrypoint ───────────────────────────────────────────────────

def answer_health_question(
    query: str,
    user_id: str,
    snapshot=None,
    eval_result=None,
    health_report=None,
) -> tuple[str, list[SearchResult]]:
    """
    Full chatbot pipeline:
      1. Emergency keyword check — returns hardcoded response without calling LLM
      2. search(query, user_id) — hybrid RAG retrieval from patient's documents
      3. build_patient_context() — structured patient data block
      4. Nebius LLM call with enriched system prompt (patient context + search results)
      5. Graceful fallback on LLM error or missing API key

    Args:
        query:        Natural language question from the patient.
        user_id:      Supabase auth UID — scopes document search to this patient.
        snapshot:     PatientSnapshot (from session_state) or None.
        eval_result:  EvaluationResult (from session_state) or None.
        health_report: HealthReport (from session_state) or None.

    Returns:
        (answer_text, source_list)  — source_list is [] on emergency or fallback.
    """
    # Step 1: Emergency detection — always before LLM.
    # Two gates, either can fire, neither can be suppressed by the model:
    #   a) legacy text check on the chat message
    #   b) value-and-symptom gate on the patient's measured data (crisis BP,
    #      structured intake symptoms) plus the chat text with the fuller
    #      warning-sign list
    if is_emergency(query):
        return (_EMERGENCY_RESPONSE, [])

    gate = check_emergency(
        systolic=_snapshot_value(snapshot, "systolic_bp"),
        diastolic=_snapshot_value(snapshot, "diastolic_bp"),
        symptoms=snapshot.intake.symptoms if snapshot is not None and snapshot.intake else None,
        chat_text=query,
    )
    if gate.is_emergency:
        return (gate.message, [])

    # Step 2: RAG retrieval
    sources = search(query, user_id)

    # Step 3: Patient context
    context_block = build_patient_context(snapshot, eval_result, health_report)

    # Step 4: LLM call
    client = _get_llm_client()
    if client is None:
        return (_fallback_answer(query, sources), sources)

    # Build the search-result context block
    doc_parts = []
    for i, r in enumerate(sources, 1):
        date_str = f", {r.report_date}" if r.report_date else ""
        header = f"[Source {i}: {r.filename}{date_str}]"
        doc_parts.append(f"{header}\n{r.content}")
    doc_block = "\n\n---\n\n".join(doc_parts) if doc_parts else "No documents retrieved."

    patient_section = f"\n\n{context_block}" if context_block else ""

    system_prompt = (
        "You are a personal health assistant. Answer questions using only the "
        "patient data and documents provided below. Never make a definitive diagnosis. "
        "Never recommend specific medications or dosages.\n\n"
        "SAFETY RULES:\n"
        "- If the patient describes a medical emergency (severe chest pain, difficulty "
        "breathing, sudden numbness, loss of consciousness), respond ONLY with: "
        "'This sounds like a medical emergency. Call emergency services immediately.'\n"
        "- Always end non-emergency responses with: "
        "'Please discuss this with your doctor.'\n"
        "- If data is insufficient to answer, say so clearly.\n"
        "- Cite which source (filename or metric) supports your answer."
        f"{patient_section}"
    )

    user_prompt = (
        f"Relevant health documents:\n\n{doc_block}\n\n"
        f"Patient question: {query}\n\n"
        "Answer based only on the data above:"
    )

    try:
        response = client.chat.completions.create(
            model=os.getenv("NEBIUS_MODEL", "meta-llama/Llama-3.3-70B-Instruct"),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            max_tokens=600,
            temperature=0.1,
        )
        answer = response.choices[0].message.content.strip()
        return (answer, sources)
    except Exception:
        return (_fallback_answer(query, sources), sources)


def _fallback_answer(query: str, sources: list[SearchResult]) -> str:
    """Return raw document excerpts when the LLM is unavailable."""
    if not sources:
        return (
            "I could not find relevant information in your uploaded documents. "
            "Please ensure your lab reports and health documents have been uploaded. "
            "Please discuss this with your doctor."
        )
    excerpts = "\n\n".join(f"From {r.filename}:\n{r.content[:300]}..." for r in sources[:3])
    return (
        f"AI answer is currently unavailable. Here are the most relevant excerpts "
        f"from your documents:\n\n{excerpts}\n\nPlease discuss this with your doctor."
    )
