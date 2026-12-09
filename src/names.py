"""Nombres localizados de los datos del juego (pokémon, movimientos, habilidades,
tipos y objetos).

Los nombres en español vienen de PokeAPI (`names[]` con language "es") y los
rellena el pipeline (populate.py / populate_items.py) en columnas `name_es`
(`display_name_es` en objetos). NUNCA se escriben a mano. Aquí solo se leen:
  - `label(kind, x)`  -> nombre para mostrar en el idioma activo (cae al inglés)
  - `resolve(table, text)` / `search(table, text)` -> slug a partir de un
    nombre en español (sin tildes ni mayúsculas) para buscadores y calculadora
"""

import re
import unicodedata

from . import db as _db
from .i18n import current_lang

# tipo de dato -> (tabla, columna inglesa, columna española)
KINDS = {
    "pokemon": ("pokemon", None, "name_es"),
    "move": ("moves", None, "name_es"),
    "ability": ("abilities", None, "name_es"),
    "type": ("types", None, "name_es"),
    "item": ("items", "display_name", "display_name_es"),
    "nature": ("natures", None, "name_es"),
}
TABLE_TO_KIND = {v[0]: k for k, v in KINDS.items()}

_cache = {"key": None, "maps": {}}


def norm(text) -> str:
    """'Lanzallamas' / 'lanzallamás' -> 'lanzallamas'; solo letras y dígitos."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", text.lower())


def slug_label(slug) -> str:
    """'mega-charizard-x' -> 'Mega Charizard X' (respaldo inglés)."""
    return " ".join(w[:1].upper() + w[1:] for w in str(slug or "").replace("-", " ").split())


def _build(conn):
    maps = {}
    for kind, (table, en_col, es_col) in KINDS.items():
        cols = ["name", es_col] + ([en_col] if en_col else [])
        try:
            rows = conn.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
        except Exception:  # BD antigua sin la columna
            rows = []
        by_slug, by_norm = {}, {}
        for r in rows:
            en = (r[en_col] if en_col else None) or slug_label(r["name"])
            es = r[es_col]
            by_slug[r["name"]] = (en, es)
            by_norm[norm(r["name"])] = r["name"]
            if en_col and r[en_col]:
                by_norm.setdefault(norm(r[en_col]), r["name"])
            if es:
                by_norm.setdefault(norm(es), r["name"])
        maps[kind] = {"by_slug": by_slug, "by_norm": by_norm}
    return maps


def get_maps():
    try:
        key = _db.DB_PATH.stat().st_mtime
    except OSError:
        key = None
    if _cache["key"] != key or not _cache["maps"]:
        conn = _db.get_connection()
        try:
            _cache["maps"] = _build(conn)
        finally:
            conn.close()
        _cache["key"] = key
    return _cache["maps"]


def label(kind, x, en=None) -> str:
    """Nombre para mostrar de `x` (slug, dict o sqlite3.Row con `name`).

    Inglés: `en` si se da, si no el nombre inglés de la BD (objetos) o el slug
    con espacios. Español: `name_es` de PokeAPI y, si falta, el inglés."""
    if x is None:
        return ""
    if isinstance(x, str):
        slug, row_en = x, None
    else:
        try:
            slug = x["name"]
            row_en = x["display_name"] if kind == "item" else None
        except (KeyError, IndexError, TypeError):
            return str(x)
    entry = get_maps().get(kind, {}).get("by_slug", {}).get(slug)
    english = en or row_en or (entry[0] if entry else slug_label(slug))
    if current_lang() == "es" and entry and entry[1]:
        return entry[1]
    return english


def resolve(table, text):
    """Slug de `table` cuyo nombre (slug, inglés o español) coincide exacto con
    `text`, o None."""
    kind = TABLE_TO_KIND.get(table)
    if not kind:
        return None
    return get_maps()[kind]["by_norm"].get(norm(text))


def search(table, text, limit=25):
    """Slugs cuyo nombre en español contiene `text` (sin tildes), ordenados."""
    kind = TABLE_TO_KIND.get(table)
    n = norm(text)
    if not kind or not n:
        return []
    found = sorted({slug for nm, slug in get_maps()[kind]["by_norm"].items() if n in nm})
    return found[:limit]


def generation_label(slug) -> str:
    """'generation-iv' -> 'Generation IV' / 'Generación IV' (según idioma)."""
    text = str(slug or "")
    if not text.startswith("generation-"):
        return slug_label(text)
    numeral = text[len("generation-"):].upper()
    return f"{'Generación' if current_lang() == 'es' else 'Generation'} {numeral}"
