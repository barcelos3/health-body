"""Em que etapa da leitura um documento está (D12 da Fase 5), para a tela mostrar "Etapa 3 de 5 · Extraindo os
resultados" sem porcentagem inventada. Vem do estado do documento e do último evento `read` que o worker gravou em
`processing_events` (`started`, `ocr`, `extracting`, `analyzing`)."""

from typing import Literal

ReadingStep = Literal["checking", "reading_text", "reading_scans", "extracting", "analyzing"]

# Último evento `read` gravado no documento, na mesma consulta que lê o documento.
LAST_READ_EVENT = (
    "(SELECT e.status FROM processing_events e WHERE e.document_id = documents.id AND e.stage = 'read' "
    "ORDER BY e.id DESC LIMIT 1) AS read_event"
)

_BY_EVENT: dict[str, ReadingStep] = {
    "started": "reading_text",
    "ocr": "reading_scans",
    "extracting": "extracting",
    "analyzing": "analyzing",
}


def reading_step(status: str, read_event: str | None) -> ReadingStep | None:
    """`checking` enquanto o antivírus confere; na leitura, a etapa do último evento; fora disso, `None`."""
    if status in ("uploaded", "scanning"):
        return "checking"
    if status == "extracting":
        return _BY_EVENT.get(read_event or "", "reading_text")
    return None
