"""
Type-safe environment variable loading via Pydantic BaseSettings.

Usage:
    from config.settings import get_settings
    s = get_settings()
    print(s.nebius_model)

The @lru_cache means Settings is parsed once at startup and reused for the
lifetime of the process — cheap to call from any module.

Additive: existing code using os.getenv() continues to work unchanged.
This module is the preferred path for new code.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",          # tolerate unknown vars in .env
    )

    # ── Supabase ───────────────────────────────────────────────
    supabase_url: str = Field(..., description="Supabase project URL")
    supabase_anon_key: str = Field(..., description="Supabase anon key (safe for server side)")
    supabase_service_role_key: str = Field(
        ...,
        description="Supabase service role key — admin ops only, never in frontend",
    )

    # ── LLM — Nebius AI Studio ─────────────────────────────────
    nebius_api_key: str = Field(..., description="Nebius AI Studio API key")
    nebius_base_url: str = Field(
        default="https://api.studio.nebius.ai/v1/",
        description="Nebius OpenAI-compatible base URL",
    )
    nebius_model: str = Field(
        default="meta-llama/Llama-3.3-70B-Instruct",
        description="Default Nebius model ID",
    )

    # ── Google OAuth (optional) ────────────────────────────────
    google_client_id: str = Field(default="", description="Google OAuth client ID")
    google_client_secret: str = Field(default="", description="Google OAuth client secret")
    oauth_redirect_uri: str = Field(
        default="http://localhost:8501",
        description="OAuth callback URI — must match Authorized redirect URIs in Google Console",
    )

    # ── App behaviour ──────────────────────────────────────────
    session_timeout_minutes: int = Field(
        default=30,
        description="Minutes of inactivity before the session is invalidated",
    )
    max_pdf_uploads_per_user: int = Field(
        default=50,
        description="Hard cap on documents a single patient can upload",
    )
    max_pdf_size_mb: int = Field(
        default=50,
        description="Maximum single-file upload size in MB",
    )

    @property
    def max_pdf_size_bytes(self) -> int:
        return self.max_pdf_size_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached Settings instance. Raises on missing required vars."""
    return Settings()
