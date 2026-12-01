"""All settings come from environment variables (or a local .env file)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from cycloneready.db.url import to_asyncpg_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "cycloneready"
    app_env: Literal["local", "ci", "production"]
    database_url: str

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    data_file: Path = Path("data/sample_records.json")
    db_pool_size: int = 5
    db_max_overflow: int = 5
    git_sha: str = "dev"

    # LLM provider credentials
    gemini_api_key: str = ""
    groq_api_key: str = ""

    # Primary and fallback provider configuration
    llm_primary_model: str = "gemini-3.5-flash-lite"
    llm_fallback_model: str = "openai/gpt-oss-20b"

    llm_primary_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_fallback_base_url: str = "https://api.groq.com/openai/v1"

    # Optional local Ollama provider
    ollama_enabled: bool = False
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.2"

    llm_timeout_seconds: float = 30.0

    # LLM provider rate-limit protection
    llm_gemini_min_interval_seconds: float = 5.0
    llm_groq_min_interval_seconds: float = 2.5
    llm_groq_tokens_per_minute: int = 6000
    usd_to_inr: float = 95.0

    # Prompt directory
    prompts_dir: Path = Path("prompts")

    # Background ingestion queue (Day 10)
    redis_url: str = "redis://localhost:6379"
    manifest_file: Path = Path("data/manifest.jsonl")
    admin_token: str = ""
    worker_in_api: bool = False

    # Worker limits
    ingest_concurrency: int = 1
    ingest_rpm: float = 12.0
    ingest_job_timeout: int = 3600
    ingest_max_tries: int = 3

    # Document chunking (Day 11)
    chunk_strategy: Literal["fixed", "structure"] = "structure"
    chunk_tokens: int = 400
    chunk_overlap: int = 60

    # Embeddings (Day 12). The Gemini key is used unless EMBED_API_KEY is set.
    embed_model: str = "gemini-embedding-001"
    embed_dims: int = 768
    embed_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    embed_api_key: str = ""
    embed_batch: int = 16
    embed_tpm: int = 25000

    @field_validator("database_url")
    @classmethod
    def _asyncpg(cls, value: str) -> str:
        return to_asyncpg_url(value)


@lru_cache
def get_settings() -> Settings:
    """Build the settings once and reuse them."""

    return Settings()
