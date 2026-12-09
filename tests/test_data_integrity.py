"""Invariantes de datos de pokedex.db (espejo de la comprobación de salud de update_all)."""
import pytest


def one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()[0]


def test_roster_sizes(conn):
    assert one(conn, "SELECT COUNT(*) FROM pokemon") >= 100
    assert 100 <= one(conn, "SELECT COUNT(*) FROM items") <= 1000


def test_every_pokemon_has_types_abilities_moves(conn):
    for table, label in (("pokemon_types", "tipos"), ("pokemon_abilities", "habilidades"),
                         ("pokemon_moves", "movimientos")):
        missing = [r[0] for r in conn.execute(
            f"SELECT name FROM pokemon p WHERE NOT EXISTS "
            f"(SELECT 1 FROM {table} t WHERE t.pokemon_id = p.id)")]
        assert not missing, f"pokémon sin {label}: {missing[:10]}"


def test_no_pokemon_without_sprite(conn):
    n = one(conn, "SELECT COUNT(*) FROM pokemon WHERE sprite_url IS NULL OR sprite_url=''")
    assert n == 0, f"{n} pokémon sin sprite"


def test_sets_reference_valid_pokemon(conn):
    bad = one(conn, "SELECT COUNT(*) FROM competitive_sets cs WHERE NOT EXISTS "
                    "(SELECT 1 FROM pokemon p WHERE p.id = cs.pokemon_id)")
    assert bad == 0


@pytest.mark.parametrize("fmt", ["champions", "championsvgc2026", "replica"])
def test_formats_have_sets(conn, fmt):
    assert one(conn, "SELECT COUNT(*) FROM competitive_sets WHERE format=?", fmt) > 0


def test_regulations_present(conn):
    assert one(conn, "SELECT COUNT(*) FROM regulations") > 0


def test_move_changes_nonempty(conn):
    assert one(conn, "SELECT COUNT(*) FROM move_changes") > 0
    assert one(conn, "SELECT COUNT(*) FROM moves WHERE flags IS NOT NULL") > 0


def _mult(conn, atk, dfn):
    return one(conn,
               "SELECT multiplier FROM type_effectiveness te "
               "JOIN types a ON a.id = te.attacking_type_id "
               "JOIN types d ON d.id = te.defending_type_id WHERE a.name=? AND d.name=?",
               atk, dfn)


@pytest.mark.parametrize("atk,dfn,expected", [
    ("fire", "grass", 2), ("water", "fire", 2), ("electric", "ground", 0),
    ("normal", "ghost", 0), ("ghost", "normal", 0), ("dragon", "fairy", 0),
    ("fairy", "dragon", 2), ("steel", "fairy", 2), ("fire", "water", 0.5),
    ("fighting", "ghost", 0), ("psychic", "dark", 0), ("poison", "steel", 0),
])
def test_type_chart(conn, atk, dfn, expected):
    assert _mult(conn, atk, dfn) == expected
