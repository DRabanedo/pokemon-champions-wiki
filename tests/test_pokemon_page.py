"""Ficha de pokémon (panel Smogon, compañeros, export) y página de equipo."""
import pytest


def test_smogon_panel_for_incineroar(client):
    html = client.get("/pokemon/incineroar").get_data(as_text=True)
    assert "Ladder stats (Smogon)" in html
    assert "Source: Smogon monthly ladder stats" in html
    assert "battles" in html
    assert "data-showdown-copy" in html          # botón en las tarjetas de sets
    assert "Open in calculator" in html


def test_regulation_selector_param(client):
    assert client.get("/pokemon/incineroar?reg=M-B").status_code == 200
    assert client.get("/pokemon/incineroar?reg=ZZZ").status_code == 200


def test_page_without_smogon_data(client, conn):
    row = conn.execute(
        "SELECT p.name FROM pokemon p WHERE p.id NOT IN (SELECT pokemon_id FROM smogon_usage) "
        "ORDER BY p.id LIMIT 1").fetchone()
    if row is None:
        pytest.skip("todos los pokémon tienen datos de Smogon")
    resp = client.get(f"/pokemon/{row['name']}")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Ladder stats (Smogon)" not in html
    assert "No Smogon ladder data" in html


def test_team_page_has_export_button(client, conn):
    team_id = conn.execute("SELECT team_id FROM competitive_sets WHERE team_id IS NOT NULL "
                           "GROUP BY team_id HAVING COUNT(*) >= 4 LIMIT 1").fetchone()[0]
    html = client.get(f"/equipos/{team_id}").get_data(as_text=True)
    assert "Copy team for Showdown" in html
    assert "Ability:" in html          # el paste va incrustado en data-showdown-copy
