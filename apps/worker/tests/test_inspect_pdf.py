"""Validação do PDF: o que passa e o que é recusado, dentro e fora do subprocesso isolado."""

import subprocess
from pathlib import Path
from typing import Any

import pdfs
import pytest

from health_body_worker.inspect_pdf import Verdict, inspect, inspect_isolated


def test_laudos_sinteticos_passam_com_o_numero_de_paginas() -> None:
    for path in sorted(pdfs.FIXTURES.glob("*.pdf")):
        verdict = inspect(path.read_bytes(), max_pages=100)
        assert verdict.ok and verdict.pages and verdict.pages >= 1, path.name


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"\xff\xd8\xff\xe0 uma foto renomeada para .pdf", "not_pdf"),
        (b"lixo antes %PDF-1.7\n", "not_pdf"),
        (b"%PDF-1.7\n isto nao e um pdf de verdade", "corrupted"),
        (pdfs.encrypted(), "encrypted"),
        (pdfs.with_javascript(), "active_content"),
        (pdfs.with_attachment(), "active_content"),
        (pdfs.with_launch_action(), "active_content"),
        (pdfs.blank_pages(11), "too_many_pages"),
    ],
)
def test_recusas(data: bytes, reason: str) -> None:
    verdict = inspect(data, max_pages=10)
    assert (verdict.ok, verdict.reason) == (False, reason)


def test_pdf_com_objetos_demais_e_ilegivel() -> None:
    assert inspect(pdfs.laudo(), max_pages=10, max_objects=3) == Verdict(False, "corrupted")


def test_no_subprocesso_o_resultado_e_o_mesmo() -> None:
    ok = inspect_isolated(pdfs.laudo(), max_pages=10)
    assert ok.ok and ok.pages == inspect(pdfs.laudo(), max_pages=10).pages
    assert inspect_isolated(pdfs.with_javascript(), max_pages=10) == Verdict(False, "active_content", ok.pages)
    assert inspect_isolated(pdfs.blank_pages(11), max_pages=10).reason == "too_many_pages"


def test_limites_do_subprocesso_valem_de_verdade() -> None:
    """Num processo filho: depois de `apply_limits`, alocar além do teto falha e gravar arquivo é proibido."""
    import sys

    probe = (
        "import resource, sys\n"
        "from health_body_worker.isolation import apply_limits\n"
        "apply_limits(256, 5)\n"
        "assert resource.getrlimit(resource.RLIMIT_FSIZE) == (0, 0)\n"
        "try:\n"
        "    bytearray(512 * 1024 * 1024)\n"
        "    sys.exit(3)\n"
        "except MemoryError:\n"
        "    pass\n"
        "try:\n"
        "    open('/tmp/hb-limite-teste', 'wb', buffering=0).write(b'x')\n"
        "    sys.exit(4)\n"
        "except OSError:\n"
        "    pass\n"
    )
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, check=False)  # noqa: S603
    Path("/tmp/hb-limite-teste").unlink(missing_ok=True)  # noqa: S108
    assert done.returncode == 0, done.stderr.decode()


def test_subprocesso_lento_demais_recusa_o_arquivo() -> None:
    assert inspect_isolated(pdfs.laudo(), max_pages=10, timeout=0.001) == Verdict(False, "corrupted")


def test_estrutura_gigante_e_recusada() -> None:
    import io

    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, NameObject, NumberObject

    writer = PdfWriter()
    writer.add_blank_page(width=10, height=10)
    writer._root_object[NameObject("/Grande")] = writer._add_object(ArrayObject([NumberObject(7)] * 2_000_000))
    out = io.BytesIO()
    writer.write(out)
    assert inspect_isolated(out.getvalue(), max_pages=10, max_objects=10**9) == Verdict(False, "corrupted")


def test_subprocesso_nao_recebe_as_variaveis_do_ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.update(kwargs, command=command)
        return subprocess.CompletedProcess(command, 0, stdout=b'{"ok": true, "reason": null, "pages": 2}\n')

    monkeypatch.setenv("HB_STORAGE_KEK", "segredo-que-nao-pode-vazar")
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert inspect_isolated(b"%PDF-", max_pages=10, memory_mb=256, cpu_seconds=5) == Verdict(True, None, 2)
    assert not any(k.startswith("HB_") for k in seen["env"])
    assert "-I" in seen["command"] and seen["command"][-2:] == ["256", "5"]
    assert seen["input"] == b"%PDF-" and seen["cwd"] == "/"


@pytest.mark.parametrize("stdout", [b"", b"nao e json\n", b'{"sem": "ok"}\n'])
def test_resposta_estranha_do_subprocesso_recusa(monkeypatch: pytest.MonkeyPatch, stdout: bytes) -> None:
    monkeypatch.setattr(subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, stdout=stdout))
    assert inspect_isolated(b"%PDF-", max_pages=10) == Verdict(False, "corrupted")


def test_main_le_a_entrada_e_responde_uma_linha_json(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import json
    import sys

    from health_body_worker import inspect_pdf

    applied: list[tuple[int, int]] = []
    monkeypatch.setattr(inspect_pdf, "apply_limits", lambda m, c: applied.append((m, c)))
    monkeypatch.setattr(sys, "argv", ["inspect_pdf", "10", "1000", "256", "5"])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(pdfs.laudo())))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    inspect_pdf._main()
    assert applied == [(256, 5)]
    assert json.loads(out.getvalue()) == {"ok": True, "reason": None, "pages": 1}


def test_processo_que_termina_com_erro_recusa(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, -9, stdout=b""))
    assert inspect_isolated(b"%PDF-", max_pages=10) == Verdict(False, "corrupted")
