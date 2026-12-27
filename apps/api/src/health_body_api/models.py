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
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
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
        CheckConstraint("type IN ('terms', 'health_data', 'ai_processing')", name="type_valid"),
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


DOCUMENT_STATUSES = ("pending", "uploaded", "scanning", "stored", "rejected", "expired")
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


__all__ = [
    "AnalyteSynonym",
    "AuditLog",
    "AuthSession",
    "CatalogAnalyte",
    "Consent",
    "Document",
    "EmailToken",
    "MfaRecoveryCode",
    "ProcessingEvent",
    "Profile",
    "RefreshToken",
    "User",
    "UserKey",
]
