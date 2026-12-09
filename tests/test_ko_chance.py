"""Probabilidad de KO estilo Showdown: matemática exacta sobre las 16 tiradas."""
from fractions import Fraction

from src import damage_calc as dc
from src.web import intimidate_stages

ROLLS = list(range(85, 101))          # 16 tiradas consecutivas
CONST = lambda n: [n] * 16            # daño constante


def test_ohko_probability_counts_rolls():
    # hp 94: matan 94..100 = 7 de 16 tiradas
    assert dc.ko_chance_by_turn([ROLLS], [ROLLS], 94, 200)[0] == Fraction(7, 16)
    assert dc.ko_summary([ROLLS], [ROLLS], 94, 200)["text"] == "43.8% chance to OHKO"


def test_guaranteed_ohko_and_2hko():
    assert dc.ko_summary([ROLLS], [ROLLS], 85, 200)["text"] == "guaranteed OHKO"
    out = dc.ko_summary([ROLLS], [ROLLS], 170, 200)
    assert (out["n"], out["text"]) == (2, "guaranteed 2HKO")


def test_two_hit_move_sums_independent_rolls():
    # Dos golpes de 85..100: total 170..200; con 190 de vida mata si suma >= 190
    two = [ROLLS, ROLLS]
    p = dc.ko_chance_by_turn(two, two, 190, 300)[0]
    combos = sum(1 for a in ROLLS for b in ROLLS if a + b >= 190)
    assert p == Fraction(combos, 256)


def test_partial_ko_then_guaranteed_next_turn():
    out = dc.ko_summary([ROLLS], [ROLLS], 120, 300)
    assert out["n"] == 2 and out["chance"] == 1.0


def test_leftovers_recovery_delays_ko():
    # 80 + 80 = 160 mata sin recuperación; con +10 por turno hacen falta 3 golpes
    assert dc.ko_chance_by_turn([CONST(80)], [CONST(80)], 160, 160)[1] == 1
    with_rec = dc.ko_chance_by_turn([CONST(80)], [CONST(80)], 160, 160, recovery=10)
    assert with_rec[1] == 0 and with_rec[2] == 1
    out = dc.ko_summary([CONST(80)], [CONST(80)], 160, 160, recovery=10,
                        recovery_texts=["Leftovers recovery"])
    assert out["text"] == "guaranteed 3HKO after Leftovers recovery"


def test_sitrus_berry_heals_once_below_half():
    # 100 PS, golpes de 40: sin baya KO en 3; con baya (cura 25 al bajar a 20) en 4
    no = dc.ko_chance_by_turn([CONST(40)], [CONST(40)], 100, 100)
    assert (no[1], no[2]) == (0, 1)
    yes = dc.ko_chance_by_turn([CONST(40)], [CONST(40)], 100, 100, sitrus=True)
    assert (yes[2], yes[3]) == (0, 1)
    out = dc.ko_summary([CONST(40)], [CONST(40)], 100, 100, sitrus=True)
    assert out["text"] == "guaranteed 4HKO after Sitrus Berry recovery"


def test_sitrus_does_not_save_from_a_ko_hit():
    assert dc.ko_chance_by_turn([CONST(100)], [CONST(100)], 100, 100, sitrus=True)[0] == 1


def test_multiscale_only_protects_first_turn():
    halved = [r // 2 for r in ROLLS]
    first = dc.ko_chance_by_turn([halved], [ROLLS], 150, 300)
    assert first[0] == 0 and first[1] > 0


def test_no_ko_returns_empty_text():
    out = dc.ko_summary([CONST(1)], [CONST(1)], 1000, 1000)
    assert out["n"] is None and out["text"] == ""


def test_far_ko_is_guaranteed_or_possible():
    out = dc.ko_summary([CONST(30)], [CONST(30)], 140, 200)  # 5 golpes de 30
    assert out["text"] == "guaranteed 5HKO"


def test_sum_hit_rolls():
    assert dc.sum_hit_rolls([[1, 2], [10, 20]]) == [11, 22]


def test_intimidate_stages():
    base = {"atk": 0, "spa": 0}
    assert intimidate_stages(base)["atk"] == -1
    assert intimidate_stages(base, item="clear-amulet")["atk"] == 0
    assert intimidate_stages(base, ability="hyper-cutter")["atk"] == 0
    assert intimidate_stages(base, ability="defiant")["atk"] == 1
    assert intimidate_stages(base, ability="simple")["atk"] == -2
    assert intimidate_stages(base, ability="competitive") == {"atk": -1, "spa": 2}
    assert intimidate_stages({"atk": -6, "spa": 0})["atk"] == -6
