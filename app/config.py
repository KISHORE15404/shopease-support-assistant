"""Application configuration."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_version: str = "0.1.0"
    llm_provider: Literal["mock", "ollama", "openai_compatible"] = "mock"
    kb_dir: Path = PROJECT_ROOT / "kb"
    chroma_dir: Path = PROJECT_ROOT / "data" / "chroma"
    embedding_cache_dir: Path = PROJECT_ROOT / "data" / "models"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    chunk_tokens: int = Field(default=192, ge=64, le=256)
    chunk_overlap_tokens: int = Field(default=24, ge=0, le=32)
    retrieval_top_k: int = Field(default=5, ge=1, le=20)
    retrieval_min_score: float = Field(default=0.35, ge=-1.0, le=1.0)
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr | None = None
    openai_model: str = ""
    llm_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    database_path: Path = PROJECT_ROOT / "data" / "shopease.db"
    admin_key: SecretStr | None = None
    rate_limit_per_minute: int = Field(default=20, ge=1, le=10000)
    bug_flags: str = ""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    @property
    def resolved_database_path(self) -> Path:
        return self.database_path if self.database_path.is_absolute() else PROJECT_ROOT / self.database_path

    @property
    def resolved_chroma_dir(self) -> Path:
        return self.chroma_dir if self.chroma_dir.is_absolute() else PROJECT_ROOT / self.chroma_dir

    @property
    def resolved_embedding_cache_dir(self) -> Path:
        return (
            self.embedding_cache_dir
            if self.embedding_cache_dir.is_absolute()
            else PROJECT_ROOT / self.embedding_cache_dir
        )

    @property
    def resolved_kb_dir(self) -> Path:
        return self.kb_dir if self.kb_dir.is_absolute() else PROJECT_ROOT / self.kb_dir


@lru_cache
def get_settings() -> Settings:
    return Settings()
