"""Configuração do worker lida do ambiente (prefixo HB_).

Armazenamento, chaves e limites de envio vêm da configuração da API (`health_body_api.config.Settings`), para os dois
lados nunca discordarem. Aqui ficam só os itens do worker.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HB_", env_file=".env", extra="ignore")

    # Valor padrão aponta para o Redis do docker compose local; em outros ambientes vem do ambiente.
    redis_url: str = "redis://localhost:6379/0"
    # Papel hb_worker: só documentos, eventos, chaves e consentimentos.
    worker_database_url: SecretStr | None = None

    # Antivírus (clamd, protocolo INSTREAM). No computador, `make up-av` publica na porta 3311.
    clamav_host: str = "127.0.0.1"
    clamav_port: int = 3311
    clamav_timeout_seconds: float = 60.0

    # Leitura isolada do PDF (decisão D7): subprocesso sem as variáveis HB_*, com teto de memória, CPU e tempo.
    inspect_memory_mb: int = 512
    inspect_cpu_seconds: int = 20
    inspect_timeout_seconds: float = 30.0
    inspect_max_objects: int = 200_000  # objetos do PDF percorridos na busca por conteúdo ativo

    # Varredura periódica: reenfileira o que ficou parado e expira envios abertos esquecidos.
    sweep_every_seconds: int = 300
    stuck_uploaded_minutes: int = 5
    stuck_scanning_minutes: int = 30
