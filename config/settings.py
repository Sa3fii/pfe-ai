from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
    )

    RABBITMQ_URL: str
    DATABASE_URL: str
    OPENAI_API_KEY: str
    OPENAI_MODEL: str = "gpt-4o"
    MINIO_ENDPOINT: str
    MINIO_ACCESS_KEY: str
    MINIO_SECRET_KEY: str
    MINIO_BUCKET: str
    INTERNAL_API_KEY: str
    LOG_LEVEL: str = "INFO"

    # Langfuse — all optional; tracing is disabled when unset
    LANGFUSE_PUBLIC_KEY: str | None = None
    LANGFUSE_SECRET_KEY: str | None = None
    LANGFUSE_HOST: str = "https://cloud.langfuse.com"


try:
    settings = Settings()
except Exception as exc:
    raise SystemExit(
        f"[FATAL] Missing or invalid environment variables: {exc}"
    ) from exc
