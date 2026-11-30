from pathlib import Path
from functools import lru_cache
from typing import Literal, Optional
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    database_url: Optional[str] = None
    test_database_url: Optional[str] = None
    migration_database_url: Optional[str] = None
    session_secret: str = ""
    app_env: str = "development"
    mysql_expected_version: str = "8.0.37"
    cookie_secure: bool = False
    demo_password: Optional[str] = None
    ai_trace_directory: Path | None = None
    llm_provider: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = ""
    llm_model: str = ""
    llm_context_tokens: int = Field(16384, ge=4096, le=2_000_000)
    llm_timeout_seconds: int = Field(35, ge=1, le=90)
    llm_json_mode: bool = False
    llm_stream_usage: bool = False
    llm_max_tokens_parameter: Literal["auto", "max_tokens", "max_completion_tokens"] = "auto"
    llm_enable_thinking: bool | None = None
    embedding_provider: str = ""
    embedding_api_key: SecretStr = SecretStr("")
    embedding_base_url: str = ""
    embedding_model: str = ""
    embedding_dimension: int = Field(1536, ge=1, le=8192)
    embedding_send_dimension: bool = False
    embedding_context_tokens: int = Field(2048, ge=256, le=32768)
    embedding_revision: str = "1"
    mongodb_url: SecretStr = SecretStr("")
    mongodb_database: str = "sales_copilot_knowledge"
    knowledge_root: Path = ROOT / "data" / "knowledge"
    rag_top_k: int = Field(5, ge=1, le=10)
    rag_score_threshold: float = Field(0.35, ge=-1, le=1)
    rag_chunk_chars: int = Field(500, ge=120, le=4000)
    rag_overlap_chars: int = Field(60, ge=0, le=500)
    agent_timeout_seconds: int = Field(120, ge=5, le=180)
    crm_mcp_url: str = ""
    crm_mcp_secret: SecretStr = SecretStr("")
    crm_mcp_timeout_seconds: int = Field(15, ge=1, le=30)
    ai_result_retention_days: int = Field(7, ge=1, le=30)


@lru_cache
def settings():
    return Settings()

