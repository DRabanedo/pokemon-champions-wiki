#!/usr/bin/env python3
"""Recorta la tabla `pokemon` al roster real de Pokémon Champions.

`populate.py` (sin --limit) inserta los ~1350 pokémon de PokeAPI, no solo los
disponibles en Champions (el juego solo usa formas plenamente evolucionadas
y un subconjunto de legendarios/especies concretas). Este script borra
cualquier pokémon que:
  - no sea legal en Champions según Showdown (`champions_pokemon`, la
    rellena populate_showdown con el mod vigente: así el roster sigue solo a
    cada regulación nueva), y
  - no esté en SEED_ROSTER (la lista de referencia mantenida a mano en
    src/champions_roster_seed.json de pokémon confirmados como legales), y
  - no tenga ningún set competitivo (de ninguna fuente: champions,
    championsvgc2026, replica o user) ni aparezca en las estadísticas de uso
    de Smogon (`smogon_usage`) — un pokémon con uso real se conserva
    aunque todavía no esté en SEED_ROSTER, así no hace falta tocar la
    lista a mano cada vez que aparece uno nuevo en los datos, y
  - no esté en KEEP_EXCEPTIONS (pokémon Champions reales que por lo que sea
    no han aparecido todavía en ningún set ni en la lista de referencia).

Pensado para ejecutarse SIEMPRE después de `populate.py` y de los scripts
`populate_vgc.py` / `populate_champions.py` / `populate_replicas.py` /
`populate_smogon.py` (en ese orden), nunca antes: si se ejecuta antes de repoblar los sets, borraría del
roster cualquier pokémon nuevo que solo tenga datos (no esté aún en
SEED_ROSTER) por falta de esos datos.

Uso: python scripts/prune_roster.py [--dry-run]
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from src.populate_showdown import _species_id  # noqa: E402
from src.roster import KEEP_EXCEPTIONS, SEED_ROSTER  # noqa: E402

DB_PATH = Path(__file__).parent.parent / "pokedex.db"


def main():
    dry_run = "--dry-run" in sys.argv
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    with_sets = {
        r["pokemon_id"]
        for r in conn.execute("SELECT DISTINCT pokemon_id FROM competitive_sets").fetchall()
    }
    # Pokémon que aparecen en las estadísticas de uso de Smogon (ladder real de
    # Champions): son legales aunque nadie los haya llevado a un torneo.
    # La tabla puede no existir en una BD antigua.
    try:
        with_usage = {
            r["pokemon_id"]
            for r in conn.execute("SELECT DISTINCT pokemon_id FROM smogon_usage").fetchall()
        }
    except sqlite3.OperationalError:
        with_usage = set()
    all_pokemon = conn.execute(
        "SELECT p.id, p.name, p.is_default, s.name AS species FROM pokemon p "
        "LEFT JOIN pokemon_species s ON s.id = p.species_id").fetchall()
    # Especies legales en Champions según Showdown (populate_showdown).
    try:
        legal = {r["id"] for r in conn.execute("SELECT id FROM champions_pokemon")}
    except sqlite3.OperationalError:
        legal = set()

    def _legal_ids(row):
        """Ids de Showdown con los que casa un pokémon: el suyo y, si es la
        forma por defecto de su especie, el de la especie (Showdown llama
        'lycanroc' a lo que PokeAPI llama 'lycanroc-midday')."""
        ids = {_species_id(row["name"])}
        if row["is_default"] and row["species"]:
            ids.add(row["species"].replace("-", ""))
        return ids

    if not legal:
        print("AVISO: `champions_pokemon` vacía (¿falló populate_showdown?): solo se usan datos + lista de referencia.")
    else:
        matched = set().union(*(_legal_ids(row) for row in all_pokemon))
        missing = sorted(legal - matched)
        if missing:
            print(f"Legales en Champions (Showdown) sin forma en PokeAPI ({len(missing)}; formas "
                  f"cosméticas o de combate, normal): {', '.join(missing)}")

    def _keep(row):
        return (row["id"] in with_sets or row["id"] in with_usage
                or bool(_legal_ids(row) & legal)
                or row["name"] in SEED_ROSTER or row["name"] in KEEP_EXCEPTIONS)

    to_delete = [row["id"] for row in all_pokemon if not _keep(row)]

    print(f"Total pokémon antes: {len(all_pokemon)}")
    print(f"En la lista de referencia, con datos reales o excepción (se conservan): {len(all_pokemon) - len(to_delete)}")
    print(f"Ni en la lista de referencia ni con datos (se borran): {len(to_delete)}")

    if dry_run:
        print("\n=== DRY RUN — sin cambios ===")
        return

    if to_delete:
        placeholders = ",".join("?" * len(to_delete))
        conn.execute(f"DELETE FROM pokemon_types WHERE pokemon_id IN ({placeholders})", to_delete)
        conn.execute(f"DELETE FROM pokemon_abilities WHERE pokemon_id IN ({placeholders})", to_delete)
        conn.execute(f"DELETE FROM pokemon_moves WHERE pokemon_id IN ({placeholders})", to_delete)
        conn.execute(f"DELETE FROM pokemon WHERE id IN ({placeholders})", to_delete)
        conn.commit()

    total_after = conn.execute("SELECT COUNT(*) FROM pokemon").fetchone()[0]
    invalid = conn.execute(
        "SELECT COUNT(*) FROM competitive_sets cs WHERE NOT EXISTS "
        "(SELECT 1 FROM pokemon p WHERE p.id = cs.pokemon_id)"
    ).fetchone()[0]
    print(f"\nTotal pokémon después: {total_after}")
    print(f"competitive_sets con FK inválida: {invalid}")
    if invalid:
        print("  ¡Atención! Hay sets huérfanos — probablemente un pokemon_id duplicado")
        print("  (p.ej. basculegion-male vs basculegion) necesita un remap antes de podar.")

    conn.close()


if __name__ == "__main__":
    main()
