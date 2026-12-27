"""Configuração lida do ambiente (prefixo HB_). Segredos nunca têm valor padrão aqui."""

from functools import lru_cache

from pydantic import SecretStr, model_validator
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

    # Chave do HMAC que transforma o IP em `ip_hash` (o IP em claro nunca é gravado).
    ip_hash_key: SecretStr | None = None

    # Senhas (argon2id). Padrões: 64 MiB, 3 passadas, 1 faixa; recalibrar na máquina de produção.
    argon2_memory_kib: int = 65536
    argon2_time_cost: int = 3
    argon2_parallelism: int = 1
    argon2_max_concurrency: int = 4  # hashes simultâneos: limita memória e CPU sob carga
    password_min_length: int = 12
    password_max_length: int = 128
    password_min_zxcvbn_score: int = 3

    # E-mail. Em desenvolvimento, o Mailpit do docker compose (localhost:1025, sem TLS).
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_start_tls: bool = False
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    mail_from: str = "Health Body <nao-responda@healthbody.local>"
    web_base_url: str = "http://localhost:3000"
    email_verify_ttl_hours: int = 24

    @model_validator(mode="after")
    def _require_secrets_outside_local(self) -> "Settings":
        if self.environment in ("staging", "production") and self.ip_hash_key is None:
            raise ValueError("HB_IP_HASH_KEY é obrigatório em staging e produção")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
