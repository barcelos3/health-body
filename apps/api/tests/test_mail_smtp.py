"""Envio real por SMTP contra o Mailpit (docker compose local; serviço do job no CI)."""

import uuid

import httpx2

from health_body_api.config import Settings
from health_body_api.mail import SmtpMailer, verification_email


async def test_mensagem_chega_ao_mailpit_com_o_link(mailpit: tuple[str, str, str]) -> None:
    api_url, host, port = mailpit
    settings = Settings(_env_file=None, smtp_host=host, smtp_port=int(port), web_base_url="https://app.exemplo.test")
    to = f"smtp-{uuid.uuid4().hex[:10]}@exemplo.test"
    await SmtpMailer(settings).send(verification_email(settings, to, f"{uuid.uuid4()}.segredo-de-teste"))

    async with httpx2.AsyncClient() as http:
        found = (await http.get(f"{api_url}/api/v1/search", params={"query": f"to:{to}"})).json()
        assert found["messages_count"] == 1, found
        message = (await http.get(f"{api_url}/api/v1/message/{found['messages'][0]['ID']}")).json()
    assert message["Subject"] == "Confirme seu e-mail no Health Body"
    assert "https://app.exemplo.test/verificar-email#token=" in message["Text"]
    assert "https://app.exemplo.test/verificar-email#token=" in message["HTML"]
    assert len(message["To"]) == 1
