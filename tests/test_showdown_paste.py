"""Exportación Showdown: formato del paste y viaje de ida y vuelta con el importador."""
from src import showdown_paste as sp

SET = dict(
    item="Sitrus Berry", ability="Intimidate", nature="Adamant",
    pe={"hp": 32, "atk": 32, "spe": 2}, level=50, tera="Grass",
    moves=["Flare Blitz", "Fake Out", "Parting Shot", "Knock Off"],
)


def test_format_set_lines():
    text = sp.format_set("incineroar", **SET)
    lines = text.splitlines()
    assert lines[0] == "Incineroar @ Sitrus Berry"
    assert "Ability: Intimidate" in lines
    assert "Level: 50" in lines
    assert "Tera Type: Grass" in lines
    assert "EVs: 256 HP / 256 Atk / 16 Spe" in lines   # 1 PE = 8 EVs
    assert "Adamant Nature" in lines
    assert lines[-4:] == ["- Flare Blitz", "- Fake Out", "- Parting Shot", "- Knock Off"]


def test_omits_tera_and_empty_fields():
    text = sp.format_set("garchomp", moves=["Earthquake"])
    assert "Tera" not in text and "EVs" not in text and "@" not in text
    assert text.splitlines()[0] == "Garchomp"


def test_mega_exported_as_base_species_with_stone():
    text = sp.format_set("charizard-mega-x", item="Charizardite X", ability="Blaze")
    assert text.splitlines()[0] == "Charizard @ Charizardite X"
    assert sp.base_species_slug("raichu-mega-y") == "raichu"
    assert sp.species_display("raichu-alola") == "Raichu-Alola"
    assert sp.species_display("porygon-z") == "Porygon-Z"


def test_options_lists_take_first_value_and_non_default_ivs():
    text = sp.format_set("incineroar", item=["Sitrus Berry", "Safety Goggles"],
                         nature=["Careful", "Impish"], pe=[{"hp": 4}, {"hp": 8}],
                         ivs={"atk": 0, "spe": 31}, moves=[["Fake Out", "Protect"]])
    assert text.splitlines()[0] == "Incineroar @ Sitrus Berry"
    assert "Careful Nature" in text and "EVs: 32 HP" in text
    assert "IVs: 0 Atk" in text and "- Fake Out" in text and "Protect" not in text


def test_slug_moves_are_prettified():
    assert "- Body Press" in sp.format_set("aggron", moves=["body-press"])


def test_round_trip_with_importer():
    from src.web import PE_TO_EV, _ev_to_pe, _parse_pokepaste
    text = sp.format_team([
        dict(species="incineroar", **SET),
        dict(species="charizard-mega-x", item="Charizardite X", ability="Blaze",
             nature="Jolly", pe={"atk": 32, "spe": 32, "hp": 2}, moves=["Dragon Claw"]),
    ])
    parsed = _parse_pokepaste(text)
    assert [m["name"] for m in parsed] == ["Incineroar", "Charizard"]
    first = parsed[0]
    assert first["item"] == "Sitrus Berry" and first["ability"] == "Intimidate"
    assert first["nature"] == "adamant" and first["level"] == 50
    assert first["moves"] == SET["moves"]
    assert {k: _ev_to_pe(v) for k, v in first["evs"].items()} == SET["pe"]
    assert all(v % PE_TO_EV == 0 for v in first["evs"].values())
    assert parsed[1]["item"] == "Charizardite X"
    assert {k: _ev_to_pe(v) for k, v in parsed[1]["evs"].items()} == {"atk": 32, "spe": 32, "hp": 2}
