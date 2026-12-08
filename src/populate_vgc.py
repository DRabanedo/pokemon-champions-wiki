"""ETL: descarga sets competitivos de VGC desde el dataset abierto de pkmn/smogon
(el mismo que usa Pokémon Showdown) y los guarda en pokedex.db.
"""

import json

from . import db
from .api_client import get_json
from .roster import resolve_pokemon_id

FORMAT = "championsvgc2026"
SETS_URL = f"https://raw.githubusercontent.com/pkmn/smogon/main/data/sets/{FORMAT}.json"


def populate_vgc_sets(conn):
    # Nunca en caché: son estadísticas de uso que pkmn/smogon actualiza con
    # el tiempo; si se cachea, el "refresco" nunca vería datos nuevos.
    data = get_json(SETS_URL, use_cache=False)
    conn.execute("DELETE FROM competitive_sets WHERE format = ?", (FORMAT,))

    inserted = 0
    skipped = []
    for showdown_name, sets in data.items():
        pokemon_id = resolve_pokemon_id(conn, showdown_name)
        if pokemon_id is None:
            skipped.append(showdown_name)
            continue
        for set_name, info in sets.items():
            conn.execute(
                """INSERT INTO competitive_sets
                   (pokemon_id, format, set_name, ability, item, nature, teratypes, evs, ivs, moves)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pokemon_id,
                    FORMAT,
                    set_name,
                    json.dumps(info.get("ability")),
                    json.dumps(info.get("item")),
                    json.dumps(info.get("nature")),
                    json.dumps(info.get("teratypes")),
                    json.dumps(info.get("evs", {})),
                    json.dumps(info.get("ivs", {})),
                    json.dumps(info.get("moves", [])),
                ),
            )
            inserted += 1

    conn.commit()
    print(f"Sets competitivos insertados: {inserted} ({FORMAT})")
    if skipped:
        print(f"Pokémon sin coincidencia en pokedex.db ({len(skipped)}): {', '.join(skipped)}")


def main():
    conn = db.get_connection()
    db.create_schema(conn)
    populate_vgc_sets(conn)
    conn.close()


if __name__ == "__main__":
    main()
