"""Idioma de la interfaz (en/es) sin dependencias externas.

- El inglés es el idioma de origen: `_("English text")` devuelve el mismo texto
  en `en` y la traducción de `src/translations/es.json` en `es` (si falta, cae
  al inglés). Los marcadores son `%(nombre)s` y se pasan como kwargs:
  `_("Hello %(name)s", name=x)`. Sin kwargs no se formatea, así que un "%"
  literal es seguro; con kwargs hay que escribirlo "%%".
- Idioma de la petición: cookie `lang` > cabecera Accept-Language (es* -> es)
  > "en". Se guarda en `flask.g.lang`.
- Los nombres de datos del juego (pokémon, movimientos...) NO pasan por aquí:
  vienen de PokeAPI en columnas `name_es` (ver web.py `localized_name`).
- `scripts/check_translations.py` comprueba que todo `_("...")` existe en es.json.
"""

import json
import os
from pathlib import Path

from flask import g, has_request_context, redirect, request

# Idiomas con traducción mantenida (es.json + `_()` en todo el código).
SUPPORTED = ("en", "es")
DEFAULT = "en"
# Idiomas ACTIVOS en la web. El español está apagado (diciembre 2026): sin
# botón y sin cookie/Accept-Language que lo activen, pero la traducción se
# sigue manteniendo. Para reactivarlo: variable de entorno APP_LANGUAGES=en,es
# (el selector aparece solo con 2+ idiomas activos).
ENABLED = tuple(c.strip() for c in os.environ.get("APP_LANGUAGES", DEFAULT).split(",")
                if c.strip() in SUPPORTED) or (DEFAULT,)
COOKIE = "lang"
COOKIE_MAX_AGE = 365 * 24 * 3600
TRANSLATIONS_DIR = Path(__file__).resolve().parent / "translations"

_cache: dict = {}  # código -> (mtime, dict)


def load_translations(lang: str) -> dict:
    """Diccionario {texto inglés: traducción} del idioma (vacío para en)."""
    if lang == DEFAULT:
        return {}
    path = TRANSLATIONS_DIR / f"{lang}.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    hit = _cache.get(lang)
    if hit and hit[0] == mtime:
        return hit[1]
    data = json.loads(path.read_text(encoding="utf-8"))
    _cache[lang] = (mtime, data)
    return data


def parse_accept_language(header: str | None) -> str | None:
    """Primer idioma soportado de la cabecera, respetando el orden por `q`."""
    if not header:
        return None
    ranked = []
    for i, part in enumerate(header.split(",")):
        bits = part.strip().split(";")
        code = bits[0].strip().lower()
        q = 1.0
        for b in bits[1:]:
            b = b.strip()
            if b.startswith("q="):
                try:
                    q = float(b[2:])
                except ValueError:
                    q = 0.0
        if code and q > 0:
            ranked.append((-q, i, code))
    for _q, _i, code in sorted(ranked):
        base = code.split("-")[0]
        if base in ENABLED:
            return base
    return None


def detect_language() -> str:
    cookie = request.cookies.get(COOKIE)
    if cookie in ENABLED:
        return cookie
    return parse_accept_language(request.headers.get("Accept-Language")) or DEFAULT


def current_lang() -> str:
    if has_request_context():
        return getattr(g, "lang", None) or DEFAULT
    return DEFAULT


def translate(message: str, **values) -> str:
    """`_()`: traduce `message` (texto fuente en inglés) al idioma activo."""
    text = message
    lang = current_lang()
    if lang != DEFAULT:
        text = load_translations(lang).get(message, message)
    if values:
        try:
            text = text % values
        except (KeyError, ValueError, TypeError):
            try:
                text = message % values
            except (KeyError, ValueError, TypeError):
                pass
    return text


def ngettext(singular: str, plural: str, n, **values) -> str:
    """Plural simple: `ngettext("%(n)s team", "%(n)s teams", n)` (n == 1 -> singular)."""
    values.setdefault("n", n)
    return translate(singular if n == 1 else plural, **values)


def init_app(app, safe_next) -> None:
    """Registra el idioma por petición, `_()` en Jinja y la ruta /lang/<code>."""
    app.jinja_env.globals["_"] = translate
    app.jinja_env.globals["ngettext"] = ngettext
    app.jinja_env.globals["current_lang"] = current_lang

    @app.before_request
    def _set_lang():
        g.lang = detect_language()

    @app.context_processor
    def _lang_ctx():
        return {"lang": current_lang(), "languages": ENABLED}

    @app.after_request
    def _vary(resp):
        resp.vary.add("Cookie")
        resp.vary.add("Accept-Language")
        return resp

    @app.route("/lang/<code>")
    def set_language(code):
        # GET a propósito: solo cambia una cookie (nada que proteger con CSRF).
        if code not in ENABLED:
            code = DEFAULT
        resp = redirect(safe_next(request.args.get("next")))
        resp.set_cookie(COOKIE, code, max_age=COOKIE_MAX_AGE, samesite="Lax", path="/")
        return resp


def N_(message: str) -> str:
    """Marca un texto para traducir sin traducirlo ahora (constantes a nivel de
    módulo); luego se pasa por `_()`/`tr()` al mostrarlo."""
    return message
