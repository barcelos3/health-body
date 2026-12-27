"""Configuração lida do ambiente (prefixo HB_). Segredos nunca têm valor padrão aqui."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HB_", env_file=".env", extra="ignore")

    app_name: str = "Health Body API"
    environment: str = "local"
    log_level: str = "INFO"

    # Conexão da aplicação (papel hb_app: sem DDL, sujeito a RLS). Sem padrão de propósito.
    database_url: SecretStr | None = None
    # Conexão das migrações (papel hb_migrator). Só o Alembic usa.
    migration_database_url: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
