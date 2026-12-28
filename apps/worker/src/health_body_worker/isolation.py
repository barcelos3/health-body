"""Subprocesso isolado para ler PDFs que vieram de fora (decisão D7 da Fase 2 e seção 2.1 do plano da Fase 3).

Toda biblioteca que interpreta o conteúdo de um PDF roda aqui, nunca no processo do worker:
- ambiente vazio (nenhuma variável HB_*, então nada de chaves, senhas nem endereços) e `python -I`;
- teto de memória, de CPU, de arquivos abertos e nenhuma gravação em disco (RLIMIT_FSIZE = 0), aplicados pelo próprio
  subprocesso antes de ler o arquivo (sem `preexec_fn`, que não é seguro com threads);
- o arquivo pela entrada padrão e a resposta em JSON pela saída, com tamanho máximo.
Se o subprocesso morrer (limite estourado, PDF que trava a biblioteca), quem chamou recebe `None` e decide o motivo.
Na Fase 7 o mesmo subprocesso vira um contêiner sem rede e sem privilégios.
"""

import json
import os
import resource
import subprocess
import sys
from typing import Any


def apply_limits(memory_mb: int, cpu_seconds: int) -> None:
    """Chamada pelo subprocesso antes de ler o primeiro byte. Os limites só podem baixar depois, nunca subir."""
    resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run_isolated(
    module: str, args: list[str], data: bytes, *, timeout: float, max_output: int = 32 * 1024 * 1024
) -> Any | None:
    """Roda `python -I -m <module> <args>` com `data` na entrada. Devolve o JSON da última linha ou `None` em falha."""
    command = [sys.executable, "-I", "-m", module, *args]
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
        return None
    if done.returncode != 0 or len(done.stdout) > max_output:
        return None
    try:
        return json.loads(done.stdout.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None
