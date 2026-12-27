"""Cliente mínimo do clamd (protocolo INSTREAM): manda o arquivo em pedaços e lê o veredito.

Antivírus fora do ar não é "arquivo limpo": o worker tenta de novo mais tarde e nada é guardado sem verificação.
"""

import socket
import struct
from dataclasses import dataclass

_CHUNK = 64 * 1024


class AntivirusUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class ScanResult:
    clean: bool
    signature: str | None = None


def scan(data: bytes, *, host: str, port: int, timeout: float) -> ScanResult:
    try:
        with socket.create_connection((host, port), timeout=timeout) as conn:
            conn.sendall(b"zINSTREAM\0")
            for start in range(0, len(data), _CHUNK):
                chunk = data[start : start + _CHUNK]
                conn.sendall(struct.pack("!L", len(chunk)) + chunk)
            conn.sendall(struct.pack("!L", 0))
            reply = b""
            while not reply.endswith(b"\0"):
                part = conn.recv(4096)
                if not part:
                    break
                reply += part
    except OSError as exc:
        raise AntivirusUnavailableError(str(exc)) from exc
    text = reply.rstrip(b"\0").decode(errors="replace").strip()
    if text.endswith("OK"):
        return ScanResult(True)
    if text.endswith("FOUND"):
        # "stream: Eicar-Test-Signature FOUND"
        return ScanResult(False, text.removeprefix("stream:").removesuffix("FOUND").strip())
    raise AntivirusUnavailableError(f"resposta inesperada do clamd: {text[:80]}")


def ping(*, host: str, port: int, timeout: float = 5.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout) as conn:
            conn.sendall(b"zPING\0")
            return conn.recv(16).startswith(b"PONG")
    except OSError:
        return False
