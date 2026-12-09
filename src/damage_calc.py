"""Cálculo de daño de Pokémon Champions (Gen 9, formato doubles).

Implementa una versión simplificada de la fórmula de daño usada por
calculadoras como NCP-VGC-Damage-Calculator
(https://github.com/nerd-of-now/NCP-VGC-Damage-Calculator): estadísticas con
EVs/IVs/naturaleza/nivel, cambios de estadística, STAB, efectividad de tipos,
clima, golpe crítico, movimientos en combate doble (spread) y quemadura.
El pipeline `damage_rolls` sigue el orden y los redondeos de Pokémon Showdown
(Gen 9); las reglas de habilidades/objetos/terreno las arma `web.py`.
"""

from .i18n import translate as tr

# Columna de `pokemon` correspondiente a cada estadística corta (hp/atk/def/spa/spd/spe).
STAT_COLUMNS = {
    "hp": "hp",
    "atk": "attack",
    "def": "defense",
    "spa": "special_attack",
    "spd": "special_defense",
    "spe": "speed",
}

# (estadística que sube, estadística que baja); (None, None) = neutra.
NATURES = {
    "hardy": (None, None),
    "lonely": ("attack", "defense"),
    "brave": ("attack", "speed"),
    "adamant": ("attack", "special_attack"),
    "naughty": ("attack", "special_defense"),
    "bold": ("defense", "attack"),
    "docile": (None, None),
    "relaxed": ("defense", "speed"),
    "impish": ("defense", "special_attack"),
    "lax": ("defense", "special_defense"),
    "timid": ("speed", "attack"),
    "hasty": ("speed", "defense"),
    "serious": (None, None),
    "jolly": ("speed", "special_attack"),
    "naive": ("speed", "special_defense"),
    "modest": ("special_attack", "attack"),
    "mild": ("special_attack", "defense"),
    "quiet": ("special_attack", "speed"),
    "bashful": (None, None),
    "rash": ("special_attack", "special_defense"),
    "calm": ("special_defense", "attack"),
    "gentle": ("special_defense", "defense"),
    "sassy": ("special_defense", "speed"),
    "careful": ("special_defense", "special_attack"),
    "quirky": (None, None),
}

# Multiplicador (base 4096) que el clima aplica al daño base: lluvia/sol
# potencian/debilitan agua y fuego. Va sobre el daño, no sobre la Potencia.
WEATHER_DAMAGE_MODS = {
    "rain": {"water": 6144, "fire": 2048},
    "sun": {"fire": 6144, "water": 2048},
}


def nature_modifier(nature, stat_key):
    """Devuelve 1.1, 0.9 o 1.0 según si `nature` sube/baja `stat_key`."""
    boosted, lowered = NATURES.get((nature or "").lower(), (None, None))
    if stat_key == boosted:
        return 1.1
    if stat_key == lowered:
        return 0.9
    return 1.0


def calc_stat(base, ev, iv, level, nature_mod=1.0, is_hp=False):
    """Estadística final a partir de base/EV/IV/nivel/naturaleza."""
    core = (2 * base + iv + ev // 4) * level // 100
    if is_hp:
        return core + level + 10
    stat = core + 5
    # Aritmética entera: evita errores de coma flotante (p. ej. 99.99999).
    if nature_mod > 1:
        return stat * 110 // 100
    if nature_mod < 1:
        return stat * 90 // 100
    return stat


def calc_all_stats(pokemon_row, evs, ivs, nature, level):
    """Calcula las 6 estadísticas finales (hp/atk/def/spa/spd/spe) de un
    pokémon a partir de sus repartos de EVs/IVs (dicts con esas mismas
    claves), su naturaleza y su nivel."""
    stats = {}
    for key, column in STAT_COLUMNS.items():
        base = pokemon_row[column]
        ev = evs.get(key, 0)
        iv = ivs.get(key, 31)
        if key == "hp":
            stats[key] = calc_stat(base, ev, iv, level, is_hp=True)
        else:
            stats[key] = calc_stat(base, ev, iv, level, nature_modifier(nature, column))
    # Shedinja (Fuerza Bruta/Wonder Guard) siempre tiene 1 PS.
    if pokemon_row["name"] == "shedinja":
        stats["hp"] = 1
    return stats


def apply_stage(value, stage):
    """Aplica un cambio de estadística (-6..+6) a `value`."""
    stage = max(-6, min(6, stage))
    if stage >= 0:
        return value * (2 + stage) // 2
    return value * 2 // (2 - stage)


def poke_round(value, mod):
    """pokeRound de Pokémon Showdown: value * mod / 4096 redondeando .5 a la baja."""
    return (value * mod + 2047) >> 12


def chain_mods(mods):
    """Combina modificadores (base 4096) encadenados: m = (m*next + 2048) >> 12."""
    m = 4096
    for mod in mods:
        if mod != 4096:
            m = (m * mod + 2048) >> 12
    return m


def is_grounded(types, ability="", item=""):
    """En contacto con el suelo: no Volador, sin Levitación y sin Globo Helio."""
    return not ("flying" in types or ability == "levitate" or item == "air-balloon")


def stage_for(stage, crit, is_attacker):
    """En crítico se ignoran las bajadas del atacante y las subidas del defensor."""
    if crit:
        if is_attacker and stage < 0:
            return 0
        if not is_attacker and stage > 0:
            return 0
    return stage


def weather_damage_mod(move_type, weather):
    """Modificador (base 4096) del clima sobre el daño base (lluvia/sol)."""
    return WEATHER_DAMAGE_MODS.get((weather or "").lower(), {}).get(move_type, 4096)


def weather_defense_boost(defender_types, weather, damage_class):
    """Multiplicador defensivo por clima (arena/nieve): 1.5 o 1.0."""
    weather = (weather or "").lower()
    if weather == "sand" and "rock" in defender_types and damage_class == "special":
        return 1.5
    if weather == "snow" and "ice" in defender_types and damage_class == "physical":
        return 1.5
    return 1.0


def base_damage(level, power, attack, defense):
    """Daño base antes de modificadores: la fórmula clásica de los juegos."""
    return (2 * level // 5 + 2) * power * attack // defense // 50 + 2


def damage_rolls(level, base_power, bp_mods, attack, atk_mods, defense, def_mods,
                 *, spread=False, weather_mod=4096, crit=False, stab_mod=4096,
                 type_eff=1.0, burn=False, final_mods=(), parental_child=False):
    """Pipeline de daño de Gen 9 (orden y redondeos de Pokémon Showdown).

    `attack`/`defense` ya llevan los cambios de estadística (con la regla del
    crítico) y el clima; los `*_mods` son listas de modificadores en base 4096
    (se encadenan con `chain_mods`). Devuelve (rolls, bp, attack, defense) con
    los 16 valores de daño (tiradas 85..100) y los valores finales usados.
    """
    bp = max(1, poke_round(base_power, chain_mods(bp_mods)))
    atk = max(1, poke_round(attack, chain_mods(atk_mods)))
    dfn = max(1, poke_round(defense, chain_mods(def_mods)))
    base = base_damage(level, bp, atk, dfn)
    if spread:
        base = poke_round(base, 3072)
    if parental_child:  # segundo golpe de Parental Bond: 1/4 del daño base
        base = poke_round(base, 1024)
    if weather_mod != 4096:
        base = poke_round(base, weather_mod)
    if crit:
        base = base * 3 // 2
    final = chain_mods(final_mods)
    rolls = []
    for r in range(85, 101):
        dmg = base * r // 100
        if stab_mod != 4096:
            dmg = poke_round(dmg, stab_mod)
        dmg = int(dmg * type_eff)
        if type_eff == 0:
            rolls.append(0)
            continue
        if burn:
            dmg //= 2
        dmg = (max(dmg * final, 4096) + 2047) >> 12
        rolls.append(dmg)
    return rolls, bp, atk, dfn


def nhko_prob(rolls, hp, max_n=6):
    """Devuelve (n, pct) para el KO más próximo posible.

    Recorre N=1..max_n y devuelve el primer N donde al menos una combinación
    de N tiradas mata (suma ≥ hp).  pct es el porcentaje de combinaciones que
    matan (0-100.0).  Si ningún N alcanza, devuelve (None, 0.0).

    Usa convolución sobre dicts para evitar 16^N iteraciones brutas.
    """
    n_rolls = len(rolls)
    # dist: suma_acumulada -> número de secuencias que la producen
    dist = {0: 1}

    for n in range(1, max_n + 1):
        new_dist: dict = {}
        for prev, count in dist.items():
            for r in rolls:
                s = prev + r
                new_dist[s] = new_dist.get(s, 0) + count
        dist = new_dist

        total = n_rolls ** n
        ko_count = sum(c for s, c in dist.items() if s >= hp)
        if ko_count > 0:
            return n, round(ko_count / total * 100, 1)

    return None, 0.0


# ---------------------------------------------------------------------------
# Probabilidad de KO (estilo Showdown): exacta sobre las 16 tiradas.
# ---------------------------------------------------------------------------

def sum_hit_rolls(hit_rolls):
    """Suma tirada a tirada los 16 valores de cada golpe de un movimiento de
    golpes múltiples (rango mínimo/máximo del total, como el rango de Showdown)."""
    return [sum(vals) for vals in zip(*hit_rolls)]


def ko_chance_by_turn(turn1_hits, later_hits, cur_hp, max_hp, *,
                      sitrus=False, recovery=0, max_turns=4):
    """Probabilidad exacta de KO en 1..`max_turns` usos del movimiento.

    `turn1_hits` / `later_hits`: lista (un elemento por golpe) de listas con
    las 16 tiradas posibles de ese golpe; el primer uso puede diferir de los
    siguientes (Multiscale solo protege al primer golpe con vida llena).
    Cada golpe elige su tirada de forma independiente (16^golpes combinaciones,
    resueltas por programación dinámica sobre la vida restante).

    Recuperación del defensor: `sitrus` = Baya Zidra (cura max_hp//4 una sola
    vez, justo después del golpe que lo deja a la mitad de vida o menos, si
    sobrevive) y `recovery` = PS que recupera al final de cada turno
    (Restos, Campo de Hierba...), entre un uso y el siguiente.

    Devuelve una lista `p` con p[n-1] = probabilidad exacta (Fraction, 0..1)
    de haber debilitado al defensor tras n usos.
    """
    from fractions import Fraction

    states = {(cur_hp, False): 1}   # (vida, baya usada) -> nº de secuencias
    denom = 1
    ko = 0                           # secuencias que ya han matado (sobre `denom`)
    out = []
    for turn in range(1, max_turns + 1):
        for rolls in (turn1_hits if turn == 1 else later_hits):
            counts = {}
            for r in rolls:
                counts[r] = counts.get(r, 0) + 1
            new_states = {}
            ko *= len(rolls)
            denom *= len(rolls)
            for (hp, used), c in states.items():
                for dmg, mult in counts.items():
                    nh = hp - dmg
                    w = c * mult
                    if nh <= 0:
                        ko += w
                        continue
                    nused = used
                    if sitrus and not used and nh * 2 <= max_hp:
                        nh = min(max_hp, nh + max_hp // 4)
                        nused = True
                    key = (nh, nused)
                    new_states[key] = new_states.get(key, 0) + w
            states = new_states
        out.append(Fraction(ko, denom))
        if recovery:
            healed = {}
            for (hp, used), c in states.items():
                key = (min(max_hp, hp + recovery), used)
                healed[key] = healed.get(key, 0) + c
            states = healed
    return out


def _serialize_text(parts):
    """['a'] -> 'a'; ['a','b'] -> 'a and b'; 3+ -> 'a, b, and c' (como Showdown)."""
    if len(parts) <= 2:
        return tr(" and ").join(parts)
    return ", ".join(parts[:-1]) + tr(", and ") + parts[-1]


def _round_chance(p):
    """Porcentaje con 1 decimal, nunca 0 ni 100 si no son exactos (Showdown)."""
    return max(min(round(p * 1000), 999), 1) / 10


def ko_summary(turn1_hits, later_hits, cur_hp, max_hp, *, sitrus=False,
               recovery=0, recovery_texts=(), multihit=False):
    """Texto de KO al estilo Showdown. Devuelve dict `n`, `chance` (0..1) y
    `text` (p. ej. "guaranteed 2HKO", "37.5% chance to OHKO", "54% chance to
    2HKO after Sitrus Berry recovery"), o `n=None` y texto vacío si no hay KO
    posible en 9 usos."""
    chances = ko_chance_by_turn(turn1_hits, later_hits, cur_hp, max_hp,
                                sitrus=sitrus, recovery=recovery)
    for n, p in enumerate(chances, 1):
        if p <= 0:
            continue
        after = []
        if n >= 2:
            after.extend(recovery_texts)
        if sitrus and (n >= 2 or multihit):
            after.insert(0, tr("Sitrus Berry recovery"))
        label = "OHKO" if n == 1 else f"{n}HKO"
        tail = tr(" after %(what)s", what=_serialize_text(after)) if after else ""
        if p >= 1:
            return {"n": n, "chance": 1.0, "text": tr("guaranteed %(label)s%(tail)s", label=label, tail=tail)}
        return {"n": n, "chance": float(p),
                "text": tr("%(p)s%% chance to %(label)s%(tail)s", p=_round_chance(float(p)), label=label, tail=tail)}
    # 5..9 usos: sin probabilidades exactas, solo "garantizado" / "posible".
    min1 = sum(min(r) for r in turn1_hits)
    max1 = sum(max(r) for r in turn1_hits)
    minl = sum(min(r) for r in later_hits)
    maxl = sum(max(r) for r in later_hits)
    for n in range(5, 10):
        if min1 + (n - 1) * (minl - recovery) >= cur_hp:
            return {"n": n, "chance": 1.0, "text": tr("guaranteed %(label)s", label=f"{n}HKO")}
        if max1 + (n - 1) * (maxl - recovery) >= cur_hp:
            return {"n": n, "chance": None, "text": tr("possible %(label)s", label=f"{n}HKO")}
    return {"n": None, "chance": 0.0, "text": ""}
