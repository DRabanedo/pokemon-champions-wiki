"""Humo de las páginas públicas: 200 en las buenas, 404 (nunca 500) en las falsas.

No se comprueba el texto de las páginas, solo códigos de estado, para que
cambios de interfaz o la futura pantalla de login no rompan estos tests.
"""
import pytest

PUBLIC_PAGES = [
    "/", "/pokedex", "/moves-list", "/objetos", "/velocidad", "/matchups",
    "/calculadora", "/history", "/equipos",
    "/pokemon/garchomp", "/pokemon/incineroar", "/pokemon/charizard",
    "/move/earthquake", "/move/flamethrower", "/move/protect",
    "/ability/intimidate", "/ability/levitate", "/ability/sharpness",
    "/type/fire", "/type/water", "/type/fairy",
]

# Rutas que deben dar 404 estricto.
BOGUS_PAGES = ["/equipos/999999999", "/ruta-inexistente"]

# Nombres inexistentes: la web responde con una página de "sin resultados"
# (200) o 404, según la ruta; lo que nunca debe ocurrir es un 500.
BOGUS_NAMES = [
    "/pokemon/zzz-no-existe", "/move/zzz-no-existe", "/ability/zzz-no-existe",
    "/type/zzz-no-existe", "/pokemon/%00", "/move/" + "a" * 500, "/pokemon/<script>",
    "/pokemon/' OR 1=1 --", "/move/%25", "/ability/_",
]


@pytest.mark.parametrize("path", PUBLIC_PAGES)
def test_public_page_ok(client, path):
    assert client.get(path).status_code == 200


def test_existing_team_page_ok(client, conn):
    row = conn.execute("SELECT id FROM teams ORDER BY id LIMIT 1").fetchone()
    assert row is not None, "no hay equipos en la base de datos"
    assert client.get(f"/equipos/{row['id']}").status_code == 200


@pytest.mark.parametrize("path", BOGUS_PAGES)
def test_bogus_input_is_404_not_500(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", BOGUS_NAMES)
def test_bogus_name_never_500(client, path):
    assert client.get(path).status_code in (200, 404)


def test_calc_endpoint_survives_garbage(client):
    for qs in ("", "?atk=zzz&def=zzz", "?atk=garchomp", "?atk=garchomp&def=incineroar&atk_move1=zzz",
               "?atk=garchomp&def=incineroar&atk_move1=earthquake&atk_pe_hp=abc&level=x"):
        assert client.get("/calculadora/calc" + qs).status_code < 500, qs


@pytest.mark.parametrize("categoria", ["pokemon", "move", "ability", "type", "item"])
@pytest.mark.parametrize("lang", ["en", "es"])
def test_autocomplete_names_api(categoria, lang):
    """Los autocompletados (buscador, calculadora) devuelven [{value, label}].
    Cliente propio: la cookie de idioma no debe pasar al cliente compartido."""
    from src.web import app
    own = app.test_client()
    own.set_cookie("lang", lang)
    resp = own.get(f"/api/names/{categoria}")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data and all(e["value"] and e["label"] for e in data[:50])


def test_no_duplicate_function_names_in_web():
    """Una función redefinida con el mismo nombre en web.py tapa a la primera en
    silencio (pasó con _item_label y rompió el autocompletado de objetos)."""
    import ast
    from pathlib import Path
    tree = ast.parse(Path(__file__).resolve().parent.parent.joinpath("src", "web.py").read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    dupes = sorted({n for n in names if names.count(n) > 1})
    assert not dupes, dupes


@pytest.mark.parametrize("endpoint", ["sets", "triplets"])
@pytest.mark.parametrize("name", ["regidrago", "maushold", "incineroar"])
def test_calc_sets_never_offer_fake_zero_spread(client, endpoint, name):
    """Un set publicado sin PE (Regidrago en metavgc) no puede llegar a la
    calculadora como un reparto real de todo 0: o trae PE (los suyos o el
    reparto más común de Smogon, marcado) o va marcado `no_spread`."""
    data = client.get(f"/calculadora/{endpoint}?pokemon={name}").get_json()
    for opt in data:
        has_pe = any(opt["evs"].values())
        assert has_pe != bool(opt.get("no_spread")), opt["label"]
        if opt.get("spread_source") == "smogon":
            assert "Smogon" in opt["label"] and sum(opt["evs"].values()) <= 66


def test_smogon_sample_sets_keep_their_pe(client):
    """Las muestras de Smogon (championsvgc2026) ya están en PE: no se
    vuelven a dividir entre 8 (Maushold 32/10/24 salía como 4/1/3)."""
    data = client.get("/calculadora/sets?pokemon=maushold").get_json()
    sample = next(o for o in data if "VGC 2026" in o["label"])
    assert sum(sample["evs"].values()) == 66, sample


@pytest.mark.parametrize("item", ["Choice Band", "choice-band", "Cinta Elección", "cinta eleccion"])
def test_calc_understands_item_names_in_both_languages(client, item):
    """En español el autocompletado escribe 'Cinta Elección': el cálculo tiene
    que aplicar el objeto igual que con el nombre inglés (antes se ignoraba)."""
    d = client.get("/calculadora/calc", query_string={
        "atk": "garchomp", "def": "incineroar", "atk_item": item, "atk_move1": "Earthquake"}).get_json()
    assert d["atk"]["weather_boost"] == {"atk": 1.5}


def test_pokemon_page_spanish_pokedex_text(client):
    client.set_cookie("lang", "es")
    html = client.get("/pokemon/garchomp").get_data(as_text=True)
    client.set_cookie("lang", "en")
    assert "jet plane" not in html
