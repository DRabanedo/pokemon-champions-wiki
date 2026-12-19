"""Interfaz en inglés/español: selección de idioma, traducciones y búsqueda."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

PAGES = ["/", "/pokedex", "/moves-list", "/calculadora", "/velocidad", "/history", "/login",
         "/pokemon/garchomp", "/move/flamethrower", "/ability/intimidate", "/type/fire"]


@pytest.fixture()
def fresh():
    """Cliente nuevo (sin cookies) para cada test."""
    from src.web import app
    app.config["TESTING"] = True
    return app.test_client()


def _html_lang(html):
    return re.search(r'<html lang="(\w+)"', html).group(1)


@pytest.mark.parametrize("page", PAGES)
def test_pages_render_in_both_languages(fresh, page):
    for lang in ("en", "es"):
        fresh.set_cookie("lang", lang)
        resp = fresh.get(page, follow_redirects=True)
        assert resp.status_code == 200, (page, lang)
        assert _html_lang(resp.get_data(as_text=True)) == lang


def test_known_strings_are_translated(fresh):
    fresh.set_cookie("lang", "en")
    assert "Meta Teams" in fresh.get("/").get_data(as_text=True)
    fresh.set_cookie("lang", "es")
    body = fresh.get("/").get_data(as_text=True)
    assert "Equipos del meta" in body and "Meta Teams" not in body


def test_error_pages_follow_language(fresh):
    fresh.set_cookie("lang", "es")
    resp = fresh.get("/ruta-inexistente")
    assert resp.status_code == 404
    body = resp.get_data(as_text=True)
    assert _html_lang(body) == "es" and "Página no encontrada" in body


def test_accept_language_and_default(fresh):
    assert _html_lang(fresh.get("/").get_data(as_text=True)) == "en"
    assert _html_lang(fresh.get("/", headers={"Accept-Language": "es-ES,es;q=0.9,en;q=0.5"}).get_data(as_text=True)) == "es"
    assert _html_lang(fresh.get("/", headers={"Accept-Language": "fr,de;q=0.8"}).get_data(as_text=True)) == "en"
    # la cookie gana a la cabecera
    fresh.set_cookie("lang", "en")
    assert _html_lang(fresh.get("/", headers={"Accept-Language": "es"}).get_data(as_text=True)) == "en"


def test_toggle_sets_cookie_and_redirects(fresh):
    resp = fresh.get("/lang/es?next=/pokedex")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/pokedex")
    cookie = resp.headers["Set-Cookie"]
    assert "lang=es" in cookie and "SameSite=Lax" in cookie and "Max-Age=31536000" in cookie
    assert _html_lang(fresh.get("/").get_data(as_text=True)) == "es"
    fresh.get("/lang/en")
    assert _html_lang(fresh.get("/").get_data(as_text=True)) == "en"


@pytest.mark.parametrize("target", ["https://evil.example/x", "//evil.example", "/\\evil.example", "javascript:alert(1)"])
def test_toggle_rejects_offsite_next(fresh, target):
    loc = fresh.get("/lang/es", query_string={"next": target}).headers["Location"]
    assert "evil" not in loc and "javascript" not in loc
    assert loc.startswith("/")


def test_toggle_works_behind_login(fresh):
    # una ruta privada redirige a login, pero el selector de idioma sigue siendo público
    resp = fresh.get("/lang/es?next=/mis-equipos")
    assert resp.status_code == 302


def test_spanish_names_in_game_data(fresh):
    fresh.set_cookie("lang", "es")
    body = fresh.get("/move/flamethrower").get_data(as_text=True)
    assert "Lanzallamas" in body
    fresh.set_cookie("lang", "en")
    assert "Lanzallamas" not in fresh.get("/move/flamethrower").get_data(as_text=True)


def test_spanish_search_finds_moves_and_pokemon(fresh):
    resp = fresh.get("/buscar", query_string={"q": "lanzallamas", "categoria": "move"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/move/flamethrower")
    resp = fresh.get("/buscar", query_string={"q": "Garchomp"})
    assert resp.headers["Location"].endswith("/pokemon/garchomp")
    # parcial y sin tildes
    resp = fresh.get("/buscar", query_string={"q": "lanzallam", "categoria": "move"})
    assert resp.status_code in (200, 302)
    assert "flamethrower" in (resp.headers.get("Location", "") + resp.get_data(as_text=True))


def test_autocomplete_returns_label_and_english_value(fresh):
    fresh.set_cookie("lang", "es")
    data = fresh.get("/api/names/move").get_json()
    entry = next(e for e in data if e["value"] == "flamethrower")
    assert entry["label"] == "Lanzallamas"
    fresh.set_cookie("lang", "en")
    entry = next(e for e in fresh.get("/api/names/move").get_json() if e["value"] == "flamethrower")
    assert entry["label"] == "flamethrower"


def test_team_finder_accepts_spanish_pokemon_name(fresh):
    resp = fresh.get("/equipos", query_string={"p": "Garchomp"})
    assert resp.status_code == 200


def test_translate_helpers():
    from src.i18n import parse_accept_language, translate
    assert translate("Meta Teams") == "Meta Teams"  # fuera de petición: inglés
    assert translate("Hello %(n)s", n=3) == "Hello 3"
    assert parse_accept_language("es-AR,es;q=0.8") == "es"
    assert parse_accept_language("") is None


def test_translation_checker_reports_no_missing():
    import check_translations
    found, es, missing, _unused = check_translations.check()
    assert not missing, f"Faltan en es.json: {missing[:10]}"
    assert found and json.loads(check_translations.ES_JSON.read_text(encoding="utf-8")) == es
    # los marcadores %(x)s de cada traducción deben coincidir con los de su original
    for key, value in es.items():
        assert sorted(re.findall(r"%\((\w+)\)s", key)) == sorted(re.findall(r"%\((\w+)\)s", value)), key


def test_spanish_off_in_production_hides_toggle_and_ignores_cookie(monkeypatch):
    """Con solo inglés activo (lo que hay publicado): sin botón EN/ES y ni la
    cookie ni el navegador en español cambian el idioma."""
    from src import i18n
    from src.web import app
    monkeypatch.setattr(i18n, "ENABLED", ("en",))
    fresh = app.test_client()
    fresh.set_cookie("lang", "es")
    html = fresh.get("/", headers={"Accept-Language": "es-ES,es"}).get_data(as_text=True)
    assert _html_lang(html) == "en"
    assert "/lang/es" not in html and "/lang/en" not in html
    assert fresh.get("/lang/es?next=/").headers["Set-Cookie"].startswith("lang=en")
