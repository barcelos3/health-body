"""Corpos das requisições e respostas da API de identidade."""

import uuid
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
    recovery_codes_left: int | None = None  # só quando o login usou um código de recuperação


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    email_verified: bool
    mfa_enabled: bool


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


class MfaCodeIn(Strict):
    code: str = Field(max_length=16)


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
