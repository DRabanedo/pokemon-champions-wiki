"""Cálculo de daño de Pokémon Champions (Gen 9, formato doubles).

Implementa una versión simplificada de la fórmula de daño usada por
calculadoras como NCP-VGC-Damage-Calculator
(https://github.com/nerd-of-now/NCP-VGC-Damage-Calculator): estadísticas con
EVs/IVs/naturaleza/nivel, cambios de estadística, STAB, efectividad de tipos,
clima, golpe crítico, movimientos en combate doble (spread) y quemadura. No
modela objetos, habilidades, terreno ni Teracristalización (no existe en
Pokémon Champions).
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

# Tipo que el clima potencia/debilita (multiplicador a la Potencia del movimiento).
WEATHER_POWER_MODS = {
    "rain": {"water": 1.5, "fire": 0.5},
    "sun": {"fire": 1.5, "water": 0.5},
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
    return int((core + 5) * nature_mod)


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
    return stats


def apply_stage(value, stage):
    """Aplica un cambio de estadística (-6..+6) a `value`."""
    stage = max(-6, min(6, stage))
    if stage >= 0:
        return value * (2 + stage) // 2
    return value * 2 // (2 - stage)


def stab_multiplier(move_type, attacker_types):
    """x1.5 si el movimiento coincide con alguno de los tipos del atacante, x1 si no."""
    return 1.5 if move_type in attacker_types else 1.0


def weather_power_modifier(move_type, weather):
    """Multiplicador de Potencia por clima (lluvia/sol potencian/debilitan agua y fuego)."""
    return WEATHER_POWER_MODS.get((weather or "").lower(), {}).get(move_type, 1.0)


def weather_defense_boost(defender_types, weather, damage_class):
    """Multiplicador defensivo por clima (arena/nieve)."""
    weather = (weather or "").lower()
    if weather == "sand" and "rock" in defender_types and damage_class == "special":
        return 1.5
    if weather == "snow" and "ice" in defender_types and damage_class == "physical":
        return 1.5
    return 1.0


def base_damage(level, power, attack, defense):
    """Daño base antes de modificadores: la fórmula clásica de los juegos."""
    return (2 * level // 5 + 2) * power * attack // defense // 50 + 2


def calc_damage_range(level, power, attack, defense, modifier):
    """Rango de daño (mínimo, máximo) aplicando la tirada aleatoria 85-100%."""
    base = base_damage(level, power, attack, defense)
    dmg_min = int(base * 85 // 100 * modifier)
    dmg_max = int(base * modifier)
    return dmg_min, dmg_max


def calc_damage_rolls(level, power, attack, defense, modifier):
    """Los 16 valores de daño posibles (tiradas 85/100 … 100/100).

    El roll aleatorio se aplica primero (floor), luego los modificadores,
    igual que en el juego real (Gen 6+).
    """
    base = base_damage(level, power, attack, defense)
    return [int(base * n // 100 * modifier) for n in range(85, 101)]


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
