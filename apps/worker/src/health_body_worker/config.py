"""Configuração do worker lida do ambiente (prefixo HB_).

Armazenamento, chaves e limites de envio vêm da configuração da API (`health_body_api.config.Settings`), para os dois
lados nunca discordarem. Aqui ficam só os itens do worker.
"""

from typing import Literal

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
    stuck_extracting_minutes: int = 30
    stuck_export_minutes: int = 15  # exportação pendente ou montando há mais que isso volta para a fila (Fase 6)

    # Provedor de IA (Fase 3, ADR 0008). "none": a extração não roda; "fake": respostas gravadas (testes e CI);
    # "azure": Azure OpenAI. Em produção, deployment Data Zone EUA; a chave vem do cofre (Fase 7), nunca do repositório.
    llm_provider: Literal["none", "fake", "azure"] = "none"
    llm_endpoint: str | None = None
    llm_api_key: SecretStr | None = None
    llm_api_version: str = "2024-10-21"
    llm_deployment: str | None = None  # modelo principal
    llm_fallback_deployment: str | None = None  # modelo maior, só na última tentativa
    llm_timeout_seconds: float = 60.0
    llm_max_input_chars: int = 60_000  # por documento (decisão D9); acima disso, revisão
    llm_max_output_tokens: int = 8_000
    llm_reasoning_effort: Literal["minimal", "low", "medium", "high"] = "low"  # só modelos de raciocínio (GPT-5)
    llm_recordings_dir: str | None = None  # para o provedor "fake"
    llm_fake_fallback: bool = False
    # Fase 4: espera antes da análise que segue uma leitura pronta (a API usa HB_ANALYSIS_DELAY_SECONDS, igual).
    analysis_delay_seconds: int = 10  # só e2e: o provedor "fake" responde pelas colunas do texto quando falta gravação
    llm_response_format: Literal["json_object", "json_schema"] = "json_object"  # ver LLMRequest.response_format
    # Insights (Fase 4, D10): uma chamada ao provedor a cada `insights_min_interval_seconds` por pessoa, com o mesmo
    # deployment da leitura (ADR 0008). "false" desliga os insights mesmo com o consentimento.
    insights_enabled: bool = True
    # Deployment dos insights; sem ele, o da leitura. Na avaliação de 29/12/2026, o gpt-4.1 escreveu insights bem
    # melhores que o gpt-4.1-mini (juiz: 97% contra 72% aprovados) por cerca de US$ 0,014 a rodada (docs/evaluations).
    insights_deployment: str | None = None
    insights_min_interval_seconds: int = 600
    insights_max_output_tokens: int = 2_000
