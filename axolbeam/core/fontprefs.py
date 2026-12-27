"""Schrift-Favoriten, zuletzt benutzte und ausgeblendete Schriften (Font Manager).

Gespeichert in QSettings (Schluessel fonts/favorites, fonts/recent, fonts/hidden, je als JSON-Liste).
Favoriten stehen oben in der Schriftliste, danach die zuletzt benutzten.
"""
from __future__ import annotations

import json

RECENT_MAX = 8


def _settings():
    from .usersettings import settings
    return settings()


def _load(key: str) -> list[str]:
    try:
        v = json.loads(str(_settings().value("fonts/" + key, "[]") or "[]"))
    except (ValueError, TypeError):
        return []
    return [str(x) for x in v] if isinstance(v, list) else []


def _save(key: str, items: list[str]) -> None:
    st = _settings()
    st.setValue("fonts/" + key, json.dumps(items, ensure_ascii=False))
    st.sync()


def favorites() -> list[str]:
    return sorted(_load("favorites"), key=str.casefold)


def is_favorite(name: str) -> bool:
    return name in _load("favorites")


def set_favorite(name: str, on: bool) -> None:
    cur = [n for n in _load("favorites") if n != name]
    if on:
        cur.append(name)
    _save("favorites", cur)


def toggle_favorite(name: str) -> bool:
    on = not is_favorite(name)
    set_favorite(name, on)
    return on


def hidden() -> set[str]:
    return set(_load("hidden"))


def set_hidden(name: str, on: bool) -> None:
    cur = [n for n in _load("hidden") if n != name]
    if on:
        cur.append(name)
    _save("hidden", cur)


def recent() -> list[str]:
    return _load("recent")


def add_recent(name: str) -> None:
    if not name:
        return
    cur = [n for n in _load("recent") if n != name]
    cur.insert(0, name)
    _save("recent", cur[:RECENT_MAX])


def ordered(all_names: list[str], keep: str = "") -> tuple[list[str], list[str], list[str]]:
    """(Favoriten, zuletzt benutzt ohne Favoriten, uebrige) - ausgeblendete fehlen, ausser `keep`."""
    have = set(all_names)
    hid = hidden() - {keep}
    fav = [n for n in favorites() if n in have and n not in hid]
    rec = [n for n in recent() if n in have and n not in hid and n not in fav]
    rest = [n for n in all_names if n not in hid and n not in fav and n not in rec]
    return fav, rec, rest
