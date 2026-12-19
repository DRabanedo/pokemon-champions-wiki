#!/usr/bin/env python3
"""Recorta la tabla `items` a los objetos relevantes para Pokémon Champions.

`populate_items.py` inserta el catálogo COMPLETO de PokeAPI (2000+ objetos:
TMs, caramelos, ingredientes de sándwich, objetos de trama de los juegos
principales...), no solo los que tienen sentido en un combate competitivo de
Champions. Igual que con el roster de pokémon (ver prune_roster.py), no hay
ninguna lista oficial de "objetos legales en Champions", así que se conserva
un objeto si:
  - Pokémon Showdown (mod Champions) lo da por legal (`champions_items`, que
    rellena populate_showdown.py — p. ej. bayas sin uso registrado aún), o
  - aparece de verdad en algún set competitivo guardado (champions o
    championsvgc2026 — la señal más fuerte de que es legal y se usa), o
  - su categoría de PokeAPI es de las relevantes en combate (bayas, objetos
    held comunes, choice, bufandas, megapiedras, placas, Tera Shards...).

Uso: python scripts/prune_items.py [--dry-run]
"""

import json
import sqlite3
import sys
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "pokedex.db"

# Categorías de PokeAPI con objetos que tienen sentido en un combate
# competitivo. Deja fuera TMs, caramelos, objetos de trama, ingredientes de
# cocina/sándwich, etc. (ver la categoría completa con
# `SELECT DISTINCT category FROM items` si hace falta revisar esta lista).
BATTLE_CATEGORIES = {
    "held-items", "bad-held-items", "choice", "scarves", "status-cures",
    "type-enhancement", "type-protection", "stat-boosts", "in-a-pinch",
    "mega-stones", "species-specific", "plates", "tera-shard", "jewels",
    "nature-mints",
}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry_run = "--dry-run" in sys.argv
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    used_names = set()
    for row in conn.execute(
        "SELECT item FROM competitive_sets WHERE format IN ('champions', 'championsvgc2026') AND item IS NOT NULL"
    ):
        value = json.loads(row["item"])
        for opt in (value if isinstance(value, list) else [value]):
            if opt:
                # "King's Rock" y "King’s Rock" (apóstrofo tipográfico) -> kings-rock
                used_names.add(opt.lower().replace(" ", "-").replace("'", "").replace("’", ""))

    # Objetos legales en Champions según Showdown (los guarda populate_showdown
    # en `champions_items`, con id de Showdown = nombre sin guiones).
    try:
        champions_legal = {r["id"] for r in conn.execute("SELECT id FROM champions_items")}
    except sqlite3.OperationalError:
        champions_legal = set()
    if not champions_legal:
        print("AVISO: `champions_items` vacía (¿falló populate_showdown?): solo se usa uso + categoría.")

    all_items = conn.execute("SELECT id, name, category FROM items").fetchall()
    to_delete = [
        row["id"] for row in all_items
        if row["name"] not in used_names
        and row["category"] not in BATTLE_CATEGORIES
        and row["name"].replace("-", "") not in champions_legal
    ]

    missing_legal = sorted(champions_legal - {row["name"].replace("-", "") for row in all_items})
    if missing_legal:
        print(f"Legales en Champions (Showdown) que PokeAPI no tiene ({len(missing_legal)}): "
              f"{', '.join(missing_legal)}")

    print(f"Total objetos antes: {len(all_items)}")
    print(f"Con uso real o categoría de combate (se conservan): {len(all_items) - len(to_delete)}")
    print(f"Sin uso ni categoría relevante (se borran): {len(to_delete)}")

    unresolved_usage = sorted(used_names - {row["name"] for row in all_items})
    if unresolved_usage:
        print(f"\nObjetos usados en sets reales que no están en la tabla `items` ({len(unresolved_usage)}):")
        print(f"  {', '.join(unresolved_usage)}")
        print("  (puede que falten en populate_items.py — revisa si existen en PokeAPI)")

    if dry_run:
        print("\n=== DRY RUN — sin cambios ===")
        return

    if to_delete:
        placeholders = ",".join("?" * len(to_delete))
        conn.execute(f"DELETE FROM items WHERE id IN ({placeholders})", to_delete)
        conn.commit()

    print(f"\nTotal objetos después: {conn.execute('SELECT COUNT(*) FROM items').fetchone()[0]}")
    conn.close()


if __name__ == "__main__":
    main()
