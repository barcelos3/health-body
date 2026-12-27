"""Descrição curta do dispositivo para a lista de sessões ("Chrome no Linux"). Nunca guarda o User-Agent inteiro."""

import re

_BROWSERS = [("Edge", r"Edg/"), ("Firefox", r"Firefox/"), ("Chrome", r"Chrome/|CriOS/"), ("Safari", r"Safari/")]
_SYSTEMS = [
    ("iPhone", r"iPhone"),
    ("iPad", r"iPad"),
    ("Android", r"Android"),
    ("Windows", r"Windows"),
    ("macOS", r"Macintosh|Mac OS X"),
    ("Linux", r"Linux|X11"),
]


def device_label(user_agent: str | None) -> str:
    ua = (user_agent or "")[:300]
    browser = next((name for name, pattern in _BROWSERS if re.search(pattern, ua)), None)
    system = next((name for name, pattern in _SYSTEMS if re.search(pattern, ua)), None)
    if browser and system:
        return f"{browser} no {system}"
    return browser or system or "Dispositivo desconhecido"
