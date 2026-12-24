"""Configuração lida do ambiente (prefixo HB_)."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HB_", env_file=".env", extra="ignore")

    # Valor padrão aponta para o Redis do docker compose local; em outros ambientes vem do ambiente.
    redis_url: str = "redis://localhost:6379/0"
