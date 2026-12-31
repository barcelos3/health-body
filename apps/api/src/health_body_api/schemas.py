"""Corpos das requisições e respostas da API de identidade."""

import unicodedata
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from health_body_api.reading_step import ReadingStep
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


class AccountDeleteIn(Strict):
    """Excluir a conta (Fase 6, D2): senha, a palavra digitada e, com a verificação em duas etapas ativa, um código do
    app ou de recuperação."""

    password: str = Field(min_length=1, max_length=1024)
    confirmation: Literal["EXCLUIR"]
    code: str | None = Field(default=None, max_length=16)
    recovery_code: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _at_most_one(self) -> "AccountDeleteIn":
        if self.code is not None and self.recovery_code is not None:
            raise ValueError("informe code ou recovery_code, não os dois")
        return self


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


ConsentType = Literal["terms", "health_data", "ai_processing", "ai_insights"]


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
    # Fase 6 (D8): o grupo do filtro e, nos eventos de um documento, exame ou resultado que ainda existe, o nome do PDF.
    category: Literal["access", "documents", "privacy", "security"] | None
    document: str | None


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
DocumentStatus = Literal[
    "pending", "uploaded", "scanning", "stored", "rejected", "expired", "extracting", "review", "ready", "failed"
]
FailReason = Literal["unreadable", "too_complex", "too_large", "too_many_pages", "no_results", "needs_review"]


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


class DocumentExam(BaseModel):
    """Resumo do exame lido de um documento (Fase 3), para a lista de documentos."""

    id: uuid.UUID
    lab_name: str | None
    collected_at: date | None
    results: int
    to_review: int


class DocumentOut(BaseModel):
    id: uuid.UUID
    filename: str
    size_bytes: int
    status: DocumentStatus
    reject_reason: str | None
    fail_reason: FailReason | None = None  # só em `failed` (Fase 3)
    page_count: int | None
    created_at: datetime
    uploaded_at: datetime | None
    stored_at: datetime | None
    exam: DocumentExam | None = None  # só depois da leitura
    step: ReadingStep | None = None  # etapa atual da verificação ou da leitura (D12 da Fase 5)


class DocumentCreated(BaseModel):
    document: DocumentOut
    upload: UploadTarget


class DocumentsOut(BaseModel):
    documents: list[DocumentOut]
    next_before: datetime | None  # cursor da página seguinte (mais antiga); None quando acabou


ExportStatus = Literal["pending", "building", "ready", "failed", "expired"]


class ExportCreateIn(Strict):
    password: Annotated[str, Field(min_length=1, max_length=1024)]  # pedir os dados pede a senha de novo (D1)


class ExportOut(BaseModel):
    """Um pedido de exportação (Fase 6, D1). `expires_at` só quando pronta; depois dela, `expired`."""

    id: uuid.UUID
    status: ExportStatus
    fail_reason: Literal["too_large", "timeout", "no_key"] | None
    created_at: datetime
    ready_at: datetime | None
    expires_at: datetime | None
    downloaded_at: datetime | None
    size_bytes: int | None
    documents: int | None


class ExportsOut(BaseModel):
    items: list[ExportOut]  # do mais novo ao mais antigo, até 10
    next_allowed_at: datetime | None  # quando dá para pedir outra (um pedido por hora); None = agora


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


# --- exames e resultados (Fase 3, PR 8) ---

ExamStatus = Literal["review", "ready"]
Qualifier = Literal["<", "<=", ">", ">="]
ObsStatus = Literal["normal", "attention", "abnormal", "critical"]
Side = Literal["low", "high"]
NoStatus = Literal["no_range", "not_numeric", "ambiguous_qualifier"]


class ExamSummary(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    lab_name: str | None
    collected_at: date | None
    status: ExamStatus
    review_reasons: list[str]  # do exame: data ausente, inválida ou futura; falha de OCR numa página
    results: int
    to_review: int  # resultados com algum motivo de revisão ainda aberto
    critical: int  # Fase 4: resultados com valor crítico (a tela mostra o aviso fixo)
    created_at: datetime
    confirmed_at: datetime | None


class ExamsOut(BaseModel):
    exams: list[ExamSummary]
    next_before: datetime | None


class ObservationOut(BaseModel):
    """Um resultado. `name_text`, `value_text` e `reference_text` são como estão no laudo e nunca mudam."""

    id: uuid.UUID
    analyte_slug: str | None
    analyte_name: str | None
    category: str | None
    canonical_unit: str | None
    name_text: str
    value_text: str
    value_num: Decimal | None
    value_qualifier: Qualifier | None
    unit: str | None
    unit_canonical_value: Decimal | None
    reference_text: str | None
    ref_low: Decimal | None  # na unidade canônica
    ref_high: Decimal | None
    ref_source: Literal["lab", "catalog"] | None
    flag: Literal["high", "low", "abnormal"] | None
    confidence: Decimal
    source_page: int
    source_bbox: dict[str, float] | None  # em pontos do PDF: x0, top, x1, bottom
    review_reasons: list[str]
    corrected_at: datetime | None
    confirmed_at: datetime | None
    status: ObsStatus | None  # Fase 4, por regra; nulo: sem status (ver `status_reason`) ou ainda não analisado
    status_side: Side | None  # de que lado da faixa
    status_reason: NoStatus | None


class ExamOut(ExamSummary):
    observations: list[ObservationOut]


class ExamUpdateIn(Strict):
    collected_at: date


class ObservationUpdateIn(Strict):
    """Correção de um resultado. O número vem já lido pelo web (o formato brasileiro é tratado lá)."""

    value_num: Annotated[Decimal, Field(max_digits=14, decimal_places=6)] | None = None
    value_qualifier: Qualifier | None = None
    unit: Annotated[str, Field(min_length=1, max_length=40)] | None = None
    analyte_slug: Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$")] | None = None

    @model_validator(mode="after")
    def _something(self) -> "ObservationUpdateIn":
        if not self.model_fields_set:
            raise ValueError("informe ao menos um campo para corrigir")
        return self


class ExamConfirmed(BaseModel):
    exam: ExamOut
    confirmed: int  # resultados confirmados
    skipped: int  # sem analito ou sem número: ficam fora das análises até serem corrigidos


class AnalyteOut(BaseModel):
    """Um analito do catálogo, para a revisão escolher o exame e a unidade (sem faixas: são da Fase 4)."""

    slug: str
    name: str
    category: str
    canonical_unit: str
    units: list[str]  # unidades aceitas, como estão no catálogo
    percent_of: str | None  # "%" vale pelo total deste analito no mesmo exame


class AnalytesOut(BaseModel):
    analytes: list[AnalyteOut]


# --- Fase 4: análise ---


class AnalyteRef(BaseModel):
    slug: str
    name: str
    category: str
    canonical_unit: str
    decimals: int
    critical_low: float | None
    critical_high: float | None


class SeriesPoint(BaseModel):
    """Uma coleta do analito, na unidade canônica, com a faixa e o status calculados naquela coleta."""

    observation_id: uuid.UUID
    exam_id: uuid.UUID
    collected_at: date
    value: Decimal
    value_qualifier: Qualifier | None
    ref_low: Decimal | None
    ref_high: Decimal | None
    ref_source: Literal["lab", "catalog"] | None
    status: ObsStatus | None
    status_side: Side | None
    lab_name: str | None


class TrendOut(BaseModel):
    count: int
    first_day: date
    first_value: Decimal
    last_day: date
    last_value: Decimal
    change: Decimal
    change_pct: Decimal | None
    previous_change: Decimal | None
    slope_per_year: Decimal | None
    movement: Literal["up", "down", "flat"]
    direction: Literal["improving", "stable", "worsening"] | None
    approaching: Side | None
    streak: int  # coletas seguidas na mesma direção, até a última
    streak_movement: Literal["up", "down", "flat"]
    signal: bool  # "atenção à direção": `streak` a partir de 3
    lab_changed: bool


class AnalyteSeriesOut(BaseModel):
    analyte: AnalyteRef
    points: list[SeriesPoint]  # em ordem de coleta
    trend: TrendOut | None  # com 2 coletas ou mais
    rules_version: int | None
    clinical_review: Literal["pending", "reviewed"]


class AnalyteTrendOut(TrendOut):
    analyte: AnalyteRef
    last_status: ObsStatus | None


class TrendsOut(BaseModel):
    trends: list[AnalyteTrendOut]
    rules_version: int | None
    clinical_review: Literal["pending", "reviewed"]


class CategoryScoreOut(BaseModel):
    category: str
    score: Decimal | None  # nulo: sem dados suficientes
    analytes: int
    trend_adjust: Decimal | None
    top_observation_ids: list[uuid.UUID]


class ScoreOut(BaseModel):
    collected_at: date
    score: Decimal | None  # nulo: menos categorias que o mínimo
    coverage: int  # categorias com nota
    total_categories: int
    top_observation_ids: list[uuid.UUID]
    categories: list[CategoryScoreOut]


class ScoreHistoryPoint(BaseModel):
    collected_at: date
    score: Decimal | None
    categories: dict[str, Decimal | None]


class ScoresOut(BaseModel):
    current: ScoreOut | None  # a nota da coleta mais recente
    history: list[ScoreHistoryPoint]  # da mais antiga para a mais nova
    rules_version: int | None
    clinical_review: Literal["pending", "reviewed"]


# --- insights (Fase 4, PR 12a) ---

InsightSeverity = Literal["info", "attention", "important"]


class InsightEvidence(BaseModel):
    """Um resultado em que o insight se baseia, como a tela mostra ("LDL colesterol · 140 mg/dL · dez/26")."""

    observation_id: uuid.UUID
    exam_id: uuid.UUID
    analyte: AnalyteRef
    collected_at: date
    value: Decimal
    value_qualifier: Qualifier | None
    status: ObsStatus | None
    status_side: Side | None


class InsightOut(BaseModel):
    id: uuid.UUID
    scope: Literal["analyte", "exam", "overall"]
    analyte: AnalyteRef | None
    severity: InsightSeverity
    title: str
    body: str
    questions_for_doctor: list[str]
    evidence: list[InsightEvidence]  # em ordem de coleta
    stale: bool  # escrito com uma versão anterior das regras
    created_at: datetime


class CriticalResult(BaseModel):
    """Último resultado crítico de um analito, para o aviso fixo (D12): o texto é da tela, nunca da IA."""

    analyte: AnalyteRef
    value: Decimal
    value_qualifier: Qualifier | None
    status_side: Side | None
    collected_at: date


class InsightsOut(BaseModel):
    enabled: bool  # consentimento `ai_insights` ativo
    insights: list[InsightOut]  # do mais importante para o menos
    collections: int  # datas de coleta na análise
    first_collected_at: date | None
    last_collected_at: date | None
    updated_at: datetime | None  # última rodada que escreveu ou confirmou os insights
    refresh_available_at: datetime | None  # antes disso, `POST /v1/insights/refresh` responde 429
    critical: list[CriticalResult]
    clinical_review: Literal["pending", "reviewed"]


class InsightsRefreshOut(BaseModel):
    queued: bool


# --- dashboard (Fase 5, PR 3) ---


class DashboardScore(BaseModel):
    current: ScoreOut
    label: str | None  # rótulo das regras (v2: Ótimo, Bom, Atenção, Precisa de cuidado)
    previous_score: Decimal | None  # nota geral na coleta anterior
    change: Decimal | None  # atual menos a anterior


class DashboardResult(BaseModel):
    """Um resultado do último exame, com o estado e a direção da tendência do analito."""

    observation_id: uuid.UUID
    analyte: AnalyteRef
    value: Decimal
    value_qualifier: Qualifier | None
    ref_low: Decimal | None
    ref_high: Decimal | None
    status: ObsStatus | None
    status_side: Side | None
    movement: Literal["up", "down", "flat"] | None  # sem tendência (uma coleta só): nulo
    direction: Literal["improving", "stable", "worsening"] | None


class DashboardExam(BaseModel):
    id: uuid.UUID
    lab_name: str | None
    collected_at: date
    results: list[DashboardResult]  # do pior estado para o melhor


class DashboardInsights(BaseModel):
    enabled: bool
    total: int
    items: list[InsightOut]  # os 3 primeiros, na ordem de `GET /v1/insights`


class DashboardOut(BaseModel):
    exams_ready: int  # exames prontos
    reading: int  # documentos ainda em leitura (a tela mostra "lendo o primeiro exame")
    reading_step: ReadingStep | None = None  # etapa do documento em leitura mais recente (D12)
    collections: int
    last_collected_at: date | None
    score: DashboardScore | None
    featured: AnalyteSeriesOut | None  # exame em destaque (D8)
    insights: DashboardInsights
    latest_exam: DashboardExam | None
    critical: list[CriticalResult]
    rules_version: int | None
    clinical_review: Literal["pending", "reviewed"]


# --- comparar e analitos (Fase 5, PR 4) ---


class CompareSide(BaseModel):
    observation_id: uuid.UUID
    value: Decimal
    value_qualifier: Qualifier | None
    status: ObsStatus | None
    status_side: Side | None


class CompareItem(BaseModel):
    analyte: AnalyteRef
    before: CompareSide
    after: CompareSide
    change: Decimal
    change_pct: Decimal | None
    movement: Literal["up", "down", "flat"] | None  # nulo: algum dos dois valores com "<" ou ">"
    direction: Literal["improving", "stable", "worsening"] | None  # nulo: sem faixa ou sem movimento calculável


class CompareCounts(BaseModel):
    improved: int
    worsened: int
    stable: int
    other: int  # sem direção (sem faixa ou com "<"/">")


class CompareOut(BaseModel):
    dates: list[date]  # todas as datas de coleta, da mais antiga para a mais nova
    from_: date | None = Field(serialization_alias="from")
    to: date | None
    items: list[CompareItem]  # pioraram, melhoraram, estáveis, outros; na ordem das categorias
    counts: CompareCounts
    rules_version: int
    clinical_review: Literal["pending", "reviewed"]


class AnalyteSummary(BaseModel):
    analyte: AnalyteRef
    synonyms: list[str]
    collections: int
    last_collected_at: date
    last_value: Decimal
    last_value_qualifier: Qualifier | None
    last_status: ObsStatus | None


class MyAnalytesOut(BaseModel):
    analytes: list[AnalyteSummary]
