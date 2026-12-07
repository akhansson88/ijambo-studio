from __future__ import annotations

import os
from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Ijambo Studio API"
    environment: str = "production"
    cors_origins: str = "*"
    public_frontend_url: str = "https://ijambo-studio.netlify.app"

    # Google Cloud & Speech-to-Text V2
    gcp_project_id: str = ""
    gcp_location: str = "us"
    gcs_staging_bucket: str = ""
    firebase_storage_bucket: str = ""
    google_application_credentials: str = ""
    stt_model: str = "long"
    stt_fallback_model: str = "short"

    # LLM Provider ("gemini" or "openai")
    llm_provider: str = "gemini"
    use_vertex_ai: bool = True
    vertex_location: str = "global"
    gemini_api_key: str = ""
    gemini_text_model: str = "gemini-3-flash-preview"
    gemini_tts_model: str = "gemini-2.5-flash-preview-tts"
    gemini_default_voice: str = "Charon"
    openai_api_key: str = ""
    openai_text_model: str = "gpt-4o-mini"

    # Stripe Live Subscriptions (3 MRR Plans)
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_starter: str = ""
    stripe_price_ministry: str = ""
    stripe_price_broadcast: str = ""

    # Credits & Pricing Rules
    free_trial_credits: int = 5
    standard_stt_rate_usd_per_min: float = 0.016
    dynamic_stt_rate_usd_per_min: float = 0.003
    max_upload_mb: int = 1024

    # YouTube Direct Upload OAuth 2.0
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_redirect_uri: str = (
        "https://ijambo-studio-api-676654825971.us-central1.run.app/api/youtube/callback"
    )

    # 24-hour user video retention (saves hosting space costs)
    video_retention_hours: int = 24

    # Local dev & VAD
    local_data_dir: str = "/tmp/ijambo_studio"
    silero_onnx_path: str = "/app/models/silero_vad.onnx"
    demo_job_id: str = "demo-nkunda-gospel"
    public_demo_ids: str = "demo-nkunda-gospel,demo-chris-mugisha"

    @property
    def cors_origin_list(self) -> List[str]:
        raw = self.cors_origins.strip()
        if not raw or raw == "*":
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    if settings.google_application_credentials and os.path.exists(
        settings.google_application_credentials
    ):
        os.environ.setdefault(
            "GOOGLE_APPLICATION_CREDENTIALS", settings.google_application_credentials
        )
    return settings
