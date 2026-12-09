"""Datos derivados de los equipos de torneo (`teams`): jugador, regulación y
puesto numérico.

La tabla `teams` no tiene columna de jugador ni de regulación: el jugador va
dentro del título y la regulación se deduce de la etiqueta del título, del
torneo o de la fecha. Aquí se extraen y se exponen como funciones SQL
(`register_sql_functions`) para que el buscador de equipos pueda filtrar
dentro de una sola consulta SQL, y como un índice en memoria para el ranking
de jugadores. El índice se reconstruye si cambia pokedex.db.
"""

import json
import re
import unicodedata

_TAG_RE = re.compile(r"\bM-([A-D])\b", re.I)
_ORDINAL_RE = re.compile(r"^(\d+)(?:st|nd|rd|th)\b", re.I)
_TOP_RE = re.compile(r"^top\s+(\d+)\b", re.I)
_RECORD_RE = re.compile(r"^\d+-\d+-\d+$")
# metavgc: "#<puesto> - <jugador> at <torneo>"; victoryroad:
# "<torneo> - <puesto> (<fecha>) - <jugador> [M-C]".
_METAVGC_RE = re.compile(r"^#\s*(.+?)\s+-\s+(.+?)\s+at\s+", re.S)
_VR_RE = re.compile(r"\)\s+-\s+(.+?)\s*(?:\[M-[A-D]\])?\s*$", re.S)

PLACE_FILTERS = {"winner": 1, "top4": 4, "top8": 8}


def parse_player(title: str, tournament: str | None = None) -> str | None:
    """Nombre del jugador a partir del título del equipo, o None."""
    title = (title or "").strip()
    if title.startswith("#"):
        # Quita el sufijo " at <torneo>" (el torneo puede contener " at ").
        if tournament and title.endswith(" at " + tournament):
            title = title[: -len(" at " + tournament)]
            m = re.match(r"^#\s*.+?\s+-\s+(.+)$", title, re.S)
            if m:
                return m.group(1).strip() or None
        m = _METAVGC_RE.match(title)
        return m.group(2).strip() if m else None
    m = _VR_RE.search(title)
    if m:
        return m.group(1).strip() or None
    stripped = re.sub(r"\s*\[M-[A-D]\]\s*$", "", title)
    if " - " in stripped:
        return stripped.rsplit(" - ", 1)[1].strip() or None
    return None


def player_key(name: str | None) -> str:
    """Clave de agrupación de un jugador: sin mayúsculas ni espacios de más."""
    name = unicodedata.normalize("NFC", name or "")
    return " ".join(name.casefold().split())


def placement_rank(placement: str | None) -> int | None:
    """Mejor puesto posible como número (1 = campeón); None si no hay puesto
    (récords suizos 3-3-0, 'Day 2', vacío...). 'Top 8' -> 8 (cota superior)."""
    p = (placement or "").strip()
    if not p:
        return None
    low = p.lower()
    if low.startswith("champion"):
        return 1
    if low.startswith("finalist"):
        return 2
    m = _ORDINAL_RE.match(p) or _TOP_RE.match(p)
    return int(m.group(1)) if m else None


def _norm_tournament(name: str) -> str:
    name = re.sub(r"\(.*?\)", " ", name or "")
    name = re.sub(r"\b(19|20)\d\d\b|pok[eé]mon|vgc", " ", name, flags=re.I)
    return " ".join(name.casefold().split())


def load_regulation_tournaments(conn) -> list[tuple[str, str]]:
    """[(regulación, torneo normalizado)] desde `regulations.tournaments`."""
    out = []
    for row in conn.execute("SELECT code, tournaments FROM regulations ORDER BY order_index"):
        try:
            names = json.loads(row["tournaments"] or "[]")
        except ValueError:
            names = []
        out.extend((row["code"], _norm_tournament(n)) for n in names if _norm_tournament(n))
    return out


def regulation_for(title, tournament, source_url, reg_tournaments, default_current="M-D") -> str | None:
    """Regulación de un equipo: etiqueta 'M-C' del título/torneo; si no, el
    torneo listado en `regulations.tournaments`; si no, 'M-D' para equipos de
    metavgc sin etiqueta (colecciones del meta vigente); si no, None."""
    m = _TAG_RE.search(f"{title or ''} {tournament or ''}")
    if m:
        return "M-" + m.group(1).upper()
    norm = _norm_tournament(tournament or "")
    if norm:
        for code, t in reg_tournaments:
            if t == norm or t in norm or norm in t:
                return code
    if "metavgc" in (source_url or ""):
        return default_current
    return None


_cache: dict = {"key": None, "index": None}


def build_index(conn) -> dict[int, dict]:
    """{team_id: {player, regulation, best}} para todos los equipos, cacheado
    mientras no cambie el archivo pokedex.db."""
    import os

    path = conn.execute("PRAGMA database_list").fetchone()[2]
    try:
        stamp = (path, os.stat(path).st_mtime_ns)
    except (OSError, TypeError):
        stamp = (path, None)
    if _cache["key"] == stamp and stamp[1] is not None:
        return _cache["index"]
    regs = load_regulation_tournaments(conn)
    index = {}
    for r in conn.execute("SELECT id, title, tournament, placement, source_url FROM teams"):
        index[r["id"]] = {
            "player": parse_player(r["title"], r["tournament"]),
            "regulation": regulation_for(r["title"], r["tournament"], r["source_url"], regs),
            "best": placement_rank(r["placement"]),
        }
    _cache.update(key=stamp, index=index)
    return index


def register_sql_functions(conn) -> dict[int, dict]:
    """Registra team_reg(id), team_best(id) y team_player(id) en la conexión
    (deterministas, sin tocar disco) para usarlas en WHERE/ORDER BY."""
    index = build_index(conn)
    conn.create_function("team_reg", 1, lambda i: (index.get(i) or {}).get("regulation"), deterministic=True)
    conn.create_function("team_best", 1, lambda i: (index.get(i) or {}).get("best"), deterministic=True)
    conn.create_function(
        "team_player", 1, lambda i: player_key((index.get(i) or {}).get("player")), deterministic=True)
    return index
