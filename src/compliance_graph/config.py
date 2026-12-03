"""Runtime settings, read from environment variables and `.env` (prefix ``CGRAPH_``)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CGRAPH_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"

    provider: Literal["anthropic", "openai", "ollama"] = "anthropic"
    # The Anthropic SDK's standard variable name, not CGRAPH_-prefixed.
    anthropic_api_key: str | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    anthropic_model: str = "claude-sonnet-5-5"
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    openai_model: str = "gpt-6-luna"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3.5:4b"

    max_tokens: int = 8192
    max_retries: int = 1
    request_timeout_s: float = 300.0

    embedding_model: str = "intfloat/multilingual-e5-base"
    embedding_dim: int = 768
    reviewer: str | None = None
    # The UI is read-only unless this is set: review buttons write ReviewEvents to the graph.
    ui_allow_review: bool = False

    data_dir: Path = PROJECT_ROOT / "data"
    evals_dir: Path = PROJECT_ROOT / "evals"
    # Phase 2: the (synthetic) technical file under assessment and its assessment id
    product_dir: Path = PROJECT_ROOT / "data" / "product" / "doku-assistent"
    assessment_id: str = "ASM-DA-001"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
