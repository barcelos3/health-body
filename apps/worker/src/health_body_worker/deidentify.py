"""Remoção de identificação antes de qualquer envio ao provedor de IA (Fase 3, PR 5, decisão D5).

Três camadas, só com regras (sem modelo de NER):
1. **Região de resultados.** Em cada página, o cabeçalho vai até a última linha de identificação (rótulo ou data de
   coleta) acima do primeiro segmento que começa com um analito do catálogo: dele só passam o nome do laboratório (a
   primeira linha da página 1) e as datas de coleta e de liberação. O resto do cabeçalho (paciente, documentos,
   contatos, médico, protocolo) nunca sai do worker.
2. **Rótulos e padrões.** Em qualquer lugar da página, um segmento que começa com um rótulo de identificação
   ("Paciente:", "CPF:", "Telefone:", "Protocolo:"...) sai inteiro. Nos demais, CPF, CNS, RG, telefone, e-mail, CEP,
   endereço, registro profissional (CRM, CRBM, CRF...), nome depois de "Dr(a)." e números longos viram marcadores
   (`[CPF]`, `[TELEFONE]`...).
3. **Dados da própria conta.** Nome (cada parte com 3 letras ou mais), e-mail e data de nascimento da pessoa são
   mascarados onde aparecerem, sem diferenciar acento nem maiúsculas.

A comparação ignora acentos e maiúsculas (cada caractere é dobrado para a letra base, então as posições continuam
valendo no texto original). O relatório conta o que foi removido por tipo, nunca o conteúdo.

Os segmentos que passam guardam o índice do segmento de origem, para a extração (PR 6) apontar de onde veio cada valor
e a normalização (PR 7) conferir o valor no texto original.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from health_body_api.catalog import Catalog, normalize_name
from health_body_worker.extract_text import LINE_TOLERANCE, Page, Segment

_LABELS = (
    r"paciente|nome(?: do paciente| social)?|cliente|sexo|genero|nascimento|data de nascimento|d\.? ?n\.?|idade"
    r"|cpf|rg|cns|cartao (?:sus|nacional de saude)|telefone|tel\.?|celular|whatsapp|e-?mail|endereco|bairro|cidade"
    r"|cep|plano|convenio|carteirinha|carteira|matricula|medic[oa](?:\(a\))?(?: solicitante| responsavel)?"
    r"|solicitante|responsavel tecnic[oa]|protocolo|requisicao|pedido|atendimento|prontuario|codigo do paciente"
    r"|n\.? ?da? os|ordem de servico|guia"
)
LABEL = re.compile(rf"^\s*(?:{_LABELS})\s*[:#.]", re.IGNORECASE)
HEADER_KEEP = re.compile(
    r"^\s*(?:data (?:da|de) coleta|coleta|data do exame|coletado em|liberado em|data de liberacao|emitido em)\b",
    re.IGNORECASE,
)

_NAME_WORD = r"[A-Z][a-z]+"
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("cpf", re.compile(r"(?<![\d.])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![\d])")),
    ("cns", re.compile(r"(?<!\d)[1-9]\d{2} ?\d{4} ?\d{4} ?\d{4}(?!\d)")),
    ("cep", re.compile(r"(?<![\d.])\d{2}\.?\d{3}-\d{3}(?!\d)")),
    # Telefone só com DDD entre parênteses ou celular começando por 9: faixas como "1500-4500" não são telefone.
    (
        "telefone",
        re.compile(
            r"(?:\+55\s?)?(?:\(\d{2}\)\s?\d{4,5}-?\d{4}|(?<![\d.])\d{2}\s9\d{4}-?\d{4}|(?<![\d.])9\d{4}-\d{4})(?!\d)"
        ),
    ),
    ("rg", re.compile(r"(?<![\d.])\d{1,2}\.\d{3}\.\d{3}-[\dxX](?!\d)")),
    (
        "registro",
        re.compile(
            r"\b(?:CRM|CRBM|CRF|CRN|COREN|CRBio)(?:\s*[-/]\s*[A-Z]{2})?\s*:?\s*(?:n[o.]?\s*)?\d+", re.IGNORECASE
        ),
    ),
    (
        "endereco",
        re.compile(
            r"\b(?:rua|r\.|avenida|av\.|travessa|alameda|rodovia|estrada|praca|largo)\s+[^·|;\n]{2,80}",
            re.IGNORECASE,
        ),
    ),
    ("nome", re.compile(rf"\bDr\.?(?:\(a\)|a)?\.?\s+{_NAME_WORD}(?:\s+(?:d[aeo]s?\s+)?{_NAME_WORD}){{0,4}}")),
    ("numero", re.compile(r"(?<![\d.,])\d{10,}(?![\d.,])")),
)
MARKERS = {
    "email": "[EMAIL]",
    "cpf": "[CPF]",
    "cns": "[CNS]",
    "cep": "[CEP]",
    "telefone": "[TELEFONE]",
    "rg": "[RG]",
    "registro": "[REGISTRO]",
    "endereco": "[ENDERECO]",
    "nome": "[NOME]",
    "numero": "[NUMERO]",
    "conta_nome": "[NOME]",
    "conta_email": "[EMAIL]",
    "conta_nascimento": "[DATA]",
}
_NAME_STOPWORDS = frozenset({"da", "de", "do", "das", "dos", "e"})


@dataclass(frozen=True)
class Profile:
    """O que a conta sabe da pessoa (nada disso pode chegar ao provedor)."""

    name: str | None = None
    email: str | None = None
    birth_date: date | None = None


@dataclass(frozen=True)
class CleanSegment:
    index: int  # posição do segmento de origem em `Page.segments`
    text: str
    top: float = 0.0  # posição na página, para montar as linhas visuais ao enviar ao modelo
    x0: float = 0.0
    bottom: float = 0.0


@dataclass(frozen=True)
class CleanPage:
    number: int
    segments: tuple[CleanSegment, ...]

    def text(self) -> str:
        return "\n".join(s.text for s in self.segments)


@dataclass
class Report:
    """Quantidades por tipo, sem conteúdo (pode ir para o log e para `processing_events`)."""

    masked: Counter[str] = field(default_factory=Counter)
    dropped_header: int = 0
    dropped_labels: int = 0


def _fold(text: str) -> str:
    """Mesma extensão do texto original: cada caractere vira a letra base, sem acento."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFD", ch)[0]
        out.append(base if base.isascii() or not base.isalpha() else ch)
    return "".join(out)


def _apply(text: str, spans: list[tuple[int, int, str]], report: Report) -> str:
    """Troca os trechos pelos marcadores. Na mesma posição vence o mais longo; sobrepostos ficam com o primeiro."""
    out, last = [], 0
    for start, end, kind in sorted(spans, key=lambda s: (s[0], -s[1])):
        if start < last:
            continue
        out.append(text[last:start])
        out.append(MARKERS[kind])
        report.masked[kind] += 1
        last = end
    out.append(text[last:])
    return "".join(out)


def _profile_patterns(profile: Profile) -> list[tuple[str, re.Pattern[str]]]:
    patterns: list[tuple[str, re.Pattern[str]]] = []
    if profile.name:
        for part in _fold(profile.name).split():
            if len(part) >= 3 and part.lower() not in _NAME_STOPWORDS:
                patterns.append(("conta_nome", re.compile(rf"\b{re.escape(part)}\b", re.IGNORECASE)))
    if profile.email:
        patterns.append(("conta_email", re.compile(re.escape(_fold(profile.email)), re.IGNORECASE)))
    if profile.birth_date:
        d = profile.birth_date
        forms = {
            d.strftime("%d/%m/%Y"),
            d.strftime("%d/%m/%y"),
            d.isoformat(),
            d.strftime("%d.%m.%Y"),
            d.strftime("%d-%m-%Y"),
        }
        for form in forms:
            patterns.append(("conta_nascimento", re.compile(rf"(?<!\d){re.escape(form)}(?!\d)")))
    return patterns


def mask(text: str, extra: Iterable[tuple[str, re.Pattern[str]]], report: Report) -> str:
    folded = _fold(text)
    spans: list[tuple[int, int, str]] = []
    for kind, pattern in (*PATTERNS, *extra):
        spans.extend((m.start(), m.end(), kind) for m in pattern.finditer(folded))
    return _apply(text, spans, report)


def starts_with_analyte(text: str, names: frozenset[str], line: str = "") -> bool:
    """O segmento começa com um nome do catálogo? Nomes curtos ("K", "Na", "HCM") só contam se houver número no
    próprio segmento ou em outro da mesma linha (`line`)."""
    tokens = normalize_name(text).split()
    for size in range(min(6, len(tokens)), 0, -1):
        candidate = " ".join(tokens[:size])
        if candidate in names:
            return len(candidate) >= 4 or any(ch.isdigit() for ch in text + line)
    return False


def _same_line(page: Page, segment: Segment) -> str:
    mid = (segment.top + segment.bottom) / 2
    return " ".join(
        s.text for s in page.segments if s is not segment and abs((s.top + s.bottom) / 2 - mid) <= LINE_TOLERANCE
    )


def results_start(page: Page, names: frozenset[str]) -> float | None:
    """Onde o cabeçalho acaba; `None` se a página não tem nenhum analito (a página inteira é tratada como cabeçalho).

    É a última linha de identificação (rótulo ou data de coleta) acima do primeiro segmento que começa com um analito,
    ou esse segmento, se não houver rótulo acima. Assim, quando o OCR lê mal o nome do primeiro exame, os exames
    seguintes não são descartados junto com o cabeçalho.
    """
    tops = [s.top for s in page.segments if starts_with_analyte(s.text, names, _same_line(page, s))]
    if not tops:
        return None
    first = min(tops)
    marks = [
        s.bottom
        for s in page.segments
        if s.top < first and (LABEL.match(_fold(s.text)) or HEADER_KEEP.match(_fold(s.text)))
    ]
    return min(first, max(marks)) if marks else first


def deidentify(pages: Iterable[Page], profile: Profile, catalog: Catalog) -> tuple[list[CleanPage], Report]:
    names = frozenset(catalog.name_index())
    extra = _profile_patterns(profile)
    report = Report()
    out = []
    for page in pages:
        start = results_start(page, names)
        kept: list[CleanSegment] = []
        for index, segment in enumerate(page.segments):
            folded = _fold(segment.text)
            in_header = start is None or segment.top < start - 1
            if in_header and not _header_allowed(page, index, segment, folded):
                report.dropped_header += 1
                continue
            if LABEL.match(folded):
                report.dropped_labels += 1
                continue
            kept.append(CleanSegment(index, mask(segment.text, extra, report), segment.top, segment.x0, segment.bottom))
        out.append(CleanPage(page.number, tuple(kept)))
    return out, report


def _header_allowed(page: Page, index: int, segment: Segment, folded: str) -> bool:
    if HEADER_KEEP.match(folded):
        return True
    # O nome do laboratório: a primeira linha da primeira página.
    return page.number == 1 and index == 0 and not LABEL.match(folded)
