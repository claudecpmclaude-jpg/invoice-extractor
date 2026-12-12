from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INVOICEX_", env_file=".env")

    database_url: str = "sqlite:///./invoices.db"
    model: str = "claude-opus-5-5"
    effort: str = "low"
