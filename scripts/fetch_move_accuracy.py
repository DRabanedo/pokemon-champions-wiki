#!/usr/bin/env python3
"""Actualiza accuracy y short_effect en la tabla moves desde pokebase.app.

Fuente: https://pokebase.app/pokemon-champions/moves (RSC chunk)
- accuracy: entero o NULL (movimientos que siempre impactan, sin verificación de precisión)
- short_effect: descripción del movimiento

Uso: python scripts/fetch_move_accuracy.py
"""

import json
import re
import sqlite3
from pathlib import Path

import requests

DB_PATH = Path(__file__).parent.parent / "pokedex.db"
MOVES_URL = "https://pokebase.app/pokemon-champions/moves"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def _fetch_moves_from_pokebase() -> list[dict]:
    r = requests.get(MOVES_URL, headers=HEADERS, timeout=30)
    r.raise_for_status()

    raw_chunks = re.findall(r'self\.__next_f\.push\(\[1,(\".*?\")\]\)', r.text, re.DOTALL)
    best_chunk, best_size = None, 0
    for raw in raw_chunks:
        try:
            d = json.loads(raw)
            if "totalDocs" in d and "docs" in d and len(d) > best_size:
                best_size = len(d)
                best_chunk = d
        except Exception:
            pass

    if not best_chunk:
        raise RuntimeError("No se encontró el chunk de movimientos en pokebase")

    docs_match = re.search(r'"docs":\s*(\[)', best_chunk)
    start = docs_match.start(1)
    depth, end = 0, start
    for i, ch in enumerate(best_chunk[start:]):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                end = start + i + 1
                break

    return json.loads(best_chunk[start:end])


def main():
    print("Descargando movimientos de pokebase...")
    moves_list = _fetch_moves_from_pokebase()
    print(f"Movimientos en pokebase: {len(moves_list)}")

    with_acc = sum(1 for m in moves_list if "accuracy" in m)
    print(f"  Con accuracy: {with_acc}, sin accuracy (siempre impactan): {len(moves_list) - with_acc}")

    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row

    updated_acc = 0
    updated_desc = 0
    not_found = []

    for m in moves_list:
        slug = m["slug"]
        accuracy = m.get("accuracy")
        description = m.get("description", "")

        row = conn.execute("SELECT id, short_effect FROM moves WHERE name=?", (slug,)).fetchone()
        if row is None:
            not_found.append(slug)
            continue

        parts, params = ["accuracy=?"], [accuracy]
        updated_acc += 1

        if not row["short_effect"] and description:
            parts.append("short_effect=?")
            params.append(description)
            updated_desc += 1

        params.append(row["id"])
        conn.execute(f"UPDATE moves SET {', '.join(parts)} WHERE id=?", params)

    conn.commit()

    null_count = conn.execute("SELECT COUNT(*) FROM moves WHERE accuracy IS NULL").fetchone()[0]
    print(f"\nActualizados: accuracy={updated_acc}, short_effect relleno={updated_desc}")
    if not_found:
        print(f"No encontrados en DB: {not_found}")
    print(f"Moves con accuracy NULL: {null_count} (movimientos que siempre impactan o no aplica)")
    conn.close()


if __name__ == "__main__":
    main()
