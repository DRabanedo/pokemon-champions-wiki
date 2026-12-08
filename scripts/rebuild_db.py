#!/usr/bin/env python3
"""Reconstruye competitive_sets y teams desde Google Sheets y metavgc.com.

Uso:
    python scripts/rebuild_db.py --preview   # muestra 3 muestras por fuente, no borra nada
    python scripts/rebuild_db.py             # borra e importa todo
"""

import csv
import io
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import requests

DB_PATH = Path(__file__).parent.parent / "pokedex.db"
SHEET_ID = "1axlwmzPA49rYkqXh7zHvAtSP-TKbM0ijGYBPRflLSWw"
SHEETS = [
    ("Champions M-A",             "Champions M-A",    24),  # col Y = paste URL
    ("Champions M-B",             "Champions M-B",    24),  # col Y = paste URL
    ("Champions M-A Featured Teams", "Champions Featured", 25),  # col Z = paste URL
]
SEED_URLS = [
    "https://metavgc.com/teams/tournaments",
    "https://metavgc.com/teams/featured/mega-evolutions",
    "https://metavgc.com/teams/featured/naic-2026",
    "https://metavgc.com/teams/featured/new-megas",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
REQUEST_DELAY = 0.4  # segundos entre requests a metavgc

# ── Funciones auxiliares (copiadas de web.py para evitar import de Flask) ──

_EV_STAT_MAP = {
    "hp": "hp", "atk": "atk", "def": "def",
    "spa": "spa", "spd": "spd", "spe": "spe",
    "spatk": "spa", "spdef": "spd", "speed": "spe",
    "attack": "atk", "defense": "def",
}

_POKEPASTE_FORM_DEFAULTS = {
    "maushold-four":         "maushold",
    "sinistcha-masterpiece": "sinistcha",
    "vivillon-fancy":        "vivillon",
    "vivillon-pokeball":     "vivillon",
    "vivillon-elegant":      "vivillon",
}

_METAVGC_SLUG_OVERRIDES = {
    "basculegion-m": "basculegion",
    "basculegion-f": "basculegion-female",
    "meowstic-m":    "meowstic",
    "meowstic-f":    "meowstic-female",
}


def _slugify(name: str) -> str:
    return name.lower().replace(".", "").replace("'", "").replace(" ", "-")


def _find_pokemon(conn: sqlite3.Connection, name: str):
    """Resuelve un nombre a una fila de pokemon. Devuelve la fila o None."""
    slug = _slugify(name)
    slug = _METAVGC_SLUG_OVERRIDES.get(slug, slug)
    slug = _POKEPASTE_FORM_DEFAULTS.get(slug, slug)
    row = conn.execute("SELECT * FROM pokemon WHERE name = ?", (slug,)).fetchone()
    if row:
        return row
    matches = conn.execute(
        "SELECT * FROM pokemon WHERE name LIKE ? ORDER BY name LIMIT 10", (f"%{slug}%",)
    ).fetchall()
    if len(matches) == 1:
        return matches[0]
    prefix = [m for m in matches if m["name"].startswith(slug)]
    if len(prefix) == 1:
        return prefix[0]
    return None


def _parse_paste_block(block: str) -> dict | None:
    lines = [l.rstrip() for l in block.splitlines() if l.strip()]
    if not lines:
        return None
    first = lines[0]
    item = ""
    if " @ " in first:
        species_part, item = first.rsplit(" @ ", 1)
        item = item.strip()
    else:
        species_part = first
    paren = re.search(r'\(([^)]+)\)\s*$', species_part.strip())
    if paren:
        inner = paren.group(1).strip()
        if inner in ("M", "F", "♂", "♀"):
            remaining = species_part[: paren.start()].strip()
            # "Nickname (Species) (F)" → extraer Species del segundo paren
            paren2 = re.search(r'\(([^)]+)\)\s*$', remaining)
            if paren2 and paren2.group(1).strip() not in ("M", "F", "♂", "♀"):
                name = paren2.group(1).strip()
            else:
                name = remaining
        else:
            name = inner
    else:
        name = species_part.strip()
    ability, level, nature = "", 50, "hardy"
    evs: dict = {}
    ivs: dict = {}
    moves: list = []
    for line in lines[1:]:
        line = line.strip()
        low = line.lower()
        if low.startswith("ability:"):
            ability = line[8:].strip()
        elif low.startswith("level:"):
            try:
                level = int(line[6:].strip())
            except ValueError:
                level = 50
        elif low.startswith("evs:"):
            for part in line[4:].split("/"):
                m = re.match(r'(\d+)\s+(.+)', part.strip())
                if m:
                    key = _EV_STAT_MAP.get(m.group(2).strip().lower(), m.group(2).strip().lower())
                    evs[key] = int(m.group(1))
        elif low.startswith("ivs:"):
            for part in line[4:].split("/"):
                m = re.match(r'(\d+)\s+(.+)', part.strip())
                if m:
                    key = _EV_STAT_MAP.get(m.group(2).strip().lower(), m.group(2).strip().lower())
                    ivs[key] = int(m.group(1))
        elif low.endswith(" nature"):
            nature = line[: line.lower().rfind(" nature")].strip().lower()
        elif line.startswith("- "):
            moves.append(line[2:].strip())
    return {
        "name": name, "item": item, "ability": ability,
        "level": level, "evs": evs, "ivs": ivs,
        "nature": nature, "moves": moves[:4],
    } if name else None


def _parse_pokepaste(text: str) -> list[dict]:
    members = []
    for block in re.split(r'\n\s*\n', text.strip()):
        block = block.strip()
        if not block:
            continue
        parsed = _parse_paste_block(block)
        if parsed:
            members.append(parsed)
    return members


# ── Fetching ──

def _fetch_pokepaste_html(url: str) -> tuple[str, str]:
    """Devuelve (title, plain_text) del pokepaste, parseando el HTML."""
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    html = r.text
    title_m = re.search(r'<title>([^<]+)</title>', html)
    title = title_m.group(1).strip() if title_m else url
    pres = re.findall(r'<pre[^>]*>(.*?)</pre>', html, re.DOTALL)
    blocks = []
    for pre in pres:
        clean = re.sub(r'<[^>]+>', '', pre)
        for esc, rep in [('&lt;', '<'), ('&gt;', '>'), ('&amp;', '&'),
                         ('&#39;', "'"), ('&quot;', '"')]:
            clean = clean.replace(esc, rep)
        b = clean.strip()
        if b:
            blocks.append(b)
    return title, '\n\n'.join(blocks)


def _fetch_metavgc_initial_teams(url: str) -> list[dict]:
    """Devuelve el array initialTeams del RSC de una página de metavgc."""
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    chunks = re.findall(r'self\.__next_f\.push\(\[1,(\".*?\")\]\)', r.text, re.DOTALL)
    for c in chunks:
        try:
            d = json.loads(c)
        except json.JSONDecodeError:
            continue
        if '"initialTeams"' not in d:
            continue
        idx = d.find('"initialTeams":[')
        if idx == -1:
            continue
        ts = d[idx + len('"initialTeams":'):]
        depth = 0
        end = 0
        for j, ch in enumerate(ts):
            if ch == '[':
                depth += 1
            elif ch == ']':
                depth -= 1
                if depth == 0:
                    end = j + 1
                    break
        if end == 0:
            continue
        try:
            return json.loads(ts[:end])
        except json.JSONDecodeError:
            continue
    return []


# ── DB helpers ──

def _insert_team(conn, title: str, source_url: str, paste_url: str) -> int:
    cur = conn.execute(
        "INSERT INTO teams (format, title, source_url, paste_url) VALUES (?,?,?,?)",
        ("champions", title, source_url, paste_url),
    )
    return cur.lastrowid


def _insert_set(conn, pokemon_id: int, team_id: int, member: dict):
    conn.execute(
        """INSERT INTO competitive_sets
           (pokemon_id, format, set_name, ability, item, nature, teratypes, evs, ivs, moves, team_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            pokemon_id,
            "champions",
            "",
            json.dumps(member.get("ability", "")),
            json.dumps(member.get("item", "")),
            json.dumps(member.get("nature", "hardy")),
            "[]",
            json.dumps(member.get("evs", {})),
            json.dumps(member.get("ivs", {})),
            json.dumps(member.get("moves", [])),
            team_id,
        ),
    )


# ── Fase 2: Google Sheets ──

def import_google_sheets(conn, preview: bool = False, preview_limit: int = 3):
    total_teams = 0
    total_sets = 0
    not_found_log = []
    preview_shown = 0

    for tab_name, label, paste_col in SHEETS:
        encoded = tab_name.replace(" ", "%20")
        csv_url = (
            f"https://docs.google.com/spreadsheets/d/{SHEET_ID}"
            f"/gviz/tq?tqx=out:csv&sheet={encoded}"
        )
        print(f"\n  Fetching tab '{tab_name}'...", end=" ", flush=True)
        try:
            r = requests.get(csv_url, timeout=60)
            r.raise_for_status()
        except Exception as e:
            print(f"ERROR: {e}")
            continue
        rows = list(csv.reader(io.StringIO(r.text)))
        paste_rows = [row for row in rows[1:] if len(row) > paste_col and row[paste_col].startswith("https://pokepast.es")]
        print(f"{len(paste_rows)} paste URLs encontradas")

        for i, row in enumerate(paste_rows):
            paste_url = row[paste_col].strip()
            try:
                title, paste_text = _fetch_pokepaste_html(paste_url)
            except Exception as e:
                print(f"    [{i+1}] SKIP {paste_url}: {e}")
                continue

            members = _parse_pokepaste(paste_text)
            if not members:
                continue

            if preview and preview_shown < preview_limit:
                preview_shown += 1
                print(f"\n  --- Preview #{preview_shown} ({label}) ---")
                print(f"  Title: {title}")
                print(f"  URL: {paste_url}")
                for m in members[:2]:
                    evs_str = " / ".join(f"{v} {k.upper()}" for k, v in m["evs"].items() if v)
                    print(f"    {m['name']} @ {m['item']} | {m['ability']} | {m['nature'].title()}")
                    print(f"      EVs: {evs_str or 'none'}")
                    print(f"      Moves: {', '.join(m['moves'])}")
                if preview and preview_shown >= preview_limit:
                    break
                time.sleep(0.3)
                continue

            if preview:
                break

            # Insertar equipo
            team_id = _insert_team(conn, title, paste_url, paste_url)
            team_inserted = False
            for m in members:
                poke = _find_pokemon(conn, m["name"])
                if poke is None:
                    not_found_log.append((m["name"], paste_url))
                    continue
                _insert_set(conn, poke["id"], team_id, m)
                total_sets += 1
                team_inserted = True
            if team_inserted:
                total_teams += 1

            if (i + 1) % 50 == 0:
                conn.commit()
                print(f"    ... {i+1}/{len(paste_rows)} pastes procesadas, {total_teams} equipos, {total_sets} sets")

            time.sleep(0.2)

        conn.commit()

    if not preview:
        print(f"\n  Google Sheets total: {total_teams} equipos, {total_sets} sets")
        if not_found_log:
            print(f"  No encontrados en DB ({len(not_found_log)}): {not_found_log[:10]}")
    return total_teams, total_sets


# ── Fase 3: metavgc.com ──

def _extract_metavgc_team_url(team: dict) -> str:
    tournament_slug = re.sub(r'[^a-z0-9]+', '-', team.get("tournament", "").lower()).strip('-')
    player_slug = re.sub(r'[^a-z0-9]+', '-', team.get("player", "").lower()).strip('-')
    placement = re.sub(r'[^a-z0-9]+', '-', team.get("placement", "").lower()).strip('-')
    poke_slugs = '-'.join(p["slug"] for p in team.get("pokemon", [])[:2])
    return f"https://metavgc.com/teams/{poke_slugs}-by-{player_slug}-at-{tournament_slug}-place-{placement}"


def import_metavgc(conn, preview: bool = False, preview_limit: int = 3):
    print("\n  Fase 3: metavgc.com")
    seen_team_ids: set = set()
    all_teams: list[dict] = []
    pokemon_slugs: set = set()

    # Paso 1: recoger equipos y slugs de las seed URLs
    for url in SEED_URLS:
        print(f"  Seed: {url}", end=" ", flush=True)
        try:
            teams = _fetch_metavgc_initial_teams(url)
        except Exception as e:
            print(f"ERROR: {e}")
            continue
        print(f"→ {len(teams)} equipos")
        for t in teams:
            tid = t.get("id")
            if tid and tid not in seen_team_ids:
                seen_team_ids.add(tid)
                all_teams.append(t)
                for p in t.get("pokemon", []):
                    s = p.get("slug", "")
                    if s:
                        pokemon_slugs.add(s)
        time.sleep(REQUEST_DELAY)

    print(f"  Slugs únicos recopilados de seeds: {len(pokemon_slugs)}")

    # Paso 2: fetch por cada slug
    slugs_list = sorted(pokemon_slugs)
    for i, slug in enumerate(slugs_list):
        url = f"https://metavgc.com/teams/with/{slug}"
        try:
            teams = _fetch_metavgc_initial_teams(url)
        except Exception as e:
            print(f"  [{i+1}/{len(slugs_list)}] SKIP {slug}: {e}")
            time.sleep(REQUEST_DELAY)
            continue
        new = 0
        for t in teams:
            tid = t.get("id")
            if tid and tid not in seen_team_ids:
                seen_team_ids.add(tid)
                all_teams.append(t)
                new += 1
                for p in t.get("pokemon", []):
                    s = p.get("slug", "")
                    if s:
                        pokemon_slugs.add(s)
        if (i + 1) % 20 == 0:
            print(f"  [{i+1}/{len(slugs_list)}] slug={slug}, nuevos={new}, total={len(all_teams)}")
        time.sleep(REQUEST_DELAY)

    print(f"\n  Total equipos únicos de metavgc: {len(all_teams)}")

    if preview:
        print(f"\n  --- Preview equipos metavgc (primeros {preview_limit}) ---")
        for t in all_teams[:preview_limit]:
            print(f"  {t.get('tournament')} | #{t.get('placement')} | {t.get('player')}")
            print(f"  Pokepaste: {t.get('pokepaste')}")
            for p in t.get("pokemon", []):
                evs = t.get("evs") or p.get("evs", {})
                evs_str = " / ".join(f"{v} {k.upper()}" for k, v in evs.items() if v)
                print(f"    {p['name']} @ {p.get('item','')} | {p.get('ability','')} | {p.get('nature','')}")
                print(f"      EVs: {evs_str or 'none'}")
                print(f"      Moves: {', '.join(p.get('moves', []))}")
            print()
        return 0, 0

    # Insertar en DB
    total_teams = 0
    total_sets = 0
    not_found_log = []

    for t in all_teams:
        title = f"#{t.get('placement','?')} – {t.get('tournament','?')} – {t.get('player','?')}"
        source_url = _extract_metavgc_team_url(t)
        paste_url = t.get("pokepaste") or ""
        team_id = _insert_team(conn, title, source_url, paste_url)
        team_inserted = False
        for p in t.get("pokemon", []):
            # Datos del pokemon vienen del RSC, EVs ya en PE (0-32)
            poke_name = p.get("name", "")
            poke = _find_pokemon(conn, poke_name)
            if poke is None:
                not_found_log.append((poke_name, title))
                continue
            evs = p.get("evs", {})
            # Normalizar claves de EVs (el RSC usa hp/atk/def/spa/spd/spe)
            member = {
                "ability": p.get("ability", ""),
                "item": p.get("item", ""),
                "nature": (p.get("nature") or "hardy").lower(),
                "evs": {k: v for k, v in evs.items() if v},
                "ivs": {},
                "moves": p.get("moves", [])[:4],
            }
            _insert_set(conn, poke["id"], team_id, member)
            total_sets += 1
            team_inserted = True
        if team_inserted:
            total_teams += 1

        if total_teams % 100 == 0 and total_teams > 0:
            conn.commit()
            print(f"  ... {total_teams} equipos insertados, {total_sets} sets")

    conn.commit()
    print(f"\n  metavgc total: {total_teams} equipos, {total_sets} sets")
    if not_found_log:
        print(f"  No encontrados en DB ({len(not_found_log)}): {not_found_log[:10]}")
    return total_teams, total_sets


# ── Main ──

def main():
    preview = "--preview" in sys.argv

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    if preview:
        print("=" * 60)
        print("PREVIEW MODE — no se borra ni inserta nada")
        print("=" * 60)
        print("\n=== FUENTE 1: Google Sheets ===")
        import_google_sheets(conn, preview=True)
        print("\n=== FUENTE 2: metavgc.com ===")
        import_metavgc(conn, preview=True)
        conn.close()
        return

    skip_delete = "--import-only" in sys.argv

    # Confirmación
    print("=" * 60)
    print("RECONSTRUCCIÓN DE BASE DE DATOS")
    if skip_delete:
        print("Modo importación (sin borrar).")
    else:
        print("Se borrarán competitive_sets y teams y se reimportarán.")
    print("=" * 60)
    if not skip_delete:
        resp = input("¿Confirmar? (escribe 'si' para continuar): ").strip().lower()
        if resp != "si":
            print("Cancelado.")
            return

    # Fase 1: Borrar
    if not skip_delete:
        print("\n--- Fase 1: Borrar datos existentes ---")
        cur = conn.execute("DELETE FROM competitive_sets")
        print(f"  competitive_sets borradas: {cur.rowcount}")
        cur = conn.execute("DELETE FROM teams")
        print(f"  teams borrados: {cur.rowcount}")
        conn.commit()
        print("  Hecho.")
    else:
        print("\n--- Fase 1: Saltada (--import-only) ---")

    # Fase 2: Google Sheets
    print("\n--- Fase 2: Google Sheets ---")
    gs_teams, gs_sets = import_google_sheets(conn, preview=False)

    # Fase 3: metavgc
    mvgc_teams, mvgc_sets = import_metavgc(conn, preview=False)

    # Resumen final
    print("\n" + "=" * 60)
    print("RESUMEN FINAL")
    print(f"  Google Sheets: {gs_teams} equipos, {gs_sets} sets")
    print(f"  metavgc.com:   {mvgc_teams} equipos, {mvgc_sets} sets")
    totals = conn.execute(
        "SELECT format, COUNT(*) FROM competitive_sets GROUP BY format"
    ).fetchall()
    print(f"  competitive_sets total: {sum(r[1] for r in totals)}")
    total_teams = conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
    print(f"  teams total: {total_teams}")
    print("=" * 60)

    conn.close()


if __name__ == "__main__":
    main()
