"""Calculadora: golpes múltiples, vida actual, KO, import de paste y calc_url."""
import urllib.parse


def _calc(client, **extra):
    q = {"atk": "abomasnow", "def": "garchomp", "atk_move1": "bullet-seed"}
    q.update(extra)
    return client.get("/calculadora/calc?" + urllib.parse.urlencode(q)).get_json()["atk_moves"][0]


def test_multihit_response_and_hit_selector(client):
    m = _calc(client)
    assert m["hits"] == 3 and m["multihit"] == {"min": 2, "max": 5, "acc": False}
    assert len(m["hit_dmg"]) == 3
    five = _calc(client, atk_hits1=5)
    assert five["hits"] == 5 and five["dmg_max"] > m["dmg_max"]
    assert _calc(client, atk_hits1=99)["hits"] == 5      # acotado al rango del movimiento


def test_skill_link_defaults_to_five_hits(client):
    assert _calc(client, atk_ability="skill-link")["hits"] == 5


def test_surging_strikes_always_crits(client):
    m = _calc(client, atk_move1="surging-strikes", **{"def": "incineroar"})
    assert m["crit"] is True and m["hits"] == 3


def test_ko_label_is_showdown_style(client):
    m = _calc(client, atk_move1="dragon-claw", **{"def": "incineroar", "def_pe_hp": 32, "def_item": "sitrus-berry"})
    assert m["ko_label"] and ("HKO" in m["ko_label"])


def test_current_hp_changes_ko(client):
    full = _calc(client, atk_move1="dragon-claw")
    low = _calc(client, atk_move1="dragon-claw", def_hp_pct=10)
    assert low["cur_hp"] < full["cur_hp"] and low["ko_n"] <= full["ko_n"]


def test_parse_paste(client):
    text = ("Garchomp @ Choice Band\nAbility: Rough Skin\nEVs: 252 Atk / 4 SpD / 252 Spe\n"
            "Jolly Nature\n- Earthquake\n- Dragon Claw\n")
    data = client.get("/calculadora/parse_paste?" + urllib.parse.urlencode({"text": text})).get_json()
    assert data["ok"] and data["pokemon"] == "garchomp" and data["nature"] == "jolly"
    assert data["pe"]["atk"] == 32 and data["moves"] == ["Earthquake", "Dragon Claw"]
    assert client.get("/calculadora/parse_paste?text=").status_code == 400


def test_calc_url_global(client):
    from src.web import app, calc_url
    with app.test_request_context():
        url = calc_url({"pokemon": "garchomp", "item": "Choice Band", "pe": {"atk": 32},
                        "moves": ["Earthquake"]}, "def")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert q["def"] == ["garchomp"] and q["def_pe_atk"] == ["32"] and q["def_move1"] == ["Earthquake"]
    assert "calc_url" in app.jinja_env.globals
