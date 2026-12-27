"""Validação do PDF (decisão D7 da Fase 2), feita fora do processo do worker.

`inspect()` é pura e roda dentro do subprocesso; `inspect_isolated()` abre esse subprocesso com:
- ambiente vazio (nenhuma variável HB_*, então nada de chaves, senhas nem endereços);
- teto de memória, de CPU e de tempo, e nenhuma gravação em disco (RLIMIT_FSIZE = 0), aplicados pelo próprio
  subprocesso antes de ler o arquivo (sem `preexec_fn`, que não é seguro com threads);
- o arquivo pela entrada padrão e a resposta em uma linha JSON pela saída.
Se o subprocesso morrer (limite estourado, PDF que trava a biblioteca), o arquivo é recusado como ilegível.
Na Fase 7 o mesmo subprocesso vira um contêiner sem rede e sem privilégios.
"""

import io
import json
import os
import resource
import subprocess
import sys
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject, PdfObject

# Nomes que indicam conteúdo que executa ou embute algo: laudos de laboratório não precisam de nada disso.
_ACTIVE = frozenset(
    {"/JS", "/JavaScript", "/Launch", "/EmbeddedFile", "/EmbeddedFiles", "/XFA", "/RichMedia", "/SubmitForm"}
)


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str | None = None  # um dos REJECT_REASONS do banco
    pages: int | None = None


def _has_active_content(root: PdfObject, budget: int) -> bool:
    """Percorre o grafo de objetos a partir do catálogo procurando chaves ou valores de `_ACTIVE`."""
    seen: set[tuple[int, int]] = set()
    stack: list[PdfObject] = [root]
    visited = 0
    while stack:
        node = stack.pop()
        if isinstance(node, IndirectObject):
            ref = (node.idnum, node.generation)
            if ref in seen:
                continue
            seen.add(ref)
            resolved = node.get_object()
            if resolved is None:
                continue
            node = resolved
        visited += 1
        if visited > budget:
            raise ValueError("PDF com objetos demais")
        if isinstance(node, DictionaryObject):
            for key, value in node.items():
                if key in _ACTIVE or (isinstance(value, NameObject) and value in _ACTIVE):
                    return True
                stack.append(value)
        elif isinstance(node, ArrayObject):
            stack.extend(node)
    return False


def inspect(data: bytes, *, max_pages: int, max_objects: int = 200_000) -> Verdict:
    if not data.startswith(b"%PDF-"):
        return Verdict(False, "not_pdf")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            return Verdict(False, "encrypted")
        pages = len(reader.pages)
        if pages == 0:
            return Verdict(False, "corrupted")
        if pages > max_pages:
            return Verdict(False, "too_many_pages", pages)
        if _has_active_content(reader.trailer, max_objects):
            return Verdict(False, "active_content", pages)
    except Exception:
        return Verdict(False, "corrupted")
    return Verdict(True, None, pages)


def _limits(memory_mb: int, cpu_seconds: int) -> None:
    resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def inspect_isolated(
    data: bytes,
    *,
    max_pages: int,
    max_objects: int = 200_000,
    memory_mb: int = 512,
    cpu_seconds: int = 20,
    timeout: float = 30.0,
) -> Verdict:
    command = [
        sys.executable,
        "-I",  # modo isolado: ignora PYTHON* do ambiente e o site do usuário
        "-m",
        "health_body_worker.inspect_pdf",
        str(max_pages),
        str(max_objects),
        str(memory_mb),
        str(cpu_seconds),
    ]
    try:
        done = subprocess.run(  # noqa: S603 - comando fixo, sem shell; o PDF vai pela entrada padrão
            command,
            input=data,
            capture_output=True,
            timeout=timeout,
            env={"PATH": os.defpath, "LANG": "C.UTF-8"},
            cwd="/",
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Verdict(False, "corrupted")
    if done.returncode != 0:
        return Verdict(False, "corrupted")
    try:
        answer = json.loads(done.stdout.decode().strip().splitlines()[-1])
        return Verdict(bool(answer["ok"]), answer.get("reason"), answer.get("pages"))
    except (ValueError, KeyError, IndexError):
        return Verdict(False, "corrupted")


def _main() -> None:
    max_pages, max_objects, memory_mb, cpu_seconds = (int(v) for v in sys.argv[1:5])
    # Os limites valem antes de ler o primeiro byte do PDF (e o processo só pode baixá-los, nunca subir).
    _limits(memory_mb, cpu_seconds)
    verdict = inspect(sys.stdin.buffer.read(), max_pages=max_pages, max_objects=max_objects)
    sys.stdout.write(json.dumps({"ok": verdict.ok, "reason": verdict.reason, "pages": verdict.pages}) + "\n")


if __name__ == "__main__":
    _main()
