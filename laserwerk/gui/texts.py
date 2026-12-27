""
from __future__ import annotations

import json
import os
import re
import weakref

LANG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lang")
REFERENCE = "de"
_CAT: dict[str, dict] = {}
_BOUND: list = []            # (weakref to object, key, property, values)
_PLACE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)[^}]*\}")


def languages() -> list[str]:
    """Codes of all catalogue files, the reference first."""
    try:
        codes = sorted(f[:-5] for f in os.listdir(LANG_DIR) if f.endswith(".json"))
    except OSError:
        codes = []
    return [REFERENCE] + [c for c in codes if c != REFERENCE]


def catalogue(code: str) -> dict:
    if code not in _CAT:
        try:
            with open(os.path.join(LANG_DIR, code + ".json"), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        _CAT[code] = {k: v for k, v in data.items() if not k.startswith("_")}
    return _CAT[code]


def reload():
    _CAT.clear()
    _OWNED.clear()


def current() -> str:
    """The language of the interface (one source of truth: i18n_de.LANGUAGE, set by MainWindow.set_language)."""
    try:
        from . import i18n_de
        return i18n_de.LANGUAGE or REFERENCE
    except Exception:  # noqa: BLE001 - texts must work without the widgets module
        return REFERENCE


def _pick(value, n):
    if isinstance(value, dict):
        return value.get("one" if n == 1 else "other") or value.get("other") or next(iter(value.values()), "")
    return value


def num(value, digits: int = 2) -> str:
    """A number for a sentence: no trailing zeros, with the decimal comma in German ("0,5")."""
    s = f"{float(value):.{digits}f}"
    if float(s) == 0 and digits == 2:                   # a small difference is not none
        s = f"{float(value):.3f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    s = "0" if s == "-0" else s
    return s.replace(".", ",") if current() == "de" else s


def duration(seconds) -> str:
    """How long something takes, as people say it: "geschätzt unter 1 Minute", "etwa 3 Minuten", "etwa 2 Std. 5 Min."."""
    if float(seconds) < 60:
        return t("time.under_minute")
    n = int(round(float(seconds) / 60.0))
    return t("time.minutes", n=n) if n < 90 else t("time.hours", h=n // 60, m=n % 60)


def t(key: str, lang: str | None = None, **values) -> str:
    """The text of ``key`` in the current (or the given) language; German when the language lacks it."""
    code = lang or current()
    value = catalogue(code).get(key)
    if value is None:
        value = catalogue(REFERENCE).get(key)
    if value is None:
        return key                                  # a missing key is a bug; tests/test_texts.py finds it
    text = _pick(value, values.get("n"))
    if values:
        try:
            text = text.format(**values)
        except (KeyError, IndexError, ValueError):
            pass
    return text


def bind(obj, key: str, prop: str = "text", **values):
    """Set a text property of a widget or action from ``key`` now and after every language switch."""
    _apply(obj, key, prop, values)
    if len(_BOUND) > 400:                           # drop bindings of deleted objects now and then
        _BOUND[:] = [b for b in _BOUND if b[0]() is not None]
    _BOUND[:] = [b for b in _BOUND if not (b[0]() is obj and b[2] == prop)]     # a new key replaces the old one
    try:
        obj.setProperty("tx_bound_" + prop, True)
        obj.setProperty("tx_key", key)              # the older after-the-fact translators leave this object alone
    except Exception:  # noqa: BLE001
        pass
    _BOUND.append((weakref.ref(obj), key, prop, values))
    return obj


def _apply(obj, key, prop, values):
    setter = getattr(obj, "set" + prop[0].upper() + prop[1:], None)
    if setter is not None:
        setter(t(key, **values))


_CALLBACKS: list = []


def on_change(owner, fn):
    """Call ``fn()`` after every language switch as long as ``owner`` lives (for texts no property holds:
    table headers, list entries, composed sentences). A bound method of ``owner`` is held weakly, so the
    registration never keeps a closed panel alive."""
    _CALLBACKS[:] = [c for c in _CALLBACKS if c[0]() is not None]
    if getattr(fn, "__self__", None) is not None:
        fn = weakref.WeakMethod(fn)
        call = lambda f=fn: (f() or (lambda: None))()      # noqa: E731 - the method, or nothing once it is gone
    else:
        call = fn
    _CALLBACKS.append((weakref.ref(owner), call))


_OWNED: dict = {}


def owns(text: str, code: str) -> bool:
    """True when ``text`` is a finished text of the catalogue of language ``code``. The older after-the-fact
    translators ask this and leave such a text alone (they turned the German 'Design' into 'Entwurf')."""
    vals = _OWNED.get(code)
    if vals is None:
        vals = set()
        for v in catalogue(code).values():
            vals.update(v.values() if isinstance(v, dict) else (v,))
        _OWNED[code] = vals
    return text in vals


def retranslate():
    """Called after the language changed: every bound object gets its text again; dead objects are dropped."""
    for ref, fn in list(_CALLBACKS):
        if ref() is None:
            continue
        try:
            fn()
        except RuntimeError:                        # the Qt object is already deleted
            pass
    alive = []
    for ref, key, prop, values in _BOUND:
        obj = ref()
        if obj is None:
            continue
        try:
            _apply(obj, key, prop, values)
            alive.append((ref, key, prop, values))
        except RuntimeError:                        # the Qt object is already deleted
            continue
    _BOUND[:] = alive


def placeholders(value) -> set:
    texts = value.values() if isinstance(value, dict) else [value]
    out = set()
    for s in texts:
        out |= set(_PLACE.findall(str(s)))
    return out


def check() -> list[str]:
    """Problems of the catalogues as readable lines (empty list = fine). Runs as a test."""
    out = []
    ref = catalogue(REFERENCE)
    for k, v in ref.items():
        if not _pick(v, 2):
            out.append(f"{REFERENCE}: '{k}' is empty")
    for code in languages()[1:]:
        cat = catalogue(code)
        for k in cat:
            if k not in ref:
                out.append(f"{code}: '{k}' is not in the reference ({REFERENCE})")
        for k, v in ref.items():
            if k not in cat:
                out.append(f"{code}: '{k}' is missing")
            elif placeholders(cat[k]) != placeholders(v):
                out.append(f"{code}: '{k}' has other placeholders than the reference")
            elif isinstance(v, dict) != isinstance(cat[k], dict):
                out.append(f"{code}: '{k}' is plural in one language only")
    return out
