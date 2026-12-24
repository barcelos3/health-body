"""Configuração lida do ambiente (prefixo HB_). Segredos nunca têm valor padrão aqui."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HB_", env_file=".env", extra="ignore")

    app_name: str = "Health Body API"
    environment: str = "local"


@lru_cache
def get_settings() -> Settings:
    return Settings()
