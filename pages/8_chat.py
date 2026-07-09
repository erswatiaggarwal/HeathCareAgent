"""
Health Chatbot — Page 8 (Requirement 6).

A RAG-powered chatbot that answers health questions using the patient's own data:
  - Uploaded lab PDFs (retrieved via hybrid semantic + BM25 search)
  - Patient profile (name, age, gender, BMI)
  - KPI evaluations from the Clinician Dashboard (metric statuses + values)
  - Previous AI recommendations from the health report

Chat history is stored in session_state (not the DB) — adequate for a demo.
Messages survive page navigation within the same session but clear on app restart.

Deep-link from Page 7: clicking "💬 Ask chatbot about X" in any metric expander
sets session_state["pending_chat_question"] and navigates here. The pending
question is auto-submitted on page load so the user lands on an answer.

Safety:
  - Emergency keywords are checked before the LLM call (deterministic, not model-dependent)
  - System prompt instructs the model to never diagnose and always recommend a doctor
  - Sources are shown after each response in an expander
"""

import streamlit as st

from auth.session_guard import require_auth
from rag.health_chatbot import answer_health_question, is_emergency, _EMERGENCY_RESPONSE
from config.kp_theme import inject_kp_css

st.set_page_config(page_title="Health Chat", page_icon="💬", layout="centered")
inject_kp_css(st)

session = require_auth()
user_id = session.user_id

# ── Guard: analysis must have been run first ──────────────────────────────────
snapshot      = st.session_state.get("patient_snapshot")
eval_result   = st.session_state.get("eval_result")
health_report = st.session_state.get("clinician_report")

if snapshot is None or eval_result is None:
    st.warning(
        "Run your health analysis first to enable the chatbot. "
        "The chatbot uses your metric evaluations as context."
    )
    if st.button("← Go to Clinician Dashboard"):
        st.switch_page("pages/7_analysis.py")
    st.stop()

# ── Page header ───────────────────────────────────────────────────────────────
st.markdown("""
<div class="kp-header">
    <div class="kp-header-step">Step 8 — Health Chat</div>
    <div class="kp-header-title">💬 Health Chat</div>
    <div class="kp-header-sub">Ask questions about your health data. Answers are grounded in your uploaded documents. Not a substitute for medical advice.</div>
</div>""", unsafe_allow_html=True)

# ── Session state: chat history ───────────────────────────────────────────────
if "chat_messages" not in st.session_state:
    st.session_state["chat_messages"] = []

messages: list[dict] = st.session_state["chat_messages"]

# ── Render existing messages ──────────────────────────────────────────────────
for msg in messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("sources"):
            with st.expander(f"Sources used ({len(msg['sources'])})"):
                for s in msg["sources"]:
                    date_str = f" · {s.report_date}" if s.report_date else ""
                    score_str = f" · relevance {s.score:.2f}"
                    st.markdown(
                        f"**{s.filename}**{date_str}{score_str}  \n"
                        f"*{s.section or s.doc_type}*  \n"
                        f">{s.content[:200]}{'...' if len(s.content) > 200 else ''}"
                    )


def _handle_query(query: str) -> None:
    """Append user message, call chatbot, append assistant message."""
    messages.append({"role": "user", "content": query, "sources": None})
    with st.chat_message("user"):
        st.markdown(query)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            answer, sources = answer_health_question(
                query=query,
                user_id=user_id,
                snapshot=snapshot,
                eval_result=eval_result,
                health_report=health_report,
            )
        st.markdown(answer)
        if sources:
            with st.expander(f"Sources used ({len(sources)})"):
                for s in sources:
                    date_str = f" · {s.report_date}" if s.report_date else ""
                    score_str = f" · relevance {s.score:.2f}"
                    st.markdown(
                        f"**{s.filename}**{date_str}{score_str}  \n"
                        f"*{s.section or s.doc_type}*  \n"
                        f">{s.content[:200]}{'...' if len(s.content) > 200 else ''}"
                    )

    messages.append({"role": "assistant", "content": answer, "sources": sources})


# ── Auto-submit pending question from Page 7 KPI deep-link ───────────────────
pending = st.session_state.pop("pending_chat_question", None)
if pending:
    _handle_query(pending)

# ── Chat input ────────────────────────────────────────────────────────────────
if query := st.chat_input("Ask about your health..."):
    _handle_query(query)

# ── Suggested questions (shown when chat is empty) ────────────────────────────
if not messages:
    st.markdown("**Try asking:**")
    suggestions = [
        "Why is my LDL marked High Risk?",
        "What can I do to improve my cardiovascular health?",
        "Should I be worried about my blood pressure?",
        "What does my lipid panel mean?",
        "How does my sleep quality affect my health?",
        "Should I schedule a primary care appointment?",
    ]
    cols = st.columns(2)
    for i, suggestion in enumerate(suggestions):
        if cols[i % 2].button(suggestion, key=f"suggest_{i}", use_container_width=True):
            _handle_query(suggestion)
            st.rerun()

# ── Clear chat button ─────────────────────────────────────────────────────────
if messages:
    st.divider()
    col_nav, col_clear = st.columns([3, 1])
    with col_nav:
        if st.button("← Back to Analysis", use_container_width=True):
            st.switch_page("pages/7_analysis.py")
    with col_clear:
        if st.button("Clear chat", use_container_width=True):
            st.session_state["chat_messages"] = []
            st.rerun()
