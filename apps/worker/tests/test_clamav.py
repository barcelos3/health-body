"""Cliente do clamd: contra o ClamAV real (EICAR) e contra servidores falsos (fora do ar, resposta estranha)."""

import socket
import threading
from collections.abc import Iterator

import pdfs
import pytest
from conftest import CLAMAV, REQUIRE_CLAMAV

from health_body_worker.clamav import AntivirusUnavailableError, ping, scan


@pytest.fixture
def clamd() -> tuple[str, int]:
    if not ping(host=CLAMAV[0], port=CLAMAV[1]):
        if REQUIRE_CLAMAV:
            pytest.fail(f"HB_REQUIRE_CLAMAV=1, mas o clamd não responde em {CLAMAV[0]}:{CLAMAV[1]}")
        pytest.skip("sem ClamAV: rode `make up-av`")
    return CLAMAV


def test_eicar_e_detectado_e_laudo_passa(clamd: tuple[str, int]) -> None:
    host, port = clamd
    infected = scan(pdfs.eicar(), host=host, port=port, timeout=30)
    assert not infected.clean and infected.signature and "Eicar" in infected.signature
    assert scan(pdfs.laudo(), host=host, port=port, timeout=30).clean
    # Arquivo maior que um pedaço do protocolo (64 KiB).
    assert scan(pdfs.laudo() * 40, host=host, port=port, timeout=30).clean


def test_antivirus_fora_do_ar_nao_e_arquivo_limpo() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    with pytest.raises(AntivirusUnavailableError):
        scan(b"x", host="127.0.0.1", port=free, timeout=2)
    assert not ping(host="127.0.0.1", port=free, timeout=1)


@pytest.fixture
def fake_clamd() -> Iterator[tuple[list[bytes], int]]:
    replies: list[bytes] = []
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()

    def serve() -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                conn.recv(65536)
                conn.sendall(replies.pop(0) if replies else b"")

    threading.Thread(target=serve, daemon=True).start()
    yield replies, server.getsockname()[1]
    server.close()


@pytest.mark.parametrize("reply", [b"INSTREAM size limit exceeded. ERROR\0", b""])
def test_resposta_estranha_do_clamd_e_falha(fake_clamd: tuple[list[bytes], int], reply: bytes) -> None:
    replies, port = fake_clamd
    replies.append(reply)
    with pytest.raises(AntivirusUnavailableError):
        scan(b"x", host="127.0.0.1", port=port, timeout=2)
