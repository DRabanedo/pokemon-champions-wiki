#!/usr/bin/env python3
"""Actualiza pokedex.db con la información más reciente de todas las fuentes.

Orquesta, EN ESTE ORDEN (importa: los scrapers de sets necesitan que los
pokémon ya existan; las podas de roster/objetos necesitan que los sets ya
se hayan vuelto a descargar, si no se quedarían sin nada que conservar):

  1. populate          — PokeAPI: tipos, habilidades, movimientos, especies,
                          pokémon (TODOS, no solo los de Champions)
  2. populate_showdown  — Pokémon Showdown (mod Champions): superpone datos de
                          movimientos (cambios de Champions, flags, descripciones)
  3. populate_items     — PokeAPI: objetos (TODOS, 2000+, no solo los de Champions)
  4. populate_vgc       — pkmn/smogon: estadísticas de uso "championsvgc2026"
  5. populate_champions — metavgc.com: equipos de torneo reales (sets completos)
  6. populate_replicas  — victoryroad.pro: equipos con código de réplica
  7. populate_smogon    — smogon.com/stats: uso mensual (habilidades, objetos,
                          repartos, compañeros...) por regulación M-A..M-D.
                          Va ANTES de prune_roster: resuelve nombres contra
                          la tabla `pokemon` sin podar y prune_roster conserva
                          a los pokémon que aparecen en `smogon_usage`
  8. prune_roster       — recorta `pokemon` a los que tienen algún set real,
                          uso en Smogon o están en la lista de referencia
  9. prune_items        — recorta `items` a los relevantes en combate
 10. populate_regulations — victoryroad.pro: resumen de qué añadió cada
                          regulación (fechas, pokémon, megas, objetos nuevos)

Al final corre una comprobación de salud y avisa (sin fallar) si algo
sospechoso ha pasado — p.ej. un scraper que de repente devuelve 0 resultados,
señal de que una web ha cambiado de estructura (ya ha pasado antes con
metavgc.com y con pokebase.app).

Uso: python scripts/update_all.py
     python scripts/update_all.py --skip-full-pokemon   (solo refresca sets,
     sin tocar la tabla `pokemon`; más rápido si no esperas pokémon nuevos)
"""

import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src import (  # noqa: E402
    db, populate, populate_champions, populate_items, populate_regulations, populate_replicas, populate_showdown, populate_smogon, populate_vgc,
)

DB_PATH = Path(__file__).parent.parent / "pokedex.db"


def _step(title):
    print(f"\n{'=' * 60}\n{title}\n{'=' * 60}")


def _run_script(name):
    import subprocess
    result = subprocess.run(
        [sys.executable, str(Path(__file__).parent / name)],
        cwd=str(Path(__file__).parent.parent),
    )
    return result.returncode == 0


def smogon_health(conn, problems):
    """Avisa si el formato Smogon más reciente no tiene filas y lista lo cargado."""
    formats = conn.execute(
        "SELECT format, month, battles, pokemon_count FROM smogon_formats WHERE cutoff=1760 "
        "ORDER BY month, format").fetchall()
    print(f"Smogon: {len(formats)} formato/mes cargados "
          f"({conn.execute('SELECT COUNT(*) FROM smogon_usage').fetchone()[0]} filas de uso, "
          f"{conn.execute('SELECT COUNT(*) FROM smogon_details').fetchone()[0]} de detalle)")
    for f in formats:
        print(f"  {f['month']}  {f['format']:<32} {f['pokemon_count']} pokémon, {f['battles']} batallas")
    if not formats:
        problems.append("Smogon: 0 formatos cargados — smogon.com/stats pudo cambiar su listado o los nombres de formato")
        return
    newest = formats[-1]
    for f in reversed(formats):  # el más reciente por mes (en empate, cualquiera de ese mes)
        if f["month"] == newest["month"]:
            rows = conn.execute(
                "SELECT COUNT(*) FROM smogon_usage WHERE format=? AND month=? AND cutoff=1760",
                (f["format"], f["month"])).fetchone()[0]
            if rows == 0:
                problems.append(f"Smogon: 0 filas para el formato más reciente {f['format']} ({f['month']})")
    orphan = conn.execute(
        "SELECT COUNT(*) FROM smogon_usage u WHERE NOT EXISTS (SELECT 1 FROM pokemon p WHERE p.id=u.pokemon_id)"
    ).fetchone()[0]
    if orphan:
        problems.append(f"{orphan} filas de smogon_usage apuntan a un pokémon podado (¿prune_roster antes de populate_smogon?)")


def health_check(conn):
    print("\n--- Comprobación de salud ---")
    problems = []

    total_pokemon = conn.execute("SELECT COUNT(*) FROM pokemon").fetchone()[0]
    print(f"Pokémon en el roster: {total_pokemon}")
    if total_pokemon < 100:
        problems.append(f"Solo {total_pokemon} pokémon — ¿populate.py falló o la poda se ejecutó sin datos?")

    missing_sprites = conn.execute(
        "SELECT COUNT(*) FROM pokemon WHERE sprite_url IS NULL OR sprite_url=''"
    ).fetchone()[0]
    print(f"Pokémon sin sprite: {missing_sprites}")
    if missing_sprites:
        problems.append(f"{missing_sprites} pokémon sin sprite (puede ser normal para formas recién añadidas a PokeAPI)")

    total_items = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    print(f"Objetos: {total_items}")
    if total_items < 100:
        problems.append(f"Solo {total_items} objetos — ¿prune_items.py se ejecutó sin sets para comparar?")
    elif total_items > 1000:
        problems.append(f"{total_items} objetos — parece que prune_items.py no se ejecutó (catálogo completo sin recortar)")

    for fmt in ("champions", "championsvgc2026", "replica"):
        cnt = conn.execute("SELECT COUNT(*) FROM competitive_sets WHERE format=?", (fmt,)).fetchone()[0]
        print(f"Sets '{fmt}': {cnt}")
        if cnt == 0:
            problems.append(
                f"'{fmt}' tiene 0 sets — probablemente la web de origen cambió de estructura "
                f"y el scraper ya no encuentra nada (no da error, solo deja de encontrar datos)."
            )

    invalid_fk = conn.execute(
        "SELECT COUNT(*) FROM competitive_sets cs WHERE NOT EXISTS "
        "(SELECT 1 FROM pokemon p WHERE p.id = cs.pokemon_id)"
    ).fetchone()[0]
    print(f"competitive_sets con pokemon_id inválido: {invalid_fk}")

    smogon_health(conn, problems)

    total_regs = conn.execute("SELECT COUNT(*) FROM regulations").fetchone()[0]
    winner_teams = conn.execute("SELECT COUNT(*) FROM teams WHERE placement IN ('1st', 'Champion')").fetchone()[0]
    print(f"Regulaciones: {total_regs}, equipos ganadores: {winner_teams}")
    if total_regs == 0:
        problems.append("0 regulaciones — victoryroad.pro/champions-regulations/ puede haber cambiado de estructura")
    if invalid_fk:
        problems.append(f"{invalid_fk} sets apuntan a un pokémon que ya no existe (revisar roster.SLUG_REMAPS)")

    overlaid = conn.execute("SELECT COUNT(*) FROM moves WHERE flags IS NOT NULL").fetchone()[0]
    total_moves = conn.execute("SELECT COUNT(*) FROM moves").fetchone()[0]
    change_rows = conn.execute("SELECT COUNT(*) FROM move_changes").fetchone()[0]
    change_moves = conn.execute("SELECT COUNT(DISTINCT move_id) FROM move_changes").fetchone()[0]
    print(f"Movimientos con datos de Showdown: {overlaid}/{total_moves}")
    print(f"Cambios de movimientos en Champions (move_changes): {change_rows} campos en {change_moves} movimientos")
    if overlaid == 0:
        problems.append(
            "0 movimientos superpuestos desde Showdown — ¿falló populate_showdown (Node/npm) "
            "o cambió el nombre del mod en tools/showdown/export_moves.js?"
        )

    print()
    if problems:
        print(f"[!] {len(problems)} aviso(s):")
        for p in problems:
            print(f"  - {p}")
    else:
        print("Todo OK.")
    return problems


def main():
    # Sin esto, al redirigir stdout (no-tty) Python usa buffer completo y el
    # texto de los sub-scripts (prune_roster, prune_items, que heredan el
    # mismo stdout) puede aparecer "antes de tiempo" en el log aunque se
    # ejecuten después — confuso de depurar si no se sabe que es solo orden
    # de impresión, no de ejecución.
    sys.stdout.reconfigure(line_buffering=True)
    skip_full_pokemon = "--skip-full-pokemon" in sys.argv
    start = time.time()

    if not skip_full_pokemon:
        _step("1/10 — populate.py (PokeAPI: tipos, habilidades, movimientos, especies, pokémon)")
        sys.argv = ["populate.py"]  # populate.main() parsea argv con argparse
        populate.main()
    else:
        print("Saltando populate.py (--skip-full-pokemon)")

    _step("2/10 — populate_showdown.py (Pokémon Showdown: movimientos del mod Champions)")
    conn = db.get_connection()
    db.create_schema(conn)
    populate_showdown.populate_showdown(conn)
    conn.close()

    _step("3/10 — populate_items.py (PokeAPI: objetos)")
    conn = db.get_connection()
    db.create_schema(conn)
    populate_items.populate_items(conn)
    conn.close()

    _step("4/10 — populate_vgc.py (pkmn/smogon: championsvgc2026)")
    conn = db.get_connection()
    db.create_schema(conn)
    populate_vgc.populate_vgc_sets(conn)
    conn.close()

    _step("5/10 — populate_champions.py (metavgc.com)")
    conn = db.get_connection()
    db.create_schema(conn)
    populate_champions.populate_champions_sets(conn)
    conn.close()

    _step("6/10 — populate_replicas.py (victoryroad.pro)")
    conn = db.get_connection()
    db.create_schema(conn)
    populate_replicas.populate_replica_teams(conn)
    conn.close()

    _step("7/10 — populate_smogon.py (smogon.com/stats: uso mensual por regulación)")
    conn = db.get_connection()
    db.create_schema(conn)
    populate_smogon.populate_smogon(conn)
    conn.close()

    _step("8/10 — prune_roster.py (recorta `pokemon` al roster real de Champions)")
    _run_script("prune_roster.py")

    _step("9/10 — prune_items.py (recorta `items` a los relevantes en combate)")
    _run_script("prune_items.py")

    _step("10/10 — populate_regulations.py (victoryroad.pro: resumen de regulaciones)")
    conn = db.get_connection()
    db.create_schema(conn)
    populate_regulations.populate_regulations(conn)
    conn.close()

    conn = db.get_connection()
    db.create_schema(conn)
    health_check(conn)
    # Marca de tiempo del pipeline (no el mtime del archivo): la web la
    # muestra como "Data updated" en el pie de página.
    db.set_meta(conn, "last_update", time.strftime("%Y-%m-%d"))
    conn.close()

    elapsed = time.time() - start
    print(f"\nTerminado en {elapsed:.0f}s.")


if __name__ == "__main__":
    main()
