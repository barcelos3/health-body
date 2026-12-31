"""Envio de e-mail (SMTP) e modelos das mensagens em pt-BR.

As mensagens nunca levam a senha. O link com o token usa o fragmento (`#token=...`): o navegador não
o envia ao servidor nem o repassa em `Referer`, então ele não vai parar em logs de acesso.
"""

import html
from email.message import EmailMessage
from typing import Protocol

import aiosmtplib
import structlog

from health_body_api.config import Settings

_log = structlog.get_logger("mail")


class Mailer(Protocol):
    async def send(self, message: EmailMessage) -> None: ...


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self._s = settings

    async def send(self, message: EmailMessage) -> None:
        s = self._s
        await aiosmtplib.send(
            message,
            hostname=s.smtp_host,
            port=s.smtp_port,
            start_tls=s.smtp_start_tls,
            username=s.smtp_username,
            password=s.smtp_password.get_secret_value() if s.smtp_password else None,
            timeout=10,
        )


async def send_safely(mailer: Mailer, message: EmailMessage) -> None:
    """Envia em segundo plano. Falha de e-mail não pode mudar a resposta da API (nem revelar nada)."""
    try:
        await mailer.send(message)
    except Exception as exc:
        # Sem destinatário no log: só o tipo do erro.
        _log.error("mail_failed", exc_type=type(exc).__name__)


def _build(settings: Settings, to: str, subject: str, text: str, html_body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    message.add_alternative(html_body, subtype="html")
    return message


def _page(title: str, paragraphs: list[str], link: str | None, button: str) -> str:
    body = "".join(f"<p>{html.escape(p)}</p>" for p in paragraphs)
    cta = (
        f'<p><a href="{html.escape(link, quote=True)}" style="background:#0f766e;color:#fff;'
        f'padding:12px 20px;border-radius:999px;text-decoration:none;font-weight:600">{html.escape(button)}</a></p>'
        if link
        else ""
    )
    return (
        '<!doctype html><html lang="pt-BR"><body style="font-family:system-ui,sans-serif;color:#0f172a;'
        f'max-width:520px;margin:auto"><h1 style="font-size:20px">{html.escape(title)}</h1>{body}{cta}'
        '<p style="color:#5f6c80;font-size:12px">Health Body é informativo e não substitui avaliação médica.</p>'
        "</body></html>"
    )


def verification_email(settings: Settings, to: str, token: str) -> EmailMessage:
    link = f"{settings.web_base_url}/verificar-email#token={token}"
    hours = settings.email_verify_ttl_hours
    lines = [
        "Para ativar sua conta no Health Body, confirme este endereço de e-mail.",
        f"O link vale por {hours} horas e só pode ser usado uma vez.",
        "Se você não criou uma conta, ignore esta mensagem: sem a confirmação, ninguém entra com este e-mail.",
    ]
    text = f"{lines[0]}\n\n{link}\n\n{lines[1]}\n{lines[2]}\n"
    return _build(
        settings,
        to,
        "Confirme seu e-mail no Health Body",
        text,
        _page("Confirme seu e-mail", lines, link, "Confirmar e-mail"),
    )


def account_exists_email(settings: Settings, to: str) -> EmailMessage:
    login = f"{settings.web_base_url}/entrar"
    forgot = f"{settings.web_base_url}/esqueci-senha"
    lines = [
        "Alguém tentou criar uma conta no Health Body com este endereço, mas ele já está cadastrado.",
        "Se foi você, entre na sua conta ou redefina a senha. Se não foi, ignore: nada mudou na sua conta.",
    ]
    text = f"{lines[0]}\n\n{lines[1]}\n\nEntrar: {login}\nRedefinir senha: {forgot}\n"
    return _build(
        settings,
        to,
        "Tentativa de cadastro com seu e-mail",
        text,
        _page("Você já tem uma conta", lines, login, "Entrar"),
    )


def lockout_email(settings: Settings, to: str, minutes: int) -> EmailMessage:
    forgot = f"{settings.web_base_url}/esqueci-senha"
    lines = [
        "Houve várias tentativas de entrar na sua conta do Health Body com a senha errada. "
        f"Por segurança, bloqueamos novas tentativas por {minutes} minuto(s).",
        "Se foi você, espere o prazo e tente de novo, ou redefina a senha. "
        "Se não foi, redefina a senha agora: ela é a sua defesa.",
    ]
    text = f"{lines[0]}\n\n{lines[1]}\n\nRedefinir senha: {forgot}\n"
    return _build(
        settings,
        to,
        "Tentativas de acesso à sua conta",
        text,
        _page("Bloqueio temporário de acesso", lines, forgot, "Redefinir senha"),
    )


def password_reset_email(settings: Settings, to: str, token: str) -> EmailMessage:
    link = f"{settings.web_base_url}/nova-senha#token={token}"
    minutes = settings.password_reset_ttl_minutes
    lines = [
        "Recebemos um pedido para redefinir a senha da sua conta no Health Body.",
        f"O link vale por {minutes} minutos e só pode ser usado uma vez. "
        "Ao redefinir, todos os aparelhos saem da conta.",
        "Se não foi você, ignore esta mensagem: a senha atual continua valendo.",
    ]
    text = f"{lines[0]}\n\n{link}\n\n{lines[1]}\n{lines[2]}\n"
    return _build(
        settings,
        to,
        "Redefina sua senha do Health Body",
        text,
        _page("Redefinir senha", lines, link, "Escolher nova senha"),
    )


def password_changed_email(settings: Settings, to: str) -> EmailMessage:
    forgot = f"{settings.web_base_url}/esqueci-senha"
    lines = [
        "A senha da sua conta no Health Body acabou de ser alterada e todos os aparelhos saíram da conta.",
        "Se foi você, não precisa fazer nada. "
        "Se não foi, redefina a senha agora e revise a verificação em duas etapas.",
    ]
    text = f"{lines[0]}\n\n{lines[1]}\n\nRedefinir senha: {forgot}\n"
    return _build(
        settings,
        to,
        "Sua senha do Health Body foi alterada",
        text,
        _page("Senha alterada", lines, forgot, "Redefinir senha"),
    )


_MFA_EVENTS = {
    "enabled": (
        "Verificação em duas etapas ativada",
        "A verificação em duas etapas foi ativada na sua conta do Health Body. "
        "A partir de agora, o login pede um código do app autenticador.",
    ),
    "disabled": (
        "Verificação em duas etapas desativada",
        "A verificação em duas etapas foi desativada na sua conta do Health Body. Agora só a senha protege a conta.",
    ),
    "codes": (
        "Novos códigos de recuperação",
        "Novos códigos de recuperação foram gerados na sua conta do Health Body. Os anteriores deixaram de funcionar.",
    ),
}


def mfa_change_email(settings: Settings, to: str, event: str) -> EmailMessage:
    """Aviso de mudança no segundo fator (ASVS 6.3.7). Nunca leva códigos nem a chave."""
    title, first = _MFA_EVENTS[event]
    forgot = f"{settings.web_base_url}/esqueci-senha"
    lines = [
        first,
        "Se foi você, não precisa fazer nada. Se não foi, redefina a senha agora e revise a segurança da conta.",
    ]
    text = f"{lines[0]}\n\n{lines[1]}\n\nRedefinir senha: {forgot}\n"
    return _build(settings, to, f"{title} no Health Body", text, _page(title, lines, forgot, "Redefinir senha"))


def export_ready_email(settings: Settings, to: str, hours: int) -> EmailMessage:
    """Aviso de exportação pronta (Fase 6, D1). Nenhum dado da pessoa nem link de download: baixar exige entrar."""
    link = f"{settings.web_base_url}/perfil/privacidade"
    lines = [
        "A exportação dos seus dados no Health Body está pronta.",
        f"Para baixar, entre na sua conta e abra Privacidade. O arquivo fica disponível por {hours} horas.",
        "Se você não pediu, troque a senha e encerre as outras sessões na tela Segurança.",
    ]
    text = f"{lines[0]}\n\n{lines[1]}\n\n{link}\n\n{lines[2]}\n"
    return _build(
        settings, to, "Sua exportação está pronta", text, _page("Exportação pronta", lines, link, "Abrir Privacidade")
    )


def account_deleted_email(settings: Settings, to: str) -> EmailMessage:
    """Confirmação da exclusão da conta (Fase 6, D2), para o endereço guardado antes de apagar. Sem link de entrada."""
    lines = [
        "Atendemos o seu pedido: a sua conta no Health Body e todos os seus dados foram excluídos.",
        "A chave que protegia os seus arquivos foi destruída, então nenhuma cópia deles pode mais ser lida. As cópias "
        "de segurança do sistema são apagadas em até 30 dias.",
        "Se você não pediu a exclusão, responda a este e-mail para falar com a gente.",
    ]
    text = "\n\n".join(lines) + "\n"
    return _build(settings, to, "Sua conta no Health Body foi excluída", text, _page("Conta excluída", lines, None, ""))
