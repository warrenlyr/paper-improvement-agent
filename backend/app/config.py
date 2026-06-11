from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings. Real keys come from .env.local (gitignored); .env.example documents them."""

    model_config = SettingsConfigDict(
        env_file=("../.env.local", ".env.local"),
        extra="ignore",
    )

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-6"
    openalex_api_key: str = ""
    semantic_scholar_api_key: str = ""
    grobid_url: str = "http://localhost:8070"
    db_path: str = "data/app.db"
