"""Modelos das tabelas de identidade (Fase 1), de documentos (Fase 2) e do catálogo de analitos (Fase 3).

As migrações são escritas à mão (políticas de RLS, privilégios e funções não aparecem no
metadata); `tests/test_migrations.py` roda `alembic check` para garantir que estes modelos e o
banco não se afastem.

Dados pessoais e segredos nunca ficam em claro:
- senha: hash argon2id;
- segredo do MFA e data de nascimento: criptografados na coluna (`*_enc`);
- tokens (e-mail, refresh) e códigos de recuperação: só o SHA-256;
- IP: só o HMAC (`ip_hash`), nunca o endereço;
- nome do arquivo enviado: criptografado (`filename_enc`); o PDF fica cifrado no armazenamento com a chave da pessoa,
  guardada embrulhada (`user_keys.wrapped_dek`).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from health_body_api.db import Base

_UUID_DEFAULT = text("gen_random_uuid()")
_NOW = text("now()")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(btrim(email))", name="email_normalized"),
        CheckConstraint("status IN ('active', 'blocked')", name="status_valid"),
        CheckConstraint("char_length(display_name) BETWEEN 1 AND 60", name="display_name_length"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    email: Mapped[str] = mapped_column(Text, unique=True)
    # Como a pessoa quer ser chamada nas telas ("Olá, Marina"). Não é nome civil nem documento.
    display_name: Mapped[str | None] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mfa_secret_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Último passo de 30 s aceito: impede reutilizar o mesmo código TOTP.
    mfa_last_used_step: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint("sex_at_birth IN ('female', 'male')", name="sex_at_birth_valid"),
        CheckConstraint("height_cm BETWEEN 50 AND 250", name="height_cm_range"),
        CheckConstraint("weight_kg BETWEEN 10 AND 500", name="weight_kg_range"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    birth_date_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    sex_at_birth: Mapped[str | None] = mapped_column(Text)
    height_cm: Mapped[int | None] = mapped_column(SmallInteger)
    weight_kg: Mapped[float | None] = mapped_column(Numeric(5, 2))
    timezone: Mapped[str] = mapped_column(Text, server_default="America/Sao_Paulo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class Consent(Base):
    __tablename__ = "consents"
    __table_args__ = (
        CheckConstraint("type IN ('terms', 'health_data', 'ai_processing', 'ai_insights')", name="type_valid"),
        # Só um consentimento ativo por tipo; o histórico de revogados permanece.
        Index("uq_consents_active", "user_id", "type", unique=True, postgresql_where=text("revoked_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(Text)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip_hash: Mapped[bytes | None] = mapped_column(LargeBinary)


class AuditLog(Base):
    """Só acrescenta. Sem chave estrangeira: ao excluir a conta o registro permanece anonimizado."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    actor: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    resource: Mapped[str | None] = mapped_column(Text)
    ip_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class AuthSession(Base):
    """Uma sessão de login; seus refresh tokens formam uma família que é revogada junta."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(Text)
    # Descrição curta para a lista de sessões ("Chrome no Linux"); nunca o User-Agent completo.
    device_label: Mapped[str | None] = mapped_column(Text)
    ip_hash: Mapped[bytes | None] = mapped_column(LargeBinary)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    # Repetido aqui para a política de RLS não depender de join.
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailToken(Base):
    __tablename__ = "email_tokens"
    __table_args__ = (CheckConstraint("purpose IN ('verify_email', 'reset_password')", name="purpose_valid"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MfaRecoveryCode(Base):
    __tablename__ = "mfa_recovery_codes"
    __table_args__ = (UniqueConstraint("user_id", "code_hash"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    code_hash: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


DOCUMENT_STATUSES = (
    "pending",
    "uploaded",
    "scanning",
    "stored",
    "rejected",
    "expired",
    # Fase 3: leitura dos resultados
    "extracting",
    "review",
    "ready",
    "failed",
)
FAIL_REASONS = ("unreadable", "too_complex", "too_large", "too_many_pages", "no_results", "needs_review")
REJECT_REASONS = (
    "not_pdf",
    "too_large",
    "too_many_pages",
    "encrypted",
    "active_content",
    "malware",
    "corrupted",
    "hash_mismatch",
)


class UserKey(Base):
    """Chave de dados (DEK) da pessoa, embrulhada pela chave mestra (KEK).

    Apagar a linha torna todos os arquivos da pessoa ilegíveis.
    """

    __tablename__ = "user_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    kek_version: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Document(Base):
    """Um PDF enviado. O binário nunca passa pela API no envio; aqui ficam só metadados."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(f"status IN {DOCUMENT_STATUSES}", name="status_valid"),
        CheckConstraint(f"reject_reason IS NULL OR reject_reason IN {REJECT_REASONS}", name="reject_reason_valid"),
        CheckConstraint("(status = 'rejected') = (reject_reason IS NOT NULL)", name="reject_reason_only_if_rejected"),
        CheckConstraint(f"fail_reason IS NULL OR fail_reason IN {FAIL_REASONS}", name="fail_reason_valid"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("octet_length(sha256) = 32", name="sha256_length"),
        # Mesmo arquivo da mesma pessoa só uma vez; recusados e expirados não contam (dá para tentar de novo).
        Index(
            "uq_documents_user_sha256",
            "user_id",
            "sha256",
            unique=True,
            postgresql_where=text("status NOT IN ('rejected', 'expired')"),
        ),
        Index("ix_documents_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    filename_enc: Mapped[bytes] = mapped_column(LargeBinary)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    reject_reason: Mapped[str | None] = mapped_column(Text)
    fail_reason: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(SmallInteger)
    quarantine_key: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class ProcessingEvent(Base):
    """Etapas do processamento, para o progresso em tempo real. Some junto com o documento."""

    __tablename__ = "processing_events"
    __table_args__ = (Index("ix_processing_events_user_id", "user_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    # Repetido aqui para a política de RLS não depender de join.
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    stage: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class CatalogAnalyte(Base):
    """Um analito do catálogo (`catalog/analytes/*.yaml`, carregado por `scripts/load_catalog.py`). Sem dado pessoal.

    `units` guarda a unidade normalizada → `[fator, deslocamento]` para a canônica; `reference` guarda as faixas por
    sexo e idade como estão no YAML.
    """

    __tablename__ = "analytes"
    __table_args__ = (
        CheckConstraint("decimals BETWEEN 0 AND 4", name="decimals_range"),
        CheckConstraint("plausible_min < plausible_max", name="plausible_order"),
        CheckConstraint("clinical_review IN ('pending', 'reviewed')", name="clinical_review_valid"),
    )

    slug: Mapped[str] = mapped_column(Text, primary_key=True)
    loinc: Mapped[str] = mapped_column(Text, unique=True)
    name_pt: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    canonical_unit: Mapped[str] = mapped_column(Text)
    decimals: Mapped[int] = mapped_column(SmallInteger)
    units: Mapped[dict[str, list[float]]] = mapped_column(JSONB)
    percent_of: Mapped[str | None] = mapped_column(Text)
    reference: Mapped[list[dict[str, object]]] = mapped_column(JSONB)
    critical_low: Mapped[float | None] = mapped_column(Numeric)
    critical_high: Mapped[float | None] = mapped_column(Numeric)
    plausible_min: Mapped[float] = mapped_column(Numeric)
    plausible_max: Mapped[float] = mapped_column(Numeric)
    clinical_review: Mapped[str] = mapped_column(Text, server_default="pending")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class AnalyteSynonym(Base):
    """Nome normalizado (`catalog.normalize_name`) → analito. O nome principal também entra aqui."""

    __tablename__ = "analyte_synonyms"

    text_norm: Mapped[str] = mapped_column(Text, primary_key=True)
    analyte_slug: Mapped[str] = mapped_column(Text, ForeignKey("analytes.slug", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)


class Exam(Base):
    """Um laudo lido (Fase 3): laboratório e data da coleta. Um por documento; some com ele."""

    __tablename__ = "exams"
    __table_args__ = (
        CheckConstraint("status IN ('review', 'ready')", name="exam_status_valid"),
        UniqueConstraint("document_id", name="uq_exams_document"),
        Index("ix_exams_user_collected", "user_id", "collected_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("documents.id", ondelete="CASCADE"))
    lab_name: Mapped[str | None] = mapped_column(Text)
    collected_at: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)
    review_reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Observation(Base):
    """Um resultado: como está no laudo e convertido para a unidade canônica do analito, com o status por regra."""

    __tablename__ = "observations"
    __table_args__ = (
        CheckConstraint("value_qualifier IS NULL OR value_qualifier IN ('<', '<=', '>', '>=')", name="qualifier_valid"),
        CheckConstraint("ref_source IS NULL OR ref_source IN ('lab', 'catalog')", name="ref_source_valid"),
        CheckConstraint("flag IS NULL OR flag IN ('high', 'low', 'abnormal')", name="flag_valid"),
        CheckConstraint(
            "status IS NULL OR status IN ('normal', 'attention', 'abnormal', 'critical')", name="obs_status_valid"
        ),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
        CheckConstraint("status_side IS NULL OR status_side IN ('low', 'high')", name="status_side_valid"),
        CheckConstraint(
            "status_reason IS NULL OR status_reason IN ('no_range', 'not_numeric', 'ambiguous_qualifier')",
            name="status_reason_valid",
        ),
        Index("ix_observations_exam", "exam_id"),
        Index("ix_observations_user_analyte", "user_id", "analyte_slug"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    exam_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("exams.id", ondelete="CASCADE"))
    analyte_slug: Mapped[str | None] = mapped_column(Text, ForeignKey("analytes.slug"))
    name_text: Mapped[str] = mapped_column(Text)
    value_text: Mapped[str] = mapped_column(Text)
    value_num: Mapped[float | None] = mapped_column(Numeric)
    value_qualifier: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(Text)
    unit_canonical_value: Mapped[float | None] = mapped_column(Numeric)
    reference_text: Mapped[str | None] = mapped_column(Text)
    ref_low: Mapped[float | None] = mapped_column(Numeric)
    ref_high: Mapped[float | None] = mapped_column(Numeric)
    ref_source: Mapped[str | None] = mapped_column(Text)
    flag: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    status_side: Mapped[str | None] = mapped_column(Text)  # de que lado da faixa ("low", "high")
    status_reason: Mapped[str | None] = mapped_column(Text)  # por que não há status
    rules_version: Mapped[int | None] = mapped_column(SmallInteger)
    confidence: Mapped[float] = mapped_column(Numeric(4, 3))
    source_page: Mapped[int] = mapped_column(SmallInteger)
    source_segment: Mapped[int] = mapped_column(Integer)
    source_bbox: Mapped[dict[str, float] | None] = mapped_column(JSONB)
    review_reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    corrected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class ExtractionRun(Base):
    """Cada leitura de um documento pela IA: modelo, prompt, tokens. Também é a chave do cache por pessoa (D9)."""

    __tablename__ = "extraction_runs"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('ok', 'needs_review', 'empty', 'too_long', 'cached')", name="extraction_outcome_valid"
        ),
        Index("ix_extraction_runs_user_hash", "user_id", "input_hash"),
        Index("ix_extraction_runs_document", "document_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("documents.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    input_hash: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(SmallInteger)
    tokens_in: Mapped[int] = mapped_column(Integer)
    tokens_out: Mapped[int] = mapped_column(Integer)
    ocr_pages: Mapped[int] = mapped_column(SmallInteger)
    cost_estimate: Mapped[float | None] = mapped_column(Numeric(10, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


_CATEGORIES = (
    "('hemograma', 'glicose', 'lipidios', 'figado', 'rins', 'tireoide', 'vitaminas-minerais', 'inflamacao', "
    "'eletrolitos')"
)


class ScoreSnapshot(Base):
    """A nota de uma pessoa numa data de coleta (Fase 4): a geral (categoria nula) e a de cada categoria."""

    __tablename__ = "score_snapshots"
    __table_args__ = (
        CheckConstraint(f"category IS NULL OR category IN {_CATEGORIES}", name="snapshot_category_valid"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="snapshot_score_range"),
        Index(
            "uq_score_snapshots_day",
            "user_id",
            "collected_at",
            "category",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    collected_at: Mapped[date] = mapped_column(Date)
    category: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Numeric(5, 2))
    coverage: Mapped[int] = mapped_column(SmallInteger)  # geral: categorias com nota; categoria: analitos
    trend_adjust: Mapped[float | None] = mapped_column(Numeric(5, 2))
    top_observation_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    rules_version: Mapped[int] = mapped_column(SmallInteger)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class AnalysisRun(Base):
    """Cada análise de uma pessoa (Fase 4, tarefa 4.8): o gatilho, as regras e, com insights, o que foi à IA."""

    __tablename__ = "analysis_runs"
    __table_args__ = (
        CheckConstraint(
            "trigger IN ('exam_confirmed', 'correction', 'exam_deleted', 'rules_changed', 'consent', 'refresh')",
            name="analysis_trigger_valid",
        ),
        CheckConstraint(
            "outcome IN ('rules_only', 'insights', 'cached', 'no_valid_insights', 'provider_error')",
            name="analysis_outcome_valid",
        ),
        Index("ix_analysis_runs_user_created", "user_id", "created_at"),
        Index("ix_analysis_runs_user_hash", "user_id", "input_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    trigger: Mapped[str] = mapped_column(Text)
    rules_version: Mapped[int] = mapped_column(SmallInteger)
    outcome: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    input_hash: Mapped[str | None] = mapped_column(Text)
    tokens_in: Mapped[int] = mapped_column(Integer, server_default="0")
    tokens_out: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_estimate: Mapped[float | None] = mapped_column(Numeric(10, 6))
    discarded: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    discard_reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class Insight(Base):
    """Um insight aprovado pelos guardrails (Fase 4): sempre com evidência e texto curto (decisão D9)."""

    __tablename__ = "insights"
    __table_args__ = (
        CheckConstraint("scope IN ('analyte', 'exam', 'overall')", name="insight_scope_valid"),
        CheckConstraint("severity IN ('info', 'attention', 'important')", name="insight_severity_valid"),
        CheckConstraint("(scope = 'analyte') = (analyte_slug IS NOT NULL)", name="insight_analyte_scope"),
        CheckConstraint("cardinality(evidence_observation_ids) >= 1", name="insight_has_evidence"),
        CheckConstraint("char_length(title) BETWEEN 1 AND 80", name="insight_title_length"),
        CheckConstraint("char_length(body) BETWEEN 1 AND 280", name="insight_body_length"),
        CheckConstraint("cardinality(questions_for_doctor) <= 3", name="insight_questions_max"),
        Index("ix_insights_user", "user_id", "created_at"),
        Index("ix_insights_evidence", "evidence_observation_ids", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    scope: Mapped[str] = mapped_column(Text)
    analyte_slug: Mapped[str | None] = mapped_column(Text, ForeignKey("analytes.slug"))
    severity: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    evidence_observation_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    questions_for_doctor: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    rules_version: Mapped[int] = mapped_column(SmallInteger)
    stale: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


_MOVEMENT = "('up', 'down', 'flat')"


class AnalyteTrend(Base):
    """A tendência de um analito da pessoa (Fase 4): calculada pelo worker na análise, lida pela API."""

    __tablename__ = "analyte_trends"
    __table_args__ = (
        CheckConstraint(f"movement IN {_MOVEMENT}", name="trend_movement_valid"),
        CheckConstraint(f"streak_movement IN {_MOVEMENT}", name="trend_streak_movement_valid"),
        CheckConstraint(
            "direction IS NULL OR direction IN ('improving', 'stable', 'worsening')", name="trend_direction_valid"
        ),
        CheckConstraint("approaching IS NULL OR approaching IN ('low', 'high')", name="trend_approaching_valid"),
        CheckConstraint("count >= 2 AND streak BETWEEN 1 AND count", name="trend_counts_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    analyte_slug: Mapped[str] = mapped_column(Text, ForeignKey("analytes.slug"), primary_key=True)
    count: Mapped[int] = mapped_column(SmallInteger)
    first_day: Mapped[date] = mapped_column(Date)
    first_value: Mapped[float] = mapped_column(Numeric)
    last_day: Mapped[date] = mapped_column(Date)
    last_value: Mapped[float] = mapped_column(Numeric)
    change: Mapped[float] = mapped_column(Numeric)
    change_pct: Mapped[float | None] = mapped_column(Numeric)
    previous_change: Mapped[float | None] = mapped_column(Numeric)
    slope_per_year: Mapped[float | None] = mapped_column(Numeric)
    movement: Mapped[str] = mapped_column(Text)
    direction: Mapped[str | None] = mapped_column(Text)
    approaching: Mapped[str | None] = mapped_column(Text)
    streak: Mapped[int] = mapped_column(SmallInteger)
    streak_movement: Mapped[str] = mapped_column(Text)
    signal: Mapped[bool] = mapped_column(Boolean)
    lab_changed: Mapped[bool] = mapped_column(Boolean)
    rules_version: Mapped[int] = mapped_column(SmallInteger)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class RulesRollout(Base):
    """Versões das regras da análise que o worker já mandou aplicar a todo mundo (decisão D11). Sem dados de pessoas."""

    __tablename__ = "rules_rollouts"

    version: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    users: Mapped[int] = mapped_column(Integer, server_default="0")


class HealthDataPurge(Base):
    """Fim da guarda dos dados de saúde depois de revogar (Fase 6, D7): quando vence e quando foi apagado. A API grava
    na revogação e apaga se a pessoa aceitar de novo; a função `purge_health_data` apaga e marca."""

    __tablename__ = "health_data_purges"
    __table_args__ = (Index("ix_health_data_purges_due", "due_at", postgresql_where=text("purged_at IS NULL")),)

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


class Export(Base):
    """Pedido de exportação dos dados (Fase 6, D1): a API cria, o worker monta o ZIP cifrado e marca pronto; vence em
    24 horas. Um pedido em andamento por pessoa."""

    __tablename__ = "exports"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'building', 'ready', 'failed', 'expired')", name="export_status_valid"),
        CheckConstraint(
            "fail_reason IS NULL OR (status = 'failed' AND fail_reason IN ('too_large', 'timeout', 'no_key'))",
            name="export_fail_reason_valid",
        ),
        CheckConstraint(
            "status <> 'ready' OR (object_key IS NOT NULL AND expires_at IS NOT NULL)", name="export_ready_complete"
        ),
        Index("ix_exports_user_created", "user_id", "created_at"),
        Index(
            "ux_exports_one_active",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'building')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, server_default=_UUID_DEFAULT)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    fail_reason: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    documents: Mapped[int | None] = mapped_column(Integer)
    object_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeletionReceipt(Base):
    """Recibo de exclusão de conta (Fase 6, D2): HMAC do id da pessoa, a data e quantos documentos havia. Sem e-mail,
    nome nem chave estrangeira; só a função `delete_account` grava."""

    __tablename__ = "deletion_receipts"
    __table_args__ = (
        CheckConstraint("octet_length(subject) = 32", name="receipt_subject_length"),
        UniqueConstraint("subject", name="uq_deletion_receipts_subject"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    subject: Mapped[bytes] = mapped_column(LargeBinary)
    documents: Mapped[int] = mapped_column(Integer)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_NOW)


__all__ = [
    "AnalysisRun",
    "AnalyteSynonym",
    "AnalyteTrend",
    "AuditLog",
    "AuthSession",
    "CatalogAnalyte",
    "Consent",
    "DeletionReceipt",
    "Document",
    "EmailToken",
    "Exam",
    "Export",
    "ExtractionRun",
    "HealthDataPurge",
    "Insight",
    "MfaRecoveryCode",
    "Observation",
    "ProcessingEvent",
    "Profile",
    "RefreshToken",
    "RulesRollout",
    "ScoreSnapshot",
    "User",
    "UserKey",
]
