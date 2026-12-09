"""Cálculo de daño de Pokémon Champions (Gen 9, formato doubles).

Implementa una versión simplificada de la fórmula de daño usada por
calculadoras como NCP-VGC-Damage-Calculator
(https://github.com/nerd-of-now/NCP-VGC-Damage-Calculator): estadísticas con
EVs/IVs/naturaleza/nivel, cambios de estadística, STAB, efectividad de tipos,
clima, golpe crítico, movimientos en combate doble (spread) y quemadura.
El pipeline `damage_rolls` sigue el orden y los redondeos de Pokémon Showdown
(Gen 9); las reglas de habilidades/objetos/terreno las arma `web.py`.
"""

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
