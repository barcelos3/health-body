"""Teste de fumaça do ambiente local (`make smoke`, com o `make dev` rodando em outro terminal).

Faz pelo web (http://localhost:3000/api, como o navegador) o caminho de uma pessoa nova: cadastro, confirmação do
e-mail pelo Mailpit, login, envio de um laudo SINTÉTICO direto ao armazenamento e a espera até ele ser guardado
(validação e antivírus no worker). Cada execução cria uma conta nova `fumaca-<hora>@example.com`.

Só usa a biblioteca padrão do Python.
"""

import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = "http://localhost:3000"
API = f"{WEB}/api/v1"
MAILPIT = "http://127.0.0.1:8125"
PASSWORD = "uma frase longa de teste para o ambiente local"
LAUDO = ROOT / "tests" / "fixtures" / "pdfs" / "vida-clara-tabela-2026-12-12.pdf"
HEADERS = {"content-type": "application/json", "x-requested-with": "health-body", "origin": WEB}


def call(method: str, url: str, body: object = None, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={**HEADERS, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        raw = error.read()
        return error.code, json.loads(raw) if raw.startswith(b"{") else {"raw": raw[:200].decode(errors="replace")}


def step(text: str) -> None:
    print(f"· {text}", flush=True)


def fail(text: str) -> int:
    print(f"FALHOU: {text}", file=sys.stderr)
    return 1


def mail_token(to: str) -> str | None:
    for _ in range(40):
        query = urllib.parse.quote(f'to:"{to}"')
        with urllib.request.urlopen(f"{MAILPIT}/api/v1/search?query={query}", timeout=10) as r:
            messages = json.load(r).get("messages", [])
        for m in messages:
            with urllib.request.urlopen(f"{MAILPIT}/api/v1/message/{m['ID']}", timeout=10) as r:
                found = re.search(r"#token=(\S+)", json.load(r).get("Text", ""))
            if found:
                return found.group(1)
        time.sleep(0.5)
    return None


def main() -> int:
    consent = json.loads((ROOT / "apps" / "web" / "src" / "content" / "consent.json").read_text(encoding="utf-8"))
    email = f"fumaca-{time.strftime('%Y%m%d%H%M%S')}@example.com"  # domínio reservado (RFC 2606); o validador recusa .test

    step(f"cadastro de {email}")
    status, body = call(
        "POST",
        f"{API}/auth/register",
        {
            "email": email,
            "password": PASSWORD,
            "display_name": "Pessoa de Teste",
            "birth_date": "1988-03-14",
            "accept_terms": True,
            "accept_health_data": True,
            "terms_version": consent["terms"]["version"],
            "health_data_version": consent["health_data"]["version"],
        },
    )
    if status != 202:
        return fail(f"cadastro respondeu {status} {body}")

    step("confirmação do e-mail pelo Mailpit")
    token = mail_token(email)
    if token is None:
        return fail("o e-mail de confirmação não chegou ao Mailpit (http://127.0.0.1:8125)")
    status, body = call("POST", f"{API}/auth/verify-email", {"token": token})
    if status != 200:
        return fail(f"confirmação respondeu {status} {body}")

    step("login")
    status, body = call("POST", f"{API}/auth/login", {"email": email, "password": PASSWORD})
    if status != 200 or "access_token" not in body:
        return fail(f"login respondeu {status} {body}")
    auth = {"authorization": f"Bearer {body['access_token']}"}

    step(f"envio de {LAUDO.name} (laudo sintético)")
    data = LAUDO.read_bytes()
    status, body = call(
        "POST",
        f"{API}/documents",
        {"filename": LAUDO.name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        auth,
    )
    if status != 201:
        return fail(f"registro do envio respondeu {status} {body}")
    document, upload = body["document"], body["upload"]
    put = urllib.request.Request(upload["url"], data=data, method="PUT", headers=upload["headers"])
    with urllib.request.urlopen(put, timeout=60) as r:
        if r.status != 200:
            return fail(f"armazenamento respondeu {r.status}")
    status, body = call("POST", f"{API}/documents/{document['id']}/complete", None, auth)
    if status != 200:
        return fail(f"conclusão do envio respondeu {status} {body}")

    step("esperando o worker validar, passar no antivírus e guardar")
    for _ in range(120):
        status, body = call("GET", f"{API}/documents/{document['id']}", None, auth)
        if body.get("status") in {"stored", "rejected"}:
            break
        time.sleep(0.5)
    if body.get("status") != "stored":
        return fail(f"o documento ficou em {body.get('status')} ({body.get('reject_reason')}); o worker e o ClamAV estão no ar?")

    # A senha não é impressa (nem a de teste): ela está na constante PASSWORD deste arquivo.
    print(f"\nok: o ambiente local funciona. Para entrar com a conta criada: {WEB}/entrar, e-mail {email}")
    print("e a senha de teste da constante PASSWORD em scripts/smoke_local.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
