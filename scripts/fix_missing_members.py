#!/usr/bin/env python3
"""Rellena los miembros que faltan en equipos con menos de 6 pokemon.

Re-fetcha el pokepaste de cada equipo incompleto, re-parsea con el parser
corregido, e inserta los pokemon que no estaban todavía en la DB.

Uso: python scripts/fix_missing_members.py
"""

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import requests

DB_PATH = Path(__file__).parent.parent / "pokedex.db"

# ── Parser corregido (copia de rebuild_db.py con el fix aplicado) ──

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


def _find_pokemon(conn, name: str):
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


def _parse_paste_block(block: str):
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

    # Manejar "Nickname (Species)", "Species (M/F)" y "Nickname (Species) (F)"
    paren = re.search(r'\(([^)]+)\)\s*$', species_part.strip())
    if paren:
        inner = paren.group(1).strip()
        if inner in ("M", "F", "♂", "♀"):
            remaining = species_part[: paren.start()].strip()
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


def _parse_pokepaste_html(html: str) -> list[dict]:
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
    members = []
    for block in blocks:
        parsed = _parse_paste_block(block)
        if parsed:
            members.append(parsed)
    return members


def _insert_set(conn, pokemon_id: int, team_id: int, member: dict):
    conn.execute(
        """INSERT INTO competitive_sets
           (pokemon_id, format, set_name, ability, item, nature, teratypes, evs, ivs, moves, team_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            pokemon_id, "champions", "",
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


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row

    # Equipos con paste URL y menos de 6 miembros
    incomplete = conn.execute("""
        SELECT t.id, t.title, t.paste_url, COUNT(cs.id) as cnt
        FROM teams t
        LEFT JOIN competitive_sets cs ON cs.team_id = t.id
        WHERE t.paste_url LIKE 'https://pokepast.es/%'
        GROUP BY t.id
        HAVING cnt < 6
        ORDER BY t.id
    """).fetchall()

    print(f"Equipos incompletos con paste URL: {len(incomplete)}")

    fixed = 0
    still_incomplete = 0
    not_found_names = {}

    for i, team in enumerate(incomplete):
        team_id = team["id"]
        paste_url = team["paste_url"]
        current_count = team["cnt"]

        try:
            r = requests.get(paste_url, timeout=20)
            r.raise_for_status()
        except Exception as e:
            print(f"  [{i+1}] SKIP {paste_url}: {e}")
            time.sleep(0.3)
            continue

        members = _parse_pokepaste_html(r.text)
        if not members:
            time.sleep(0.3)
            continue

        # Pokémon ya insertados en este equipo (para no duplicar)
        existing = set(
            row["name"] for row in conn.execute(
                "SELECT p.name FROM competitive_sets cs JOIN pokemon p ON p.id=cs.pokemon_id WHERE cs.team_id=?",
                (team_id,)
            ).fetchall()
        )

        added = 0
        for m in members:
            poke = _find_pokemon(conn, m["name"])
            if poke is None:
                not_found_names[m["name"]] = not_found_names.get(m["name"], 0) + 1
                continue
            if poke["name"] in existing:
                continue  # ya estaba
            _insert_set(conn, poke["id"], team_id, m)
            existing.add(poke["name"])
            added += 1

        if added > 0:
            fixed += 1
            if (i + 1) % 50 == 0 or added > 0:
                conn.commit()

        new_count = current_count + added
        if new_count < 6:
            still_incomplete += 1

        if (i + 1) % 100 == 0:
            print(f"  [{i+1}/{len(incomplete)}] corregidos={fixed}, aún incompletos={still_incomplete}")

        time.sleep(0.2)

    conn.commit()

    print(f"\nResumen:")
    print(f"  Equipos corregidos (añadido >=1 miembro): {fixed}")
    print(f"  Equipos aún incompletos: {still_incomplete}")
    if not_found_names:
        top = sorted(not_found_names.items(), key=lambda x: -x[1])[:20]
        print(f"  Pokemon no encontrados en DB ({len(not_found_names)} únicos):")
        for name, cnt in top:
            print(f"    {name}: {cnt} veces")

    # Distribución final
    dist = conn.execute("""
        SELECT member_count, COUNT(*) cnt FROM
        (SELECT team_id, COUNT(*) member_count FROM competitive_sets GROUP BY team_id)
        GROUP BY member_count ORDER BY member_count
    """).fetchall()
    print("\nDistribución final de miembros por equipo:")
    for r in dist:
        print(f"  {r[0]} miembros: {r[1]} equipos")

    conn.close()


if __name__ == "__main__":
    main()
