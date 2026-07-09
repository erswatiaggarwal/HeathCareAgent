"""
Shared LLM client factory.

All five LLM call sites (narrative_generator, advisor, wellness_report_generator,
health_chatbot, retrieval_engine) must import from here instead of calling
OpenAI(...) inline. This gives three benefits:

  1. LangSmith tracing — when LANGCHAIN_TRACING_V2=true, wrap_openai() intercepts
     every chat.completions.create() call and records it as a LangSmith trace span:
     prompt, response, latency, token count, model, temperature.

  2. Single config point — NEBIUS_API_KEY and NEBIUS_BASE_URL are read in one place;
     wellness_report_generator previously hardcoded both, which prevented model
     switching without a code change.

  3. Eval harness compatibility — eval/run_harness.py imports get_llm_client() so
     that every harness run produces fully traced experiments in LangSmith.

Environment variables:
  NEBIUS_API_KEY          Required for all LLM calls.
  NEBIUS_BASE_URL         Defaults to the Nebius AI Studio endpoint.
  NEBIUS_MODEL            Default model name; individual callers can override.
  LANGCHAIN_TRACING_V2    Set to "true" to enable LangSmith tracing.
  LANGCHAIN_API_KEY       Required when tracing is on (smith.langchain.com key).
  LANGCHAIN_PROJECT       LangSmith project name for grouping experiments.
"""

from __future__ import annotations
import os
from openai import OpenAI


_NEBIUS_BASE_URL = "https://api.studio.nebius.ai/v1/"


def get_llm_client() -> OpenAI:
    """
    Return an OpenAI-compatible client pointed at Nebius AI Studio.

    When LANGCHAIN_TRACING_V2=true, returns a LangSmith-wrapped client so that
    every subsequent chat.completions.create() call is recorded as a trace span.
    When tracing is off (default for production / unit tests), returns a plain
    OpenAI client — zero overhead, zero LangSmith dependency at runtime.
    """
    client = OpenAI(
        api_key  = os.getenv("NEBIUS_API_KEY", ""),
        base_url = os.getenv("NEBIUS_BASE_URL", _NEBIUS_BASE_URL),
    )
    if os.getenv("LANGCHAIN_TRACING_V2", "").lower() == "true":
        try:
            from langsmith.wrappers import wrap_openai
            return wrap_openai(client)
        except ImportError:
            # langsmith not installed — tracing silently disabled
            pass
    return client


def default_model() -> str:
    """Return the configured Nebius model name (env-overridable)."""
    return os.getenv("NEBIUS_MODEL", "meta-llama/Llama-3.3-70B-Instruct")
