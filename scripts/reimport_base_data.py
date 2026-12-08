#!/usr/bin/env python3
"""Reimporta datos base (pokemon, moves, abilities, items, tipos) desde pokebase.app.

Estrategia:
- Types:   UPSERT — preserva IDs existentes, agrega tipos nuevos.
- Moves:   DELETE + INSERT — competitive_sets guarda nombres en texto, no IDs.
- Abilities: DELETE + INSERT — ídem.
- Items:   DELETE + INSERT — ídem.
- Pokemon: UPDATE si existe por slug (preserva ID para competitive_sets), INSERT si es nuevo.
- Junction tables (pokemon_types, pokemon_abilities, pokemon_moves): DELETE + INSERT.

Uso:
    python scripts/reimport_base_data.py          # importa todo
    python scripts/reimport_base_data.py --dry-run  # muestra estadísticas sin tocar la DB
"""

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import requests

DB_PATH = Path(__file__).parent.parent / "pokedex.db"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

BASE_URL = "https://pokebase.app/pokemon-champions"
PAGES = {
    "pokemon":   f"{BASE_URL}/pokemon",
    "moves":     f"{BASE_URL}/moves",
    "abilities": f"{BASE_URL}/abilities",
    "items":     f"{BASE_URL}/items",
}


# ──────────────────────────────────────────────────────────────────────────────
# Fetching RSC data
# ──────────────────────────────────────────────────────────────────────────────

def _fetch_rsc_docs(url: str, min_docs: int = 5) -> list:
    """Fetch a pokebase RSC page, find the chunk containing the docs array, return it as a list."""
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()

    # All RSC data chunks in the page
    raw_chunks = re.findall(r'self\.__next_f\.push\(\[1,(\".*?\")\]\)', r.text, re.DOTALL)

    best_chunk = None
    best_size = 0
    for raw in raw_chunks:
        try:
            d = json.loads(raw)
        except Exception:
            continue
        if '"totalDocs":' not in d or '"docs":[' not in d:
            continue
        if len(d) > best_size:
            best_size = len(d)
            best_chunk = d

    if best_chunk is None:
        raise RuntimeError(f"No docs chunk found in {url}")

    # Extract the docs array from the RSC string
    docs_match = re.search(r'"docs":\s*(\[)', best_chunk)
    if not docs_match:
        raise RuntimeError(f"Could not locate 'docs' array in RSC chunk from {url}")

    start = docs_match.start(1)
    depth = 0
    end = start
    for i, ch in enumerate(best_chunk[start:]):
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
            if depth == 0:
                end = start + i + 1
                break

    docs = json.loads(best_chunk[start:end])
    total_match = re.search(r'"totalDocs":(\d+)', best_chunk)
    total = int(total_match.group(1)) if total_match else len(docs)
    print(f"  {url.split('/')[-1]}: {len(docs)} docs en RSC (totalDocs={total})")
    return docs


# ──────────────────────────────────────────────────────────────────────────────
# Types
# ──────────────────────────────────────────────────────────────────────────────

def _collect_types(pokemon_list: list, moves_list: list) -> set:
    types = set()
    for p in pokemon_list:
        for t in p.get("type", []):
            if t.get("slug"):
                types.add(t["slug"])
    for m in moves_list:
        t = m.get("type", {})
        if isinstance(t, dict) and t.get("slug"):
            types.add(t["slug"])
    return types


def _upsert_types(conn, type_slugs: set) -> dict:
    """Insert missing types, return slug→id map for all known types."""
    existing = {r[0]: r[1] for r in conn.execute("SELECT name, id FROM types")}
    for slug in sorted(type_slugs):
        if slug not in existing:
            conn.execute("INSERT INTO types (name) VALUES (?)", (slug,))
            existing[slug] = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    return existing


# ──────────────────────────────────────────────────────────────────────────────
# Moves
# ──────────────────────────────────────────────────────────────────────────────

# The pokebase.app API does not expose priority, so we maintain a hardcoded map
# of all non-zero-priority moves (Gen 9 values). Everything else gets 0.
_MOVE_PRIORITY: dict[str, int] = {
    "helping-hand": 5,
    "baneful-bunker": 4, "detect": 4, "endure": 4, "kings-shield": 4,
    "magic-coat": 4, "max-guard": 4, "obstruct": 4, "protect": 4,
    "silk-trap": 4, "snatch": 4, "spiky-shield": 4,
    "fake-out": 3, "follow-me": 3, "quick-guard": 3, "rage-powder": 3, "wide-guard": 3,
    "extreme-speed": 2, "feint": 2, "first-impression": 2,
    "accelerock": 1, "ally-switch": 1, "aqua-jet": 1, "baby-doll-eyes": 1,
    "bide": 1, "bullet-punch": 1, "ice-shard": 1, "jet-punch": 1,
    "mach-punch": 1, "quick-attack": 1, "shadow-sneak": 1, "sucker-punch": 1,
    "vacuum-wave": 1, "water-shuriken": 1,
    "beak-blast": -3, "focus-punch": -3, "shell-trap": -3,
    "counter": -5, "metal-burst": -5, "mirror-coat": -5,
    "circle-throw": -6, "dragon-tail": -6, "roar": -6, "whirlwind": -6,
    "trick-room": -7,
}


def _import_moves(conn, moves_list: list, type_map: dict, dry_run: bool) -> dict:
    """DELETE all moves and re-insert from pokebase. Returns slug→id map."""
    if not dry_run:
        conn.execute("DELETE FROM pokemon_moves")
        conn.execute("DELETE FROM moves")

    slug_to_id = {}
    for i, m in enumerate(moves_list, 1):
        slug = m.get("slug", "")
        name = m.get("name", slug)
        type_obj = m.get("type", {})
        type_id = type_map.get(type_obj.get("slug", "")) if isinstance(type_obj, dict) else None
        power = m.get("power")
        pp = m.get("pp")
        damage_class = m.get("damageClass", "")
        description = m.get("description", "")
        priority = _MOVE_PRIORITY.get(slug, 0)

        if not dry_run:
            conn.execute(
                """INSERT INTO moves (name, type_id, power, pp, accuracy, priority, damage_class, short_effect)
                   VALUES (?, ?, ?, ?, NULL, ?, ?, ?)""",
                (slug, type_id, power, pp, priority, damage_class, description),
            )
            slug_to_id[slug] = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        else:
            slug_to_id[slug] = i

    return slug_to_id


# ──────────────────────────────────────────────────────────────────────────────
# Abilities
# ──────────────────────────────────────────────────────────────────────────────

def _import_abilities(conn, abilities_list: list, dry_run: bool) -> dict:
    """DELETE all abilities and re-insert from pokebase. Returns slug→id map."""
    if not dry_run:
        conn.execute("DELETE FROM pokemon_abilities")
        conn.execute("DELETE FROM abilities")

    slug_to_id = {}
    for i, a in enumerate(abilities_list, 1):
        slug = a.get("slug", "")
        name = a.get("name", slug)
        description = a.get("description", "")

        if not dry_run:
            conn.execute(
                "INSERT INTO abilities (name, short_effect) VALUES (?, ?)",
                (slug, description),
            )
            slug_to_id[slug] = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        else:
            slug_to_id[slug] = i

    return slug_to_id


# ──────────────────────────────────────────────────────────────────────────────
# Items
# ──────────────────────────────────────────────────────────────────────────────

def _import_items(conn, items_list: list, dry_run: bool) -> None:
    """DELETE all items and re-insert from pokebase."""
    if not dry_run:
        conn.execute("DELETE FROM items")

    for it in items_list:
        slug = it.get("slug", "")
        name = it.get("name", slug)
        icon = it.get("icon", {})
        sprite = icon.get("url") if isinstance(icon, dict) else None
        description = it.get("description", "")

        if not dry_run:
            conn.execute(
                "INSERT INTO items (name, display_name, sprite_url, short_effect) VALUES (?, ?, ?, ?)",
                (slug, name, sprite, description),
            )


# ──────────────────────────────────────────────────────────────────────────────
# Pokemon
# ──────────────────────────────────────────────────────────────────────────────

def _flatten_pokemon(pokemon_list: list) -> list:
    """Expand megaVariants into the flat list with normalised structure matching base pokemon."""
    flat = []
    for p in pokemon_list:
        flat.append(p)
        for mv in p.get("megaVariants", []):
            label = mv.get("label")  # "X", "Y", or None
            if label:
                slug = f"{p['slug']}-mega-{label.lower()}"
            else:
                slug = f"{p['slug']}-mega"

            # megaAbility may be a dict {slug, name, ...} or None
            mega_ab = mv.get("megaAbility")
            abilities = [mega_ab] if isinstance(mega_ab, dict) and mega_ab.get("slug") else []

            flat.append({
                "slug": slug,
                "nationalNumber": p.get("nationalNumber"),
                "hp":             mv.get("megaHp"),
                "attack":         mv.get("megaAttack"),
                "defense":        mv.get("megaDefense"),
                "specialAttack":  mv.get("megaSpecialAttack"),
                "specialDefense": mv.get("megaSpecialDefense"),
                "speed":          mv.get("megaSpeed"),
                "type":           mv.get("megaTypes", []),
                "abilities":      abilities,
                "moves":          p.get("moves", []),  # inherit base moves
                "icon":           None,  # no sprite for mega form — preserve existing
            })
    return flat


def _import_pokemon(conn, pokemon_list: list, type_map: dict, move_map: dict,
                    ability_map: dict, dry_run: bool) -> None:
    """UPDATE existing pokemon rows in-place, INSERT new ones.
    Then rebuild pokemon_types, pokemon_abilities, pokemon_moves."""

    flat = _flatten_pokemon(pokemon_list)

    # Build current DB id map
    db_map = {r[0]: r[1] for r in conn.execute("SELECT name, id FROM pokemon")}

    if not dry_run:
        conn.execute("DELETE FROM pokemon_types")
        conn.execute("DELETE FROM pokemon_abilities")
        conn.execute("DELETE FROM pokemon_moves")

    updated = 0
    inserted = 0
    type_rows = []
    ability_rows = []
    move_rows = []
    unmatched_types = set()
    unmatched_abilities = set()
    unmatched_moves = set()

    for p in flat:
        slug = p.get("slug", "")
        if not slug:
            continue

        hp  = p.get("hp")
        atk = p.get("attack")
        def_ = p.get("defense")
        spa = p.get("specialAttack")
        spd = p.get("specialDefense")
        spe = p.get("speed")
        species_id = p.get("nationalNumber")
        icon = p.get("icon", {})
        sprite = icon.get("url") if isinstance(icon, dict) else None

        if slug in db_map:
            poke_id = db_map[slug]
            if not dry_run:
                conn.execute(
                    """UPDATE pokemon SET
                       hp=?, attack=?, defense=?, special_attack=?, special_defense=?, speed=?,
                       sprite_url=COALESCE(?, sprite_url), species_id=?
                       WHERE id=?""",
                    (hp, atk, def_, spa, spd, spe, sprite, species_id, poke_id),
                )
            updated += 1
        else:
            if not dry_run:
                conn.execute(
                    """INSERT INTO pokemon
                       (name, species_id, hp, attack, defense, special_attack, special_defense, speed, sprite_url)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (slug, species_id, hp, atk, def_, spa, spd, spe, sprite),
                )
                poke_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                db_map[slug] = poke_id
            else:
                poke_id = 9999
            inserted += 1

        # Collect junction rows
        for slot, t in enumerate(p.get("type", []), 1):
            t_slug = t.get("slug", "") if isinstance(t, dict) else ""
            t_id = type_map.get(t_slug)
            if t_id:
                type_rows.append((poke_id, t_id, slot))
            elif t_slug:
                unmatched_types.add(t_slug)

        for slot, a in enumerate(p.get("abilities", []), 1):
            a_slug = a.get("slug", "") if isinstance(a, dict) else ""
            a_id = ability_map.get(a_slug)
            if a_id:
                ability_rows.append((poke_id, a_id, 0, slot))
            elif a_slug:
                unmatched_abilities.add(a_slug)

        for m in p.get("moves", []):
            m_slug = m.get("slug", "") if isinstance(m, dict) else ""
            m_id = move_map.get(m_slug)
            if m_id:
                move_rows.append((poke_id, m_id, "champion", 0))
            elif m_slug:
                unmatched_moves.add(m_slug)

    # Deduplicate junction rows (safety against slug collisions)
    type_rows   = list({(r[0], r[1]): r for r in type_rows}.values())
    ability_rows = list({(r[0], r[1]): r for r in ability_rows}.values())
    move_rows   = list({(r[0], r[1]): r for r in move_rows}.values())

    if not dry_run:
        conn.executemany(
            "INSERT OR IGNORE INTO pokemon_types (pokemon_id, type_id, slot) VALUES (?, ?, ?)", type_rows
        )
        conn.executemany(
            "INSERT OR IGNORE INTO pokemon_abilities (pokemon_id, ability_id, is_hidden, slot) VALUES (?, ?, ?, ?)",
            ability_rows,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO pokemon_moves (pokemon_id, move_id, learn_method, level_learned_at) VALUES (?, ?, ?, ?)",
            move_rows,
        )

    print(f"  Pokemon: {updated} actualizados, {inserted} nuevos")
    print(f"  pokemon_types: {len(type_rows)} filas")
    print(f"  pokemon_abilities: {len(ability_rows)} filas")
    print(f"  pokemon_moves: {len(move_rows)} filas")
    if unmatched_types:
        print(f"  AVISO tipos no encontrados: {sorted(unmatched_types)}")
    if unmatched_abilities:
        print(f"  AVISO habilidades no encontradas ({len(unmatched_abilities)}): {sorted(unmatched_abilities)[:10]}")
    if unmatched_moves:
        print(f"  AVISO movimientos no encontrados ({len(unmatched_moves)}): {sorted(unmatched_moves)[:10]}")


# ──────────────────────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────────────────────

def main():
    dry_run = "--dry-run" in sys.argv

    print("=== Reimportando datos base desde pokebase.app ===")
    if dry_run:
        print("(DRY RUN — sin cambios en la DB)")
    print()

    # 1. Fetch all data
    print("Descargando datos...")
    pokemon_list = _fetch_rsc_docs(PAGES["pokemon"])
    time.sleep(0.5)
    moves_list = _fetch_rsc_docs(PAGES["moves"])
    time.sleep(0.5)
    abilities_list = _fetch_rsc_docs(PAGES["abilities"])
    time.sleep(0.5)
    items_list = _fetch_rsc_docs(PAGES["items"])

    print(f"\nTotales descargados:")
    print(f"  Pokemon: {len(pokemon_list)}")
    print(f"  Moves:   {len(moves_list)}")
    print(f"  Abilities: {len(abilities_list)}")
    print(f"  Items:   {len(items_list)}")

    # Quick sanity sample
    if pokemon_list:
        p = pokemon_list[0]
        print(f"\nMuestra pokemon[0]: slug={p.get('slug')} hp={p.get('hp')} types={[t.get('slug') for t in p.get('type',[])]} megas={len(p.get('megaVariants',[]))}")
    if moves_list:
        m = moves_list[0]
        print(f"Muestra move[0]: slug={m.get('slug')} type={m.get('type',{}).get('slug')} power={m.get('power')} class={m.get('damageClass')}")

    if dry_run:
        flat = _flatten_pokemon(pokemon_list)
        type_slugs = _collect_types(pokemon_list, moves_list)
        print(f"\nDRY RUN stats:")
        print(f"  Pokemon total (con megas): {len(flat)}")
        print(f"  Tipos únicos: {len(type_slugs)} -> {sorted(type_slugs)}")
        return

    if not dry_run:
        ans = input("\nEsto BORRA moves, abilities, items y ACTUALIZA pokemon. Continuar? [s/N]: ").strip().lower()
        if ans != "s":
            print("Cancelado.")
            return

    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")

    try:
        print("\nImportando tipos...")
        type_slugs = _collect_types(pokemon_list, moves_list)
        type_map = _upsert_types(conn, type_slugs)
        print(f"  {len(type_map)} tipos en DB (upsert)")

        print("\nImportando movimientos...")
        move_map = _import_moves(conn, moves_list, type_map, dry_run)
        print(f"  {len(move_map)} movimientos insertados")

        print("\nImportando habilidades...")
        ability_map = _import_abilities(conn, abilities_list, dry_run)
        print(f"  {len(ability_map)} habilidades insertadas")

        print("\nImportando objetos...")
        _import_items(conn, items_list, dry_run)
        print(f"  {len(items_list)} objetos insertados")

        print("\nImportando pokemon + junction tables...")
        _import_pokemon(conn, pokemon_list, type_map, move_map, ability_map, dry_run)

        conn.commit()
        print("\nDone. Commit OK.")

        # Final counts
        print("\nConteo final:")
        for tbl in ["pokemon", "moves", "abilities", "items", "pokemon_types", "pokemon_abilities", "pokemon_moves", "types"]:
            cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            print(f"  {tbl}: {cnt}")

    except Exception as e:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
