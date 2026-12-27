"""Idade mínima. A data de nascimento é declarada pela pessoa; aqui só se confere a regra."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

OLDEST_BIRTH = date(1900, 1, 1)


def today_in(timezone: str | None) -> date:
    return datetime.now(ZoneInfo(timezone) if timezone else UTC).date()


def age_on(birth: date, today: date) -> int:
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def birth_date_error(birth: date, today: date, min_age: int) -> str | None:
    """Código do erro, ou None se a data é aceita. Quem nasceu em 29/02 faz aniversário em 01/03 nos anos comuns."""
    if not OLDEST_BIRTH <= birth <= today:
        return "out_of_range"
    if age_on(birth, today) < min_age:
        return "underage"
    return None
