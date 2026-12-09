"""Portada, regulaciones, SEO (robots/sitemap/404), paginación y pie de página."""
import re

import pytest

MAX_BYTES = 150 * 1024


@pytest.mark.parametrize("path", ["/", "/regulaciones", "/robots.txt", "/sitemap.xml", "/history", "/velocidad"])
def test_pages_ok(client, path):
    assert client.get(path).status_code == 200


def test_home_is_data_driven(client):
    html = client.get("/").get_data(as_text=True)
    assert "Current regulation" in html
    assert "Top 10 usage" in html
    assert "Latest tournament winners" in html
    assert 'rel="canonical"' in html and 'property="og:image"' in html


def test_404_page(client):
    r = client.get("/esta-ruta-no-existe")
    assert r.status_code == 404
    html = r.get_data(as_text=True)
    assert "Page not found" in html and "Data updated" in html


def test_robots_and_sitemap(client):
    robots = client.get("/robots.txt").get_data(as_text=True)
    for path in ("/mis-equipos", "/sets-input", "/database", "/login"):
        assert f"Disallow: {path}" in robots
    assert "Sitemap:" in robots
    xml = client.get("/sitemap.xml").get_data(as_text=True)
    for frag in ("/pokemon/", "/move/", "/ability/", "/type/", "/equipos/", "/pokedex", "/regulaciones"):
        assert frag in xml
    assert "/mis-equipos" not in xml


def test_footer_shows_update_date(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r"Data updated: <time datetime=\"\d{4}-\d{2}-\d{2}\"", html)


@pytest.mark.parametrize("path", ["/pokedex", "/moves-list"])
def test_list_pages_are_light(client, path):
    assert len(client.get(path).data) < MAX_BYTES


def test_pokedex_filters_server_side(client):
    all_html = client.get("/pokedex").get_data(as_text=True)
    fire = client.get("/pokedex?type=fire&sort=name").get_data(as_text=True)
    assert 'class="col poke-card"' in fire
    assert fire.count("type-fire") >= 1
    assert "?page=2" in all_html or "page=2" in all_html
    assert client.get("/pokedex?page=99999").status_code == 200


def test_moves_list_search_and_pages(client):
    html = client.get("/moves-list?q=flamethrower").get_data(as_text=True)
    assert "/move/flamethrower" in html
    assert client.get("/moves-list?page=2").status_code == 200
