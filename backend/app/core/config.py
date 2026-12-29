"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Shramii VoiceOps"
    app_env: str = "development"
    api_prefix: str = "/api/v1"
    timezone: str = "Asia/Kolkata"

    # LLM settings
    llm_mode: Literal["gemini", "mock"] = "gemini"
    gemini_api_key: str = Field(default="", repr=False)
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: int = 25
    llm_max_retries: int = 2

    # LangSmith observability
    langsmith_tracing: bool = True
    langsmith_api_key: str = Field(default="", repr=False)
    langsmith_project: str = "shramii-voiceops"
    langsmith_endpoint: str = "https://api.smith.langchain.com"

    # PostgreSQL
    database_url: str = "postgresql+psycopg://voiceops:voiceops@localhost:5432/voiceops"

    # MongoDB
    mongodb_url: str = "mongodb://localhost:27017"
    mongodb_db_name: str = "shramii_voiceops"
    mongo_timeout_ms: int = 3000

    # RAG / ChromaDB
    chroma_persist_dir: str = str(PROJECT_ROOT / "chroma_data")
    faq_dir: str = str(PROJECT_ROOT / "data" / "faq")
    fine_tuning_path: str = str(PROJECT_ROOT / "data" / "fine_tuning_samples.jsonl")
    embedding_model: str = "paraphrase-multilingual-MiniLM-L12-v2"
    embedding_mode: Literal["sentence_transformers", "hash_fallback", "auto"] = "auto"
    rag_confidence_threshold: float = 0.42
    inspection_fee_inr: int = 249

    # Policy bounds
    max_dtmf_retries: int = 3
    max_clarification_retries: int = 2

    # Security / CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://localhost:3000"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def effective_llm_mode(self) -> Literal["gemini", "mock"]:
        if self.llm_mode == "gemini" and bool(self.gemini_api_key.strip()):
            return "gemini"
        return "mock"


@lru_cache
def get_settings() -> Settings:
    return Settings()
