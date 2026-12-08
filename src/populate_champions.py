"""ETL: descarga los equipos destacados de Pokémon Champions desde metavgc.com
(pastes de Pokémon Showdown vía pokepast.es) y los guarda en pokedex.db.
"""

import json
import re
import time

from . import db
from .api_client import get_text
from .roster import resolve_pokemon_id

FORMAT = "champions"
BASE_URL = "https://metavgc.com"
COLLECTIONS = [
    "regulation-md",
    "regional-las-vegas",
    "weather-rain",
    "weather-sun",
    "weather-snow",
    "weather-sand",
    "non-meta-megas",
]

TEAM_LINK_RE = re.compile(r'href="(/teams/[a-z0-9-]+-by-[a-z0-9-]+-at-[a-z0-9-]+)"')
LDJSON_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
POKEPASTE_RE = re.compile(r'pokepast\.es/([a-zA-Z0-9]+)')
# "#9th - Ben Grissmer at 2027 Las Vegas ... Championships" -> puesto, torneo.
# Ojo: en eventos de ladder/arena el "puesto" es un récord gana-pierde-empata
# (p.ej. "#3-3-0"), no una posición real — no es un ganador aunque empiece
# por "1" (ver _is_winner en web.py, exige el puesto exacto "1st").
TITLE_RE = re.compile(r"^#(\S+)\s*-\s*.+?\s+at\s+(.+)$")


def _parse_title(set_name):
    """set_name tal como lo pone metavgc.com -> (puesto, torneo) o (None, None)."""
    m = TITLE_RE.match(set_name)
    if not m:
        return None, None
    return m.group(1), m.group(2).strip()


def _discover_team_urls():
    urls = set()
    for slug in COLLECTIONS:
        try:
            # Sin caché: estas páginas de colección añaden equipos nuevos con
            # el tiempo, así que hay que verlas en fresco en cada recarga
            # (las páginas de equipo individuales sí se cachean más abajo,
            # una vez publicado un equipo no cambia).
            html = get_text(f"{BASE_URL}/teams/featured/{slug}", use_cache=False)
        except RuntimeError as exc:
            print(f"  Aviso: no se pudo descargar la colección '{slug}': {exc}")
            continue
        for href in TEAM_LINK_RE.findall(html):
            urls.add(BASE_URL + href)
    return sorted(urls)


def _extract_webpage_info(html):
    """Extrae (set_name, [slugs de pokémon en orden]) del bloque ld+json "WebPage"."""
    for block in LDJSON_RE.findall(html):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if data.get("@type") == "WebPage":
            slugs = [
                t["url"].rstrip("/").rsplit("/", 1)[-1]
                for t in data.get("about", [])
                if t.get("url", "").startswith(f"{BASE_URL}/pokemon/")
            ]
            return data.get("name"), slugs
    return None, []


def _parse_evs_ivs(text):
    """'252 HP / 4 Def / 252 SpA' -> {"hp": 252, "def": 4, "spa": 252}."""
    result = {}
    for part in text.split("/"):
        part = part.strip()
        if not part:
            continue
        value, stat = part.split(" ", 1)
        result[stat.strip().lower()] = int(value)
    return result


def _parse_paste(text):
    """Parsea un paste de Pokémon Showdown en una lista de sets por pokémon."""
    sets = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue

        item = None
        if "@" in lines[0]:
            item = lines[0].rsplit("@", 1)[1].strip()

        ability = None
        nature = None
        evs = {}
        ivs = {}
        teratype = None
        moves = []
        for line in lines[1:]:
            if line.startswith("Ability:"):
                ability = line.split(":", 1)[1].strip()
            elif line.startswith("EVs:"):
                evs = _parse_evs_ivs(line.split(":", 1)[1])
            elif line.startswith("IVs:"):
                ivs = _parse_evs_ivs(line.split(":", 1)[1])
            elif line.startswith("Tera Type:"):
                teratype = line.split(":", 1)[1].strip() or None
            elif line.startswith("- "):
                moves.append(line[2:].strip())
            elif line.endswith(" Nature"):
                nature = line[: -len(" Nature")].strip()

        sets.append({
            "item": item,
            "ability": ability,
            "nature": nature,
            "evs": evs,
            "ivs": ivs,
            "teratype": teratype,
            "moves": moves,
        })
    return sets


def populate_champions_sets(conn):
    conn.execute("DELETE FROM competitive_sets WHERE format = ?", (FORMAT,))
    conn.execute("DELETE FROM teams WHERE format = ?", (FORMAT,))

    print("Buscando equipos destacados en metavgc.com...")
    team_urls = _discover_team_urls()
    print(f"Equipos encontrados: {len(team_urls)}")

    inserted = 0
    teams_inserted = 0
    skipped_teams = []
    skipped_pokemon = set()

    for url in team_urls:
        try:
            html = get_text(url)
            set_name, slugs = _extract_webpage_info(html)
            if not set_name or not slugs:
                skipped_teams.append((url, "sin metadatos de equipo"))
                continue

            match = POKEPASTE_RE.search(html)
            if not match:
                skipped_teams.append((url, "sin enlace a pokepast.es"))
                continue
            paste_url = f"https://pokepast.es/{match.group(1)}"
            paste = get_text(f"{paste_url}/raw")
            pokemon_sets = _parse_paste(paste)

            if len(pokemon_sets) != len(slugs):
                skipped_teams.append((url, f"{len(pokemon_sets)} sets en el paste vs {len(slugs)} pokémon"))
                continue

            # Resuelve todos los pokémon antes de insertar nada: si uno de los
            # 6 no tiene coincidencia, se descarta el equipo completo para no
            # guardar equipos incompletos en la tabla `teams`.
            pokemon_ids = []
            unresolved = []
            for slug in slugs:
                pokemon_id = resolve_pokemon_id(conn, slug)
                if pokemon_id is None:
                    unresolved.append(slug)
                pokemon_ids.append(pokemon_id)
            if unresolved:
                skipped_pokemon.update(unresolved)
                skipped_teams.append((url, f"pokémon sin coincidencia: {', '.join(unresolved)}"))
                continue

            placement, tournament = _parse_title(set_name)
            cursor = conn.execute(
                "INSERT INTO teams (format, title, source_url, paste_url, placement, tournament) VALUES (?, ?, ?, ?, ?, ?)",
                (FORMAT, set_name, url, paste_url, placement, tournament),
            )
            team_id = cursor.lastrowid
            teams_inserted += 1

            for pokemon_id, info in zip(pokemon_ids, pokemon_sets):
                conn.execute(
                    """INSERT INTO competitive_sets
                       (pokemon_id, format, set_name, ability, item, nature, teratypes, evs, ivs, moves, team_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        pokemon_id,
                        FORMAT,
                        set_name,
                        json.dumps(info["ability"]),
                        json.dumps(info["item"]),
                        json.dumps(info["nature"]),
                        json.dumps(info["teratype"]),
                        json.dumps(info["evs"]),
                        json.dumps(info["ivs"]),
                        json.dumps(info["moves"]),
                        team_id,
                    ),
                )
                inserted += 1
        except RuntimeError as exc:
            skipped_teams.append((url, str(exc)))

        time.sleep(0.1)

    conn.commit()
    print(f"Equipos guardados: {teams_inserted}")
    print(f"Sets competitivos insertados: {inserted} ({FORMAT})")
    if skipped_teams:
        print(f"Equipos saltados ({len(skipped_teams)}):")
        for url, reason in skipped_teams:
            print(f"  - {url}: {reason}")
    if skipped_pokemon:
        print(f"Pokémon sin coincidencia en pokedex.db ({len(skipped_pokemon)}): {', '.join(sorted(skipped_pokemon))}")


def main():
    conn = db.get_connection()
    db.create_schema(conn)
    populate_champions_sets(conn)
    conn.close()


if __name__ == "__main__":
    main()
