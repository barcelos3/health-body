"""Corpos das requisições e respostas da API de identidade."""

import uuid
from typing import Annotated, Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from health_body_api.security.passwords import normalize_password


def normalize_email(raw: str) -> str:
    """Forma canônica: sem espaços, NFKC e minúsculas (o banco recusa e-mail fora dessa forma)."""
    try:
        valid = validate_email(raw.strip(), check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValueError("e-mail inválido") from exc
    return normalize_password(valid.normalized).lower()


Email = Annotated[str, Field(max_length=254), AfterValidator(normalize_email)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterIn(Strict):
    email: Email
    # Limites de tamanho conferidos também na política (códigos próprios); aqui só o teto, contra abuso.
    password: Annotated[str, Field(max_length=1024)]
    accept_terms: Literal[True]
    accept_health_data: Literal[True]
    terms_version: str
    health_data_version: str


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


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    email_verified: bool
    mfa_enabled: bool
