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

    # Chave AES-256 (32 bytes em base64) das colunas cifradas, como o segredo do MFA. Em produção vem do cofre.
    data_encryption_key: SecretStr | None = None
    mfa_issuer: str = "Health Body"  # nome que o app autenticador mostra
    mfa_attempts_limit: int = 5  # erros de código por usuário...
    mfa_attempts_window_seconds: int = 600  # ...nesta janela travam novas tentativas
    # Senha atual errada ao trocar a senha (alguém com a sessão aberta tentando adivinhar): mesma regra do MFA.
    reauth_attempts_limit: int = 5
    reauth_attempts_window_seconds: int = 900

    # Redis: limites de requisição e bloqueio progressivo (a URL pode levar senha).
    redis_url: SecretStr | None = None
    rate_limit_prefix: str = "hb:rl"
    # Quantos proxies de confiança há na frente da API (0 = nenhum: X-Forwarded-For é ignorado).
    trusted_proxy_count: int = 0

    # Sessão. Token de acesso curto na memória do navegador; refresh opaco e rotativo em cookie HttpOnly.
    jwt_secret: SecretStr | None = None  # 32 caracteres ou mais; sem valor padrão
    jwt_issuer: str = "health-body"
    access_ttl_seconds: int = 600
    mfa_challenge_ttl_seconds: int = 300
    refresh_ttl_days: int = 14  # deslizante: cada refresh renova
    session_max_days: int = 30  # teto absoluto: depois disso, login de novo
    # Dois refresh simultâneos (duas abas) não são roubo: o reuso dentro desta janela só é recusado.
    refresh_reuse_grace_seconds: int = 10
    refresh_cookie_name: str = "hb_refresh"
    # Caminho do cookie como o navegador o vê (atrás do proxy do Next.js costuma ser /api/v1/auth).
    refresh_cookie_path: str = "/v1/auth"
    cookie_secure: bool = True

    # Limites (ver docs/plans/fase-1-identidade-e-cadastro.md, seção 2.4).
    lockout_threshold: int = 5  # falhas seguidas na conta...
    lockout_window_seconds: int = 900  # ...dentro desta janela travam a conta
    lockout_steps_seconds: list[int] = [60, 300, 900, 3600]  # 1.º, 2.º, 3.º e 4.º bloqueio em diante
    lockout_strike_ttl_seconds: int = 86400  # por quanto tempo os bloqueios anteriores contam
    login_ip_failures_limit: int = 30  # falhas por IP na janela (IP compartilhado por NAT tolera mais)
    register_ip_limit: int = 5  # cadastros por IP por hora
    resend_ip_limit: int = 10  # reenvios por IP por hora
    forgot_ip_limit: int = 10  # pedidos de recuperação por IP por hora
    reset_ip_limit: int = 20  # redefinições por IP por hora (cada uma gasta um hash argon2)
    mail_address_limit: int = 3  # e-mails de segurança por endereço por hora

    # Senhas (argon2id). Padrões: 64 MiB, 3 passadas, 1 faixa; recalibrar na máquina de produção.
    argon2_memory_kib: int = 65536
    argon2_time_cost: int = 3
    argon2_parallelism: int = 1
    argon2_max_concurrency: int = 4
    # Códigos de recuperação (aleatórios): argon2id mais leve, o mínimo recomendado pela OWASP.
    recovery_argon2_memory_kib: int = 19456
    recovery_argon2_time_cost: int = 2  # hashes simultâneos: limita memória e CPU sob carga
    password_min_length: int = 12
    password_max_length: int = 128
    password_min_zxcvbn_score: int = 3
    # Senhas vazadas (ASVS 6.2.12): API Pwned Passwords com k-anonymity. Vazio desliga; falha aberta se cair.
    pwned_passwords_url: str | None = "https://api.pwnedpasswords.com"
    pwned_passwords_timeout_seconds: float = 2.0

    # E-mail. Em desenvolvimento, o Mailpit do docker compose (localhost:1025, sem TLS).
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_start_tls: bool = False
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    mail_from: str = "Health Body <nao-responda@healthbody.local>"
    web_base_url: str = "http://localhost:3000"
    email_verify_ttl_hours: int = 24
    password_reset_ttl_minutes: int = 30
    # Depois de revogar o consentimento de dados de saúde, por quanto tempo os dados ficam guardados (D3).
    health_data_retention_days: int = 30
    # Idade mínima para ter conta (titulares menores exigiriam consentimento dos responsáveis).
    min_age_years: int = 18
    # Fuso usado para calcular a idade no cadastro (o perfil usa o fuso da pessoa).
    default_timezone: str = "America/Sao_Paulo"

    # Armazenamento S3 (SeaweedFS local; nuvem na Fase 7). Duas áreas: a quarentena, que recebe o envio do navegador
    # por URL pré-assinada e guarda o arquivo até o antivírus, e a de documentos, cifrados, que o navegador nunca vê.
    s3_endpoint_url: str | None = None  # como a API e o worker chegam ao armazenamento
    s3_public_url: str | None = None  # como o navegador chega (vai nas URLs pré-assinadas); vazio = o mesmo
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None
    s3_quarantine_bucket: str = "hb-quarantine"
    s3_documents_bucket: str = "hb-documents"
    # Exportações prontas (Fase 6, D1): ZIP cifrado com a chave da pessoa; a regra de ciclo de vida apaga em 1 dia.
    s3_exports_bucket: str = "hb-exports"
    # Chave mestra (KEK) que embrulha a chave de cada pessoa (ADR 0007). 32 bytes em base64, diferente de
    # HB_DATA_ENCRYPTION_KEY. Na troca, a anterior vai para HB_STORAGE_KEK_PREVIOUS ("versão:chave").
    storage_kek: SecretStr | None = None
    storage_kek_version: int = 1
    storage_kek_previous: SecretStr | None = None
    upload_url_ttl_seconds: int = 300  # validade da URL pré-assinada de envio
    quarantine_expire_days: int = 1  # regra de ciclo de vida: nada fica na quarentena por mais de um dia

    # Limites de envio (decisão D3 da Fase 2).
    max_upload_bytes: int = 20 * 1024 * 1024  # por PDF
    max_pdf_pages: int = 100  # conferido pelo worker
    max_pending_uploads: int = 20  # envios abertos ao mesmo tempo (um lote)
    max_documents: int = 500  # por pessoa, sem contar recusados e expirados
    max_storage_bytes: int = 2 * 1024**3  # por pessoa
    uploads_per_hour: int = 60
    pending_upload_minutes: int = 60  # envio aberto sem `complete` depois disso vira `expired`
    # Progresso em tempo real (SSE): canal por pessoa no Redis, sinal de vida e duração máxima de cada conexão.
    events_prefix: str = "hb:ev"
    events_heartbeat_seconds: int = 15
    events_max_seconds: int = 300
    download_link_ttl_seconds: int = 60  # link de uso único para ver ou baixar um PDF
    # Fila do worker (Celery no Redis). Vazio = HB_REDIS_URL.
    broker_url: SecretStr | None = None
    document_task: str = "health_body.process_document"
    read_task: str = "health_body.read_document"  # Fase 3: leitura dos resultados
    analysis_task: str = "health_body.analyze_person"  # Fase 4: status, tendência e notas
    # Espera antes da análise, para juntar mudanças seguidas numa rodada só (decisão D10 do plano da Fase 4).
    analysis_delay_seconds: int = 10
    # Fase 4 (D10): uma chamada ao provedor de insights a cada tanto por pessoa; o worker usa o mesmo número
    # (HB_INSIGHTS_MIN_INTERVAL_SECONDS), e a API só usa para responder 429 e dizer quando dá para atualizar.
    insights_min_interval_seconds: int = 600
    # Exportação dos dados (Fase 6, D1): um pedido a cada `export_interval_seconds`, pronta por `export_ttl_hours`, ZIP
    # de até `max_export_bytes` (os PDFs passam na memória do worker; acima disso o pedido falha com `too_large`).
    export_task: str = "health_body.build_export"
    # Exclusão da conta (Fase 6, D2): o worker apaga a pasta da pessoa nos três buckets.
    account_objects_task: str = "health_body.delete_account_objects"
    export_interval_seconds: int = 3600
    export_ttl_hours: int = 24
    max_export_bytes: int = 1024**3
    extract_per_hour: int = 30  # pedidos de nova leitura (`POST /v1/documents/{id}/extract`) por pessoa

    @model_validator(mode="after")
    def _validate_secrets(self) -> "Settings":
        if self.jwt_secret is not None and len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("HB_JWT_SECRET precisa ter 32 caracteres ou mais")
        if (
            self.storage_kek is not None
            and self.data_encryption_key is not None
            and self.storage_kek.get_secret_value() == self.data_encryption_key.get_secret_value()
        ):
            raise ValueError("HB_STORAGE_KEK precisa ser diferente de HB_DATA_ENCRYPTION_KEY")
        if self.environment in ("staging", "production"):
            for name in ("ip_hash_key", "jwt_secret", "redis_url", "data_encryption_key", "storage_kek"):
                if getattr(self, name) is None:
                    raise ValueError(f"HB_{name.upper()} é obrigatório em staging e produção")
            if not self.cookie_secure:
                raise ValueError("HB_COOKIE_SECURE=false só é permitido fora de staging e produção")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
