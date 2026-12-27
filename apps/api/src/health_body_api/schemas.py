"""Corpos das requisições e respostas da API de identidade."""

import unicodedata
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from health_body_api.security.passwords import normalize_password


def normalize_email(raw: str) -> str:
    """Forma canônica: sem espaços, NFKC e minúsculas (o banco recusa e-mail fora dessa forma)."""
    try:
        valid = validate_email(raw.strip(), check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValueError("e-mail inválido") from exc
    return normalize_password(valid.normalized).lower()


Email = Annotated[str, Field(max_length=254), AfterValidator(normalize_email)]


def normalize_display_name(raw: str) -> str:
    """Sem espaços sobrando, NFC, de 1 a 60 caracteres e sem caracteres de controle."""
    value = " ".join(unicodedata.normalize("NFC", raw).split())
    if not 1 <= len(value) <= 60:
        raise ValueError("o nome precisa ter de 1 a 60 caracteres")
    if any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError("o nome tem caracteres não permitidos")
    return value


DisplayName = Annotated[str, Field(max_length=200), AfterValidator(normalize_display_name)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterIn(Strict):
    email: Email
    display_name: DisplayName
    # Limites de tamanho conferidos também na política (códigos próprios); aqui só o teto, contra abuso.
    password: Annotated[str, Field(max_length=1024)]
    accept_terms: Literal[True]
    accept_health_data: Literal[True]
    terms_version: str
    health_data_version: str
    birth_date: date  # exigida: só maiores de idade têm conta; vai cifrada para o perfil


class VerifyEmailIn(Strict):
    # Teto só contra abuso; token longo demais, malformado ou desconhecido recebe a mesma resposta (400).
    token: Annotated[str, Field(min_length=1, max_length=2048)]


class ResendIn(Strict):
    email: Email


class Accepted(BaseModel):
    status: Literal["verification_sent"]


class Verified(BaseModel):
    status: Literal["verified"]


class LoginIn(Strict):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=1024)]


class LoginOut(BaseModel):
    status: Literal["authenticated", "mfa_required"]
    access_token: str | None = None
    token_type: Literal["bearer"] | None = None
    expires_in: int | None = None
    mfa_token: str | None = None
    recovery_codes_left: int | None = None  # só quando o login usou um código de recuperação


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    email_verified: bool
    email_verified_at: datetime | None
    mfa_enabled: bool
    mfa_enabled_at: datetime | None
    # Códigos de recuperação ainda não usados (só com o MFA ativo).
    mfa_recovery_codes_left: int | None
    password_changed_at: datetime


class MfaFactorIn(Strict):
    """Segundo fator: o código do app (6 dígitos) ou um código de recuperação. Informe só um."""

    code: str | None = Field(default=None, max_length=16)
    recovery_code: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _exactly_one(self) -> "MfaFactorIn":
        if (self.code is None) == (self.recovery_code is None):
            raise ValueError("informe code ou recovery_code")
        return self


class MfaVerifyIn(MfaFactorIn):
    mfa_token: str = Field(max_length=2048)


class MfaDisableIn(MfaFactorIn):
    password: str = Field(max_length=1024)


class MfaConfirmIn(Strict):
    """Mudança na configuração do MFA: senha atual (reautenticação) e um código do app."""

    code: str = Field(max_length=16)
    password: str = Field(min_length=1, max_length=1024)


class MfaEnrollOut(BaseModel):
    secret: str
    otpauth_uri: str


class MfaCodesOut(BaseModel):
    recovery_codes: list[str]


class ForgotIn(Strict):
    email: Email


class ResetRequested(BaseModel):
    status: Literal["reset_sent"]


class ResetIn(Strict):
    token: Annotated[str, Field(min_length=1, max_length=2048)]
    password: Annotated[str, Field(max_length=1024)]


class PasswordResetDone(BaseModel):
    status: Literal["password_reset"]


ConsentType = Literal["terms", "health_data", "ai_processing"]


class ConsentIn(Strict):
    type: ConsentType
    version: Annotated[str, Field(max_length=32)]


class ConsentState(BaseModel):
    type: ConsentType
    current_version: str
    active: bool
    version: str | None  # versão aceita (a ativa, ou a última revogada)
    granted_at: datetime | None
    revoked_at: datetime | None
    needs_reaccept: bool  # ativo numa versão antiga, ou nunca aceito / revogado
    revocable: bool


class ConsentRecord(BaseModel):
    type: ConsentType
    version: str
    granted_at: datetime
    revoked_at: datetime | None


class ConsentsOut(BaseModel):
    consents: list[ConsentState]
    history: list[ConsentRecord]
    # Com o consentimento de dados de saúde revogado: até quando os dados ficam guardados.
    health_data_retained_until: datetime | None


SexAtBirth = Literal["female", "male"]


class ProfileIn(Strict):
    """Substitui o perfil inteiro. Campos ausentes ficam vazios."""

    birth_date: date  # exigida: a idade mínima vale também no perfil
    sex_at_birth: SexAtBirth | None = None
    height_cm: Annotated[int, Field(ge=50, le=250)] | None = None
    weight_kg: Annotated[Decimal, Field(ge=10, le=500, max_digits=5, decimal_places=2)] | None = None
    timezone: Annotated[str, Field(max_length=64)] = "America/Sao_Paulo"


class ProfileOut(BaseModel):
    birth_date: date | None
    sex_at_birth: SexAtBirth | None
    height_cm: int | None
    weight_kg: Decimal | None
    timezone: str


class SessionOut(BaseModel):
    id: uuid.UUID
    device: str | None
    created_at: datetime
    last_used_at: datetime
    current: bool


class SessionsOut(BaseModel):
    sessions: list[SessionOut]


class AuditEntry(BaseModel):
    id: int
    action: str
    actor: str
    at: datetime
    detail: str | None  # só em consentimentos: "tipo@versão"
    device: str | None  # só em logins: rótulo do aparelho da sessão


class AuditOut(BaseModel):
    items: list[AuditEntry]
    next_before: int | None  # passe como `before` para a página seguinte


class MeUpdateIn(Strict):
    display_name: DisplayName


class PasswordChangeIn(Strict):
    current_password: Annotated[str, Field(min_length=1, max_length=1024)]
    new_password: Annotated[str, Field(max_length=1024)]


class PasswordChanged(BaseModel):
    status: Literal["password_changed"]
    sessions_ended: int  # outras sessões encerradas
    # Sessão nova de quem trocou a senha (a anterior foi encerrada junto com as outras); o refresh vai no cookie.
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class SessionsEnded(BaseModel):
    sessions_ended: int


# --- documentos (Fase 2) ---


def normalize_filename(raw: str) -> str:
    """Nome mostrado ao dono: NFC, sem caminho, de 1 a 255 caracteres e sem caracteres de controle."""
    value = unicodedata.normalize("NFC", raw).replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not 1 <= len(value) <= 255:
        raise ValueError("o nome do arquivo precisa ter de 1 a 255 caracteres")
    if any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError("o nome do arquivo tem caracteres não permitidos")
    return value


FileName = Annotated[str, Field(max_length=1024), AfterValidator(normalize_filename)]
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{64}$")]
DocumentStatus = Literal["pending", "uploaded", "scanning", "stored", "rejected", "expired"]


class DocumentCreateIn(Strict):
    filename: FileName
    size_bytes: Annotated[int, Field(gt=0)]
    sha256: Sha256Hex  # do arquivo inteiro, em hexadecimal; o armazenamento recusa conteúdo diferente


class UploadTarget(BaseModel):
    """PUT direto ao armazenamento. Os cabeçalhos fazem parte da assinatura e precisam ir iguais."""

    url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_in: int


class DocumentOut(BaseModel):
    id: uuid.UUID
    filename: str
    size_bytes: int
    status: DocumentStatus
    reject_reason: str | None
    page_count: int | None
    created_at: datetime
    uploaded_at: datetime | None
    stored_at: datetime | None


class DocumentCreated(BaseModel):
    document: DocumentOut
    upload: UploadTarget


class DocumentsOut(BaseModel):
    documents: list[DocumentOut]
    next_before: datetime | None  # cursor da página seguinte (mais antiga); None quando acabou


class DocumentLinkIn(Strict):
    disposition: Literal["inline", "attachment"] = "inline"  # ver numa aba ou baixar


class DocumentLink(BaseModel):
    url: str  # caminho na própria origem (passa pelo proxy do web), com o segredo de uso único
    expires_in: int


class StorageUsage(BaseModel):
    documents: int
    bytes: int
    pending: int
    max_documents: int
    max_bytes: int
    max_pending: int
    max_upload_bytes: int
    max_pages: int
