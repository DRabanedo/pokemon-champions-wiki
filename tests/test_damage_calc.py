"""Calculadora de daño: contra @smogon/calc (expectativas precalculadas) y helpers."""
import json
import urllib.parse
from pathlib import Path

import pytest

from src import damage_calc as dc

CASES = json.loads((Path(__file__).parent / "fixtures" / "calc_cases.json").read_text(encoding="utf-8"))


def _query(cs):
    q = {"atk": cs["atk"]["app"], "def": cs["def"]["app"], "atk_move1": cs["move_app"]}
    for side in ("atk", "def"):
        s = cs[side]
        for k, v in (s.get("pe") or {}).items():
            q[f"{side}_pe_{k}"] = v
        for k, v in (s.get("boosts") or {}).items():
            q[f"{side}_stage_{k}"] = v
        if s.get("ability_app"):
            q[f"{side}_ability"] = s["ability_app"]
        if s.get("item_app"):
            q[f"{side}_item"] = s["item_app"]
    for side, other in (("atk", "def"), ("def", "atk")):
        if cs[side].get("hp_pct"):
            q[f"{side}_hp_pct"] = cs[side]["hp_pct"]
        # La web auto-marca "intimidated" cuando el rival tiene Intimidate activa.
        if cs[other].get("ability_app") == "intimidate" and cs[other].get("ability_on"):
            q[f"{side}_intimidated"] = "1"
    for k, v in (cs.get("ruin") or {}).items():
        if v:
            q[f"ruin_{k}"] = "1"
    for k in ("battery", "power_spot", "steely_spirit", "flower_gift_atk", "flower_gift_def"):
        if cs.get(k):
            q["atk_flower_gift" if k == "flower_gift_atk" else
              "def_flower_gift" if k == "flower_gift_def" else f"atk_{k}"] = "1"
    if cs.get("hits"):
        q["atk_hits1"] = cs["hits"]
    if cs["atk"].get("status") == "brn":
        q["burn_atk"] = "1"
    for k in ("weather", "terrain"):
        if cs.get(k):
            q[k] = cs[k].lower()
    if cs.get("crit"):
        q["crit"] = "1"
    if cs.get("spread"):
        q["spread"] = "1"
    if cs.get("hh"):
        q["atk_helping_hand"] = "1"
    if cs.get("reflect"):
        q["def_reflect"] = "1"
    if cs.get("ls"):
        q["def_light_screen"] = "1"
    return urllib.parse.urlencode(q)


def test_fixture_complete():
    assert len(CASES) >= 58
    assert all("expected" in c for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_matches_smogon_calc(client, case):
    # Un caso con "known_difference" (texto con el motivo) documenta dónde
    # Champions se aparta legítimamente de Gen 9: se salta en vez de borrarse.
    if case.get("known_difference"):
        pytest.skip(case["known_difference"])
    resp = client.get("/calculadora/calc?" + _query(case))
    assert resp.status_code == 200
    move = resp.get_json()["atk_moves"][0]
    assert move and "dmg_min" in move, f"sin resultado de daño: {move}"
    assert [move["dmg_min"], move["dmg_max"]] == case["expected"]


def test_poke_round():
    assert dc.poke_round(100, 4096) == 100
    assert dc.poke_round(100, 6144) == 150
    assert dc.poke_round(3, 2048) == 1      # 1.5 -> redondeo .5 a la baja
    assert dc.poke_round(5, 2048) == 2      # 2.5 -> 2


def test_chain_mods():
    assert dc.chain_mods([]) == 4096
    assert dc.chain_mods([4096, 4096]) == 4096
    assert dc.chain_mods([6144]) == 6144
    assert dc.chain_mods([6144, 6144]) == 9216    # 1.5 * 1.5 = 2.25
    assert dc.chain_mods([2048, 2048]) == 1024


def test_calc_stat_formula():
    assert dc.calc_stat(108, 0, 31, 50, is_hp=True) == (2 * 108 + 31) * 50 // 100 + 60
    assert dc.calc_stat(100, 0, 31, 50) == 120
    assert dc.calc_stat(100, 0, 31, 50, nature_mod=1.1) == 132
    assert dc.calc_stat(100, 0, 31, 50, nature_mod=0.9) == 108
    assert dc.calc_stat(100, 252, 31, 50) == (200 + 31 + 63) * 50 // 100 + 5


def test_stat_stages():
    assert dc.apply_stage(100, 2) == 200
    assert dc.apply_stage(100, -2) == 50
    assert dc.apply_stage(100, 10) == dc.apply_stage(100, 6)


def test_is_grounded():
    assert dc.is_grounded(["normal"])
    assert not dc.is_grounded(["flying"])
    assert not dc.is_grounded(["normal"], ability="levitate")
    assert not dc.is_grounded(["normal"], item="air-balloon")
