"""Wiki Pokémon por línea de comandos, sobre la base de datos pokedex.db."""

import argparse
import sys
from types import SimpleNamespace

from rich.console import Console
from rich.table import Table

from . import db

console = Console()

MAX_ROWS = 25


def _find_pokemon(conn, name):
    name = name.lower().replace(" ", "-")
    row = conn.execute("SELECT * FROM pokemon WHERE name = ?", (name,)).fetchone()
    if row:
        return row
    matches = conn.execute(
        "SELECT * FROM pokemon WHERE name LIKE ? ORDER BY id LIMIT 10", (f"%{name}%",)
    ).fetchall()
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        console.print(f"[yellow]Varios pokémon coinciden con '{name}':[/yellow]")
        for r in matches:
            console.print(f"  #{r['id']:04d} {r['name']}")
        return None
    return None


def show_pokemon(conn, name):
    pokemon = _find_pokemon(conn, name)
    if pokemon is None:
        if conn.execute("SELECT 1 FROM pokemon WHERE name LIKE ?", (f"%{name.lower()}%",)).fetchone() is None:
            console.print(f"[red]No se encontró ningún pokémon llamado '{name}'.[/red]")
        return

    species = conn.execute("SELECT * FROM pokemon_species WHERE id = ?", (pokemon["species_id"],)).fetchone()

    console.rule(f"#{pokemon['id']:04d} {pokemon['name'].upper()}")

    types = conn.execute(
        """SELECT t.name FROM pokemon_types pt JOIN types t ON t.id = pt.type_id
           WHERE pt.pokemon_id = ? ORDER BY pt.slot""",
        (pokemon["id"],),
    ).fetchall()
    console.print(f"Tipo(s): {', '.join(t['name'] for t in types)}")
    console.print(f"Altura: {pokemon['height'] / 10} m   Peso: {pokemon['weight'] / 10} kg")

    if species:
        console.print(f"Generación: {species['generation']}")
        if species["is_legendary"]:
            console.print("[bold yellow]Pokémon legendario[/bold yellow]")
        if species["is_mythical"]:
            console.print("[bold magenta]Pokémon mítico[/bold magenta]")
        if species["flavor_text"]:
            console.print(f"\n{species['flavor_text']}\n")

        if species["evolves_from_species_id"]:
            prev = conn.execute(
                "SELECT name FROM pokemon_species WHERE id = ?", (species["evolves_from_species_id"],)
            ).fetchone()
            if prev:
                console.print(f"Evoluciona de: {prev['name']}")

        next_evo = conn.execute(
            "SELECT name FROM pokemon_species WHERE evolves_from_species_id = ?", (species["id"],)
        ).fetchall()
        if next_evo:
            console.print(f"Evoluciona a: {', '.join(r['name'] for r in next_evo)}")

    stats_table = Table(title="Estadísticas base")
    stats_table.add_column("Stat")
    stats_table.add_column("Valor", justify="right")
    for label, key in [
        ("HP", "hp"), ("Ataque", "attack"), ("Defensa", "defense"),
        ("At. Especial", "special_attack"), ("Def. Especial", "special_defense"), ("Velocidad", "speed"),
    ]:
        stats_table.add_row(label, str(pokemon[key]))
    console.print(stats_table)

    abilities = conn.execute(
        """SELECT a.name, a.short_effect, pa.is_hidden FROM pokemon_abilities pa
           JOIN abilities a ON a.id = pa.ability_id
           WHERE pa.pokemon_id = ? ORDER BY pa.slot""",
        (pokemon["id"],),
    ).fetchall()
    ab_table = Table(title="Habilidades")
    ab_table.add_column("Nombre")
    ab_table.add_column("Oculta", justify="center")
    ab_table.add_column("Efecto")
    for a in abilities:
        ab_table.add_row(a["name"], "Sí" if a["is_hidden"] else "No", a["short_effect"] or "")
    console.print(ab_table)

    moves = conn.execute(
        """SELECT m.name, pm.learn_method, pm.level_learned_at FROM pokemon_moves pm
           JOIN moves m ON m.id = pm.move_id
           WHERE pm.pokemon_id = ?
           ORDER BY pm.learn_method, pm.level_learned_at, m.name""",
        (pokemon["id"],),
    ).fetchall()

    by_method = {}
    for m in moves:
        by_method.setdefault(m["learn_method"], []).append(m)

    for method, items in by_method.items():
        move_table = Table(title=f"Movimientos · {method} ({len(items)})")
        move_table.add_column("Nivel", justify="right")
        move_table.add_column("Movimiento")
        for it in items[:MAX_ROWS]:
            level = str(it["level_learned_at"]) if it["level_learned_at"] else "-"
            move_table.add_row(level, it["name"])
        if len(items) > MAX_ROWS:
            move_table.add_row("...", f"y {len(items) - MAX_ROWS} más")
        console.print(move_table)


def show_move(conn, name):
    name = name.lower().replace(" ", "-")
    move = conn.execute("SELECT * FROM moves WHERE name = ?", (name,)).fetchone()
    if not move:
        console.print(f"[red]No se encontró el movimiento '{name}'.[/red]")
        return

    type_row = conn.execute("SELECT name FROM types WHERE id = ?", (move["type_id"],)).fetchone()

    console.rule(move["name"].upper())
    console.print(f"Tipo: {type_row['name'] if type_row else '-'}")
    console.print(f"Categoría: {move['damage_class'] or '-'}")
    console.print(f"Poder: {move['power'] if move['power'] is not None else '-'}")
    console.print(f"Precisión: {move['accuracy'] if move['accuracy'] is not None else '-'}")
    console.print(f"PP: {move['pp']}")
    console.print(f"Prioridad: {move['priority']}")
    console.print(f"Generación: {move['generation']}")
    if move["effect"]:
        console.print(f"\nEfecto: {move['effect']}")

    count = conn.execute("SELECT COUNT(*) AS c FROM pokemon_moves WHERE move_id = ?", (move["id"],)).fetchone()["c"]
    console.print(f"\nLo pueden aprender {count} pokémon (formas incluidas).")


def show_ability(conn, name):
    name = name.lower().replace(" ", "-")
    ability = conn.execute("SELECT * FROM abilities WHERE name = ?", (name,)).fetchone()
    if not ability:
        console.print(f"[red]No se encontró la habilidad '{name}'.[/red]")
        return

    console.rule(ability["name"].upper())
    console.print(f"Generación: {ability['generation']}")
    if ability["effect"]:
        console.print(f"\n{ability['effect']}\n")

    pokemons = conn.execute(
        """SELECT p.name, pa.is_hidden FROM pokemon_abilities pa
           JOIN pokemon p ON p.id = pa.pokemon_id
           WHERE pa.ability_id = ? ORDER BY p.id""",
        (ability["id"],),
    ).fetchall()

    table = Table(title=f"Pokémon con esta habilidad ({len(pokemons)})")
    table.add_column("Pokémon")
    table.add_column("Oculta", justify="center")
    for p in pokemons[:MAX_ROWS]:
        table.add_row(p["name"], "Sí" if p["is_hidden"] else "No")
    if len(pokemons) > MAX_ROWS:
        table.add_row("...", f"y {len(pokemons) - MAX_ROWS} más")
    console.print(table)


def show_type(conn, name):
    name = name.lower()
    type_row = conn.execute("SELECT * FROM types WHERE name = ?", (name,)).fetchone()
    if not type_row:
        console.print(f"[red]No se encontró el tipo '{name}'.[/red]")
        return

    console.rule(type_row["name"].upper())

    console.print("[bold]Como atacante:[/bold]")
    for label, mult in [("Hace x2 de daño a", 2.0), ("Hace x0.5 de daño a", 0.5), ("No afecta a", 0.0)]:
        targets = conn.execute(
            """SELECT t.name FROM type_effectiveness te JOIN types t ON t.id = te.defending_type_id
               WHERE te.attacking_type_id = ? AND te.multiplier = ?""",
            (type_row["id"], mult),
        ).fetchall()
        if targets:
            console.print(f"  {label}: {', '.join(t['name'] for t in targets)}")

    console.print("\n[bold]Como defensor:[/bold]")
    for label, mult in [("Recibe x2 de daño de", 2.0), ("Recibe x0.5 de daño de", 0.5), ("Es inmune a", 0.0)]:
        sources = conn.execute(
            """SELECT t.name FROM type_effectiveness te JOIN types t ON t.id = te.attacking_type_id
               WHERE te.defending_type_id = ? AND te.multiplier = ?""",
            (type_row["id"], mult),
        ).fetchall()
        if sources:
            console.print(f"  {label}: {', '.join(t['name'] for t in sources)}")

    count = conn.execute("SELECT COUNT(*) AS c FROM pokemon_types WHERE type_id = ?", (type_row["id"],)).fetchone()["c"]
    console.print(f"\nHay {count} pokémon (incl. formas) de tipo {type_row['name']}.")


def search_pokemon(conn, args):
    conditions = []
    params = []
    joins = ""

    if args.type_name:
        joins += " JOIN pokemon_types pt ON pt.pokemon_id = p.id JOIN types t ON t.id = pt.type_id"
        conditions.append("t.name = ?")
        params.append(args.type_name.lower())

    for attr, column in [
        ("min_hp", "p.hp"),
        ("min_attack", "p.attack"),
        ("min_defense", "p.defense"),
        ("min_special_attack", "p.special_attack"),
        ("min_special_defense", "p.special_defense"),
        ("min_speed", "p.speed"),
    ]:
        value = getattr(args, attr)
        if value is not None:
            conditions.append(f"{column} >= ?")
            params.append(value)

    species_join = ""
    if args.legendary or args.mythical or args.generation:
        species_join = " JOIN pokemon_species s ON s.id = p.species_id"
        if args.legendary:
            conditions.append("s.is_legendary = 1")
        if args.mythical:
            conditions.append("s.is_mythical = 1")
        if args.generation:
            conditions.append("s.generation = ?")
            params.append(args.generation.lower())

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT DISTINCT p.id, p.name, p.hp, p.attack, p.defense, p.special_attack, p.special_defense, p.speed
        FROM pokemon p{joins}{species_join}
        {where_clause}
        ORDER BY p.id
        LIMIT ?
    """
    params.append(args.limit)
    rows = conn.execute(query, params).fetchall()

    if not rows:
        console.print("[yellow]No se encontraron pokémon con esos filtros.[/yellow]")
        return

    table = Table(title=f"Resultados ({len(rows)})")
    for col in ["#", "Nombre", "HP", "Atq", "Def", "AtE", "DefE", "Vel"]:
        table.add_column(col, justify="right" if col != "Nombre" else "left")
    for r in rows:
        table.add_row(
            str(r["id"]), r["name"], str(r["hp"]), str(r["attack"]), str(r["defense"]),
            str(r["special_attack"]), str(r["special_defense"]), str(r["speed"]),
        )
    console.print(table)


MENU_OPTIONS = {
    "1": "Ver un pokémon",
    "2": "Ver un movimiento",
    "3": "Ver una habilidad",
    "4": "Ver un tipo (efectividades)",
    "5": "Buscar pokémon con filtros",
    "0": "Salir",
}


def _pause():
    console.input("\n[dim](Pulsa Enter para volver al menú...)[/dim]")


def _ask_int(prompt):
    value = console.input(prompt).strip()
    return int(value) if value else None


def _interactive_search(conn):
    console.print("\n[bold]Búsqueda avanzada[/bold] (deja en blanco para omitir un filtro)")
    type_name = console.input("Tipo (ej. fire, water...): ").strip() or None
    min_hp = _ask_int("HP mínimo: ")
    min_attack = _ask_int("Ataque mínimo: ")
    min_defense = _ask_int("Defensa mínima: ")
    min_special_attack = _ask_int("At. especial mínimo: ")
    min_special_defense = _ask_int("Def. especial mínima: ")
    min_speed = _ask_int("Velocidad mínima: ")
    legendary = console.input("¿Solo legendarios? (s/n): ").strip().lower().startswith("s")
    mythical = console.input("¿Solo míticos? (s/n): ").strip().lower().startswith("s")
    generation = console.input("Generación (ej. generation-i, en blanco para todas): ").strip() or None

    args = SimpleNamespace(
        type_name=type_name,
        min_hp=min_hp,
        min_attack=min_attack,
        min_defense=min_defense,
        min_special_attack=min_special_attack,
        min_special_defense=min_special_defense,
        min_speed=min_speed,
        legendary=legendary,
        mythical=mythical,
        generation=generation,
        limit=50,
    )
    search_pokemon(conn, args)


def interactive_menu(conn):
    console.print("\n[bold cyan]=== Wiki Pokémon ===[/bold cyan]")
    while True:
        console.print("\n[bold]¿Qué quieres consultar?[/bold]")
        for key, label in MENU_OPTIONS.items():
            console.print(f"  {key}. {label}")
        choice = console.input("\n> ").strip()

        if choice == "1":
            name = console.input("Nombre del pokémon: ").strip()
            if name:
                show_pokemon(conn, name)
                _pause()
        elif choice == "2":
            name = console.input("Nombre del movimiento: ").strip()
            if name:
                show_move(conn, name)
                _pause()
        elif choice == "3":
            name = console.input("Nombre de la habilidad: ").strip()
            if name:
                show_ability(conn, name)
                _pause()
        elif choice == "4":
            name = console.input("Nombre del tipo: ").strip()
            if name:
                show_type(conn, name)
                _pause()
        elif choice == "5":
            _interactive_search(conn)
            _pause()
        elif choice == "0":
            console.print("¡Hasta luego!")
            break
        else:
            console.print("[red]Opción no válida.[/red]")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Wiki Pokémon: consulta pokémon, movimientos, habilidades y tipos")
    subparsers = parser.add_subparsers(dest="command")

    p_menu = subparsers.add_parser("menu", help="Menú interactivo (recomendado)")

    p_pokemon = subparsers.add_parser("pokemon", help="Ver la ficha de un pokémon")
    p_pokemon.add_argument("name")

    p_move = subparsers.add_parser("move", help="Ver los detalles de un movimiento")
    p_move.add_argument("name")

    p_ability = subparsers.add_parser("ability", help="Ver los detalles de una habilidad")
    p_ability.add_argument("name")

    p_type = subparsers.add_parser("type", help="Ver la tabla de efectividad de un tipo")
    p_type.add_argument("name")

    p_search = subparsers.add_parser("search", help="Buscar pokémon por filtros")
    p_search.add_argument("--type", dest="type_name")
    p_search.add_argument("--min-hp", type=int)
    p_search.add_argument("--min-attack", type=int)
    p_search.add_argument("--min-defense", type=int)
    p_search.add_argument("--min-special-attack", type=int)
    p_search.add_argument("--min-special-defense", type=int)
    p_search.add_argument("--min-speed", type=int)
    p_search.add_argument("--legendary", action="store_true")
    p_search.add_argument("--mythical", action="store_true")
    p_search.add_argument("--generation")
    p_search.add_argument("--limit", type=int, default=50)

    args = parser.parse_args()
    conn = db.get_connection()

    if args.command is None or args.command == "menu":
        interactive_menu(conn)
    elif args.command == "pokemon":
        show_pokemon(conn, args.name)
    elif args.command == "move":
        show_move(conn, args.name)
    elif args.command == "ability":
        show_ability(conn, args.name)
    elif args.command == "type":
        show_type(conn, args.name)
    elif args.command == "search":
        search_pokemon(conn, args)

    conn.close()


if __name__ == "__main__":
    main()
