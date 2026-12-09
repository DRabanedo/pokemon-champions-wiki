"""Buscador de equipos (/equipos), páginas de jugador y matriz de amenazas."""
import json
import re
import time

import pytest
from werkzeug.security import generate_password_hash

from src import team_index, user_db

PASSWORD = "test-password-123"


def _ids_on_page(conn, qs_ids):
    return sorted(qs_ids)


def _total(client, qs):
    """Nº de equipos que anuncia la página (el '<n> teams' del formulario)."""
    resp = client.get("/equipos" + qs)
    assert resp.status_code == 200, qs
    m = re.search(r"(\d+) teams?</span>", resp.get_data(as_text=True))
    assert m, qs
    return int(m.group(1))


# --- Utilidades puras ---------------------------------------------------------

@pytest.mark.parametrize("title,tournament,expected", [
    ("#1st - Raghav Malaviya at 2027 Las Vegas Pokémon VGC Regional Championships",
     "2027 Las Vegas Pokémon VGC Regional Championships", "Raghav Malaviya"),
    ("#3-3-0 - Vortex_bhai at 🏆 METAVGC ARENA #6 | REG M-D | $10 🏆",
     "🏆 METAVGC ARENA #6 | REG M-D | $10 🏆", "Vortex_bhai"),
    ("Worlds 2026 - 1st (SR) (August 28th) - Vikram T. [M-B]", "Worlds 2026", "Vikram T."),
    ("An early-meta team! (12 Apr 2026) - Chyr Wei [M-A]", "An early-meta team!", "Chyr Wei"),
])
def test_parse_player(title, tournament, expected):
    assert team_index.parse_player(title, tournament) == expected


@pytest.mark.parametrize("placement,rank", [
    ("1st", 1), ("Champion", 1), ("Finalist", 2), ("3rd Place", 3), ("Top 8", 8),
    ("63rd", 63), ("1st (SR)", 1), ("3-3-0", None), ("Day 2", None), (None, None),
])
def test_placement_rank(placement, rank):
    assert team_index.placement_rank(placement) == rank


# --- Buscador ---------------------------------------------------------------

def test_no_filters_counts_all_teams_with_sets(client, conn):
    expected = conn.execute(
        "SELECT COUNT(*) FROM teams t WHERE EXISTS (SELECT 1 FROM competitive_sets WHERE team_id = t.id)"
    ).fetchone()[0]
    assert _total(client, "") == expected


def test_regulation_filter_matches_index(client, conn):
    index = team_index.build_index(conn)
    with_sets = {r[0] for r in conn.execute("SELECT DISTINCT team_id FROM competitive_sets WHERE team_id IS NOT NULL")}
    for reg in ("M-A", "M-B", "M-C", "M-D"):
        expected = sum(1 for i, v in index.items() if v["regulation"] == reg and i in with_sets)
        assert _total(client, f"?reg={reg}") == expected, reg


@pytest.mark.parametrize("place,limit", [("winner", 1), ("top4", 4), ("top8", 8)])
def test_placement_filter(client, conn, place, limit):
    index = team_index.build_index(conn)
    with_sets = {r[0] for r in conn.execute("SELECT DISTINCT team_id FROM competitive_sets WHERE team_id IS NOT NULL")}
    expected = sum(1 for i, v in index.items() if i in with_sets and v["best"] is not None and v["best"] <= limit)
    assert expected > 0
    assert _total(client, f"?place={place}") == expected


def test_pokemon_filter_counts_and_narrows(client, conn):
    row = conn.execute(
        """SELECT p.name FROM competitive_sets cs JOIN pokemon p ON p.id = cs.pokemon_id
           WHERE cs.team_id IS NOT NULL GROUP BY p.name ORDER BY COUNT(DISTINCT cs.team_id) DESC LIMIT 1"""
    ).fetchone()
    name = row["name"]
    expected = conn.execute(
        """SELECT COUNT(DISTINCT cs.team_id) FROM competitive_sets cs JOIN pokemon p ON p.id = cs.pokemon_id
           WHERE cs.team_id IS NOT NULL AND (p.name = ? OR p.name LIKE ? || '-mega%')""",
        (name, name)).fetchone()[0]
    one = _total(client, f"?p={name}")
    assert one == expected
    # Dos Pokémon: nunca más equipos que con uno solo.
    other = conn.execute(
        """SELECT p.name FROM competitive_sets a JOIN competitive_sets b ON a.team_id = b.team_id AND a.id != b.id
           JOIN pokemon p ON p.id = b.pokemon_id JOIN pokemon pa ON pa.id = a.pokemon_id
           WHERE pa.name = ? AND p.name != ? LIMIT 1""", (name, name)).fetchone()
    both = _total(client, f"?p={name}&p={other['name']}")
    assert 0 < both <= one
    # Comas (enlaces antiguos) equivalen a parámetros repetidos.
    assert _total(client, f"?p={name},{other['name']}") == both


def test_combined_filters_and_shareable_state(client, conn):
    resp = client.get("/equipos?reg=M-C&place=top8&sort=place")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    # Los valores del formulario reflejan la URL (estado compartible).
    assert re.search(r'<option value="M-C"\s+selected', html)
    assert re.search(r'<option value="top8"\s+selected', html)
    assert _total(client, "?reg=M-C&place=top8") <= _total(client, "?reg=M-C")


def test_player_and_tournament_filters(client, conn):
    index = team_index.build_index(conn)
    with_sets = {r[0] for r in conn.execute("SELECT DISTINCT team_id FROM competitive_sets WHERE team_id IS NOT NULL")}
    name = next(v["player"] for i, v in index.items() if v["player"] and i in with_sets)
    key = team_index.player_key(name)
    expected = sum(1 for i, v in index.items()
                   if i in with_sets and key in team_index.player_key(v["player"]))
    assert _total(client, "?player=" + name.replace(" ", "+")) == expected
    tour = conn.execute("SELECT tournament FROM teams WHERE tournament != '' GROUP BY tournament "
                        "ORDER BY COUNT(*) DESC LIMIT 1").fetchone()[0]
    n_tour = conn.execute(
        "SELECT COUNT(*) FROM teams t WHERE tournament = ? AND EXISTS "
        "(SELECT 1 FROM competitive_sets WHERE team_id = t.id)", (tour,)).fetchone()[0]
    from urllib.parse import quote
    assert _total(client, "?tournament=" + quote(tour)) == n_tour


def test_nonsense_filters_are_200_and_empty(client):
    for qs in ("?p=zzz-no-existe", "?reg=XX", "?place=bogus&reg=M-A", "?player=%25%5F", "?page=999",
               "?p=a&p=b&p=c&p=d&p=e&p=f", "?tournament=nope"):
        assert client.get("/equipos" + qs).status_code == 200, qs
    assert _total(client, "?p=zzz-no-existe") == 0


def test_results_link_to_player_page(client, conn):
    html = client.get("/equipos?place=winner").get_data(as_text=True)
    assert "/jugador/" in html


# --- Jugadores ---------------------------------------------------------------

def test_players_ranking_and_page(client, conn):
    resp = client.get("/jugadores")
    assert resp.status_code == 200
    assert client.get("/jugadores?q=zzzzzz").status_code == 200
    index = team_index.build_index(conn)
    best = min((v for v in index.values() if v["best"] == 1), key=lambda v: v["player"] or "")
    page = client.get("/jugador/" + best["player"])
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert best["player"] in html
    assert "Most used" in html
    # Mayúsculas/minúsculas no importan
    assert client.get("/jugador/" + best["player"].upper()).status_code == 200


def test_unknown_player_404(client):
    assert client.get("/jugador/zzz-nadie-existe").status_code == 404


# --- Matriz de amenazas ---------------------------------------------------------

@pytest.fixture()
def logged_client(tmp_path, monkeypatch, conn):
    auth_file = tmp_path / "auth.json"
    auth_file.write_text(json.dumps({"password_hash": generate_password_hash(PASSWORD),
                                     "secret_key": "test-secret"}), encoding="utf-8")
    monkeypatch.setenv("AUTH_FILE", str(auth_file))
    udb = tmp_path / "user.db"
    monkeypatch.setenv("USER_DB_PATH", str(udb))
    uc = user_db.get_connection(udb)
    user_db.create_schema(uc)
    uc.execute("INSERT INTO my_teams (id, name) VALUES (1, 'Test team')")
    members = [
        ("garchomp", "Life Orb", "Rough Skin", "jolly", {"atk": 32, "spe": 32, "hp": 2},
         ["Earthquake", "Dragon Claw", "Rock Slide", "Protect"]),
        ("incineroar", "Sitrus Berry", "Intimidate", "careful", {"hp": 32, "spd": 32},
         ["Flare Blitz", "Knock Off", "Fake Out", "Parting Shot"]),
        ("rillaboom", "Assault Vest", "Grassy Surge", "adamant", {"atk": 32, "hp": 32},
         ["Grassy Glide", "Wood Hammer", "U-turn", "Fake Out"]),
        ("whimsicott", "Focus Sash", "Prankster", "timid", {"spe": 32},
         ["Tailwind", "Moonblast", "Encore", "Protect"]),
    ]
    for slot, (name, item, ability, nature, evs, moves) in enumerate(members, 1):
        pid = conn.execute("SELECT id FROM pokemon WHERE name = ?", (name,)).fetchone()
        if pid is None:
            continue
        uc.execute(
            "INSERT INTO my_team_members (team_id, slot, pokemon_id, item, ability, nature, level, evs, ivs, moves) "
            "VALUES (1, ?, ?, ?, ?, ?, 50, ?, '{}', ?)",
            (slot, pid[0], item, ability, nature, json.dumps(evs), json.dumps(moves)))
    uc.commit()
    uc.close()

    from src.web import app
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        token = sess["_csrf"]
    resp = client.post("/login", data={"password": PASSWORD, "csrf_token": token})
    assert resp.status_code in (302, 303)
    return client


def test_threat_matrix_requires_login(client):
    resp = client.get("/mis-equipos/1/amenazas")
    assert resp.status_code in (302, 303)
    assert "/login" in resp.headers["Location"]


def test_threat_matrix_renders_when_logged_in(logged_client):
    start = time.perf_counter()
    resp = logged_client.get("/mis-equipos/1/amenazas")
    elapsed = time.perf_counter() - start
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Threat matrix" in html
    assert "table-success" in html or "table-danger" in html or "table-warning" in html
    assert "Garchomp".lower() in html.lower()
    assert "handles poorly" in html
    assert elapsed < 3.0, f"threat matrix took {elapsed:.2f}s"


def test_threat_matrix_unknown_team_404(logged_client):
    assert logged_client.get("/mis-equipos/9999/amenazas").status_code == 404


def test_team_detail_links_to_threat_matrix(logged_client):
    html = logged_client.get("/mis-equipos/1").get_data(as_text=True)
    assert "/mis-equipos/1/amenazas" in html
