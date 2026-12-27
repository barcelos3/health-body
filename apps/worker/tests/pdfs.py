"""PDFs de teste: os laudos sintéticos do repositório e variações montadas com o pypdf (nada real)."""

import io
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.actions import JavaScript
from pypdf.generic import DictionaryObject, NameObject, TextStringObject

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "pdfs"


def laudo(name: str = "vida-clara-tabela-2026-12-12.pdf") -> bytes:
    return (FIXTURES / name).read_bytes()


def _write(writer: PdfWriter) -> bytes:
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _clone(data: bytes) -> PdfWriter:
    return PdfWriter(clone_from=PdfReader(io.BytesIO(data)))


def encrypted() -> bytes:
    writer = _clone(laudo())
    writer.encrypt("senha-de-teste")
    return _write(writer)


def with_javascript() -> bytes:
    writer = _clone(laudo())
    writer.add_open_action(JavaScript("app.alert('teste');"))
    return _write(writer)


def with_attachment() -> bytes:
    writer = _clone(laudo())
    writer.add_attachment("anexo.txt", b"conteudo sintetico")
    return _write(writer)


def with_launch_action() -> bytes:
    writer = _clone(laudo())
    action = DictionaryObject({NameObject("/S"): NameObject("/Launch"), NameObject("/F"): TextStringObject("calc.exe")})
    writer._root_object[NameObject("/OpenAction")] = action
    return _write(writer)


def blank_pages(count: int) -> bytes:
    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=595, height=842)
    return _write(writer)


# Assinatura de teste do EICAR (inofensiva, reconhecida por todo antivírus), montada em tempo de execução para não
# ficar no repositório (o gitleaks e o próprio antivírus acusariam o arquivo).
def eicar() -> bytes:
    parts = ["X5O!P%@AP[4\\PZX54(P^)7CC)7}$", "EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"]
    return "".join(parts).encode()
