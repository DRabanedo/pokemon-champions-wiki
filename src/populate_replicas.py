"""ETL: descarga equipos con código de réplica (para importar directamente en
Pokémon Champions) desde victoryroad.pro y los guarda en pokedex.db.

A diferencia de metavgc.com, estas páginas no enlazan a un paste con el set
completo de cada pokémon (el paste vive detrás de un visor en JavaScript), así
que solo se guardan los pokémon de cada equipo (sin objeto/habilidad/EVs) más
el código de réplica y el enlace al paste externo.
"""

import html as html_mod
import json
import re

from . import db
from .api_client import get_text
from .roster import resolve_pokemon_id

FORMAT = "replica"
BASE_URL = "https://victoryroad.pro"
# Páginas conocidas; además se siguen los enlaces a otras páginas de réplicas
# que aparezcan en ellas (cuando Victory Road abre la de una regulación nueva o
# archiva la actual en otra dirección, se recoge sola: ver discover_pages).
PAGES = ["/champions-replica/", "/champions-replica-m-a/", "/champions-replica-m-b/"]
REPLICA_LINK_RE = re.compile(r'href="(?:https?://victoryroad\.pro)?(/champions-replica[a-z0-9-]*/)"')

ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.S)
CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
SPRITE_RE = re.compile(r'title="([^"]+)"\s+alt="[^"]*"\s+class="champsprite"')
PASTE_RE = re.compile(r'href="(https://www\.vrpastes\.com/[a-zA-Z0-9]+)"')
BOLD_RE = re.compile(r"<b>(.*?)</b>", re.S)
TAG_RE = re.compile(r"<[^>]+>")
REGULATION_RE = re.compile(r"Regulation Set (M-[A-Z])")


def _strip_tags(s, sep=" "):
    s = TAG_RE.sub(sep, s)
    s = html_mod.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _parse_page(html_text, regulation):
    teams = []
    for row in ROW_RE.findall(html_text):
        if "table-team-wrapper" not in row:
            continue
        cells = CELL_RE.findall(row)
        if len(cells) < 6:
            continue
        player_cell, result_cell, team_cell, code_cell, paste_cell = cells[1:6]

        player_m = BOLD_RE.search(player_cell)
        player = _strip_tags(player_m.group(1)) if player_m else _strip_tags(player_cell)

        # El contenido en negrita tiene el torneo y, si lo hay, el puesto
        # separados por un <br/> propio: "<a>Torneo</a><br/>Puesto". Si no hay
        # <br/> dentro de la negrita (equipos compartidos sin competir, p.ej.
        # "Replica teams of the week"), no hay puesto real que extraer — OJO,
        # buscarlo con una regexp sobre el título ya montado es un error: la
        # fecha también puede contener "1st" (p.ej. "November 1st") y
        # confundiría cualquier equipo de ese día con un ganador.
        result_bold_m = BOLD_RE.search(result_cell)
        bold_inner = result_bold_m.group(1) if result_bold_m else ""
        bold_lines = re.split(r"<br\s*/?>", bold_inner, maxsplit=1)
        tournament = _strip_tags(bold_lines[0]) if bold_lines[0] else None
        placement = _strip_tags(bold_lines[1]) if len(bold_lines) > 1 else None

        date_m = re.search(r"\(([^()]+)\)\s*$", _strip_tags(result_cell))
        date = date_m.group(1) if date_m else ""

        blurb_parts = [p for p in (tournament, placement) if p]
        blurb = " - ".join(blurb_parts) or "Replica team"
        blurb = f"{blurb} ({date})" if date else blurb
        title = f"{blurb} - {player} [{regulation}]"

        pokemon_names = SPRITE_RE.findall(team_cell)
        code = _strip_tags(re.sub(r"<br\s*/?>", " ", code_cell))
        paste_m = PASTE_RE.search(paste_cell)
        paste_url = paste_m.group(1) if paste_m else None

        if len(pokemon_names) != 6:
            continue

        teams.append({
            "title": title,
            "blurb": blurb,
            "tournament": tournament,
            "placement": placement,
            "pokemon_names": pokemon_names,
            # Las páginas de regulaciones archivadas (p.ej. M-A) muestran el
            # código como una captura de pantalla en vez de texto — no hay
            # código que extraer, pero el equipo (jugador/torneo/plantilla)
            # sigue siendo útil para consultar, así que se guarda igual.
            "code": code or None,
            "paste_url": paste_url,
        })
    return teams


def discover_pages(html_text):
    """Rutas de páginas de réplicas enlazadas desde una página de Victory Road."""
    return list(dict.fromkeys(REPLICA_LINK_RE.findall(html_text)))


def populate_replica_teams(conn):
    conn.execute("DELETE FROM competitive_sets WHERE format = ?", (FORMAT,))
    conn.execute("DELETE FROM teams WHERE format = ?", (FORMAT,))

    teams_inserted = 0
    sets_inserted = 0
    skipped = []
    unresolved_pokemon = set()
    seen_codes = set()

    queue = list(PAGES)
    visited = set()
    while queue:
        path = queue.pop(0)
        if path in visited:
            continue
        visited.add(path)
        url = f"{BASE_URL}{path}"
        print(f"Descargando {url}...")
        # Sin caché: estas páginas acumulan equipos nuevos con el tiempo.
        try:
            html_text = get_text(url, use_cache=False)
        except RuntimeError as exc:
            if path == PAGES[0]:
                raise  # sin la página principal no hay nada que hacer
            # Una página archivada que cambió de dirección: su enlace nuevo
            # se descubre desde la principal.
            print(f"  AVISO: no se pudo descargar {url} ({exc}); se continúa.")
            continue
        new_pages = [p for p in discover_pages(html_text) if p not in visited and p not in queue]
        if new_pages:
            print(f"  Páginas de réplicas nuevas enlazadas: {', '.join(new_pages)}")
            queue.extend(new_pages)
        reg_m = REGULATION_RE.search(html_text)
        regulation = reg_m.group(1) if reg_m else "?"
        parsed = _parse_page(html_text, regulation)
        print(f"  Equipos encontrados: {len(parsed)} (regulación {regulation})")

        for team in parsed:
            # Dedup por código si lo hay (el mismo equipo puede listarse en
            # más de una tabla); si no hay código (regulaciones archivadas)
            # se usa el título, que es único por jugador+torneo.
            dedup_key = team["code"] or team["title"]
            if dedup_key in seen_codes:
                continue
            seen_codes.add(dedup_key)

            pokemon_ids = []
            unresolved = []
            for name in team["pokemon_names"]:
                pid = resolve_pokemon_id(conn, name)
                if pid is None:
                    unresolved.append(name)
                pokemon_ids.append(pid)
            if unresolved:
                unresolved_pokemon.update(unresolved)
                skipped.append((team["title"], f"pokémon sin coincidencia: {', '.join(unresolved)}"))
                continue

            cursor = conn.execute(
                """INSERT INTO teams (format, title, source_url, paste_url, team_code, placement, tournament)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (FORMAT, team["title"], f"{BASE_URL}{path}", team["paste_url"], team["code"],
                 team["placement"], team["tournament"]),
            )
            team_id = cursor.lastrowid
            teams_inserted += 1

            for pokemon_id in pokemon_ids:
                conn.execute(
                    """INSERT INTO competitive_sets
                       (pokemon_id, format, set_name, ability, item, nature, teratypes, evs, ivs, moves, team_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        pokemon_id,
                        FORMAT,
                        team["blurb"],
                        json.dumps(None),
                        json.dumps(None),
                        json.dumps(None),
                        json.dumps(None),
                        json.dumps({}),
                        json.dumps({}),
                        json.dumps([]),
                        team_id,
                    ),
                )
                sets_inserted += 1

    conn.commit()
    print(f"Equipos guardados: {teams_inserted}")
    print(f"Sets (sin detalle, solo enlace a pokémon) insertados: {sets_inserted}")
    if skipped:
        print(f"Equipos saltados ({len(skipped)}):")
        for title, reason in skipped:
            print(f"  - {title}: {reason}")
    if unresolved_pokemon:
        print(f"Pokémon sin coincidencia en pokedex.db ({len(unresolved_pokemon)}): {', '.join(sorted(unresolved_pokemon))}")


def main():
    conn = db.get_connection()
    db.create_schema(conn)
    populate_replica_teams(conn)
    conn.close()


if __name__ == "__main__":
    main()
