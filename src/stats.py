"""Consultas sobre las estadísticas mensuales de uso de Smogon (tablas
smogon_formats / smogon_usage / smogon_details, ver populate_smogon.py).

Módulo de solo lectura pensado para la web: todas las funciones reciben una
conexión sqlite3 con row_factory=sqlite3.Row (db.get_connection()) y devuelven
dicts/listas de dicts sencillos.

Convenciones comunes:
  regulation  'M-A'..'M-D' (regulations.code). None = la más reciente con datos.
  best_of     1 (ladder bo1, por defecto) o 3 (formatos ...bo3).
  cutoff      1760 (ladder alto, por defecto; el único con detalle) o 0
              (todos los jugadores, solo uso).
  Todos los porcentajes están en 0-100. `usage_pct` = % de equipos que llevan
  el pokémon; los de habilidad/objeto/reparto/tera son % entre quienes lo
  llevan (suman 100); los de movimiento/compañero son "% de sets que lo
  incluyen" (los movimientos suman ~400).
"""

from . import damage_calc

DEFAULT_CUTOFF = 1760

_STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")


def latest_period(conn, regulation=None, best_of=1, cutoff=DEFAULT_CUTOFF):
    """Último mes publicado de una regulación: dict con format, month,
    regulation, best_of, cutoff y battles; o None si no hay datos.
    Con regulation=None devuelve la regulación más reciente (en un mes de
    transición, p.ej. 2026-09 con M-B y M-C, gana la de código mayor).
    Ojo: el último mes de una regulación que ya terminó puede ser parcial."""
    sql = "SELECT * FROM smogon_formats WHERE best_of = ? AND cutoff = ? AND regulation IS NOT NULL"
    params = [best_of, cutoff]
    if regulation:
        sql += " AND regulation = ?"
        params.append(regulation)
    sql += " ORDER BY month DESC, regulation DESC LIMIT 1"
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def _detail_period(conn, regulation, best_of):
    """Periodo (cutoff 1760) con detalle de una regulación: el mes con más
    batallas, que es el que populate_smogon cargó con habilidades/objetos/..."""
    sql = """SELECT f.* FROM smogon_formats f
             WHERE f.best_of = ? AND f.cutoff = ? AND f.regulation IS NOT NULL
               AND EXISTS (SELECT 1 FROM smogon_details d
                           WHERE d.format = f.format AND d.month = f.month AND d.cutoff = f.cutoff)"""
    params = [best_of, DEFAULT_CUTOFF]
    if regulation:
        sql += " AND f.regulation = ?"
        params.append(regulation)
    sql += " ORDER BY f.regulation DESC, f.month DESC LIMIT 1"
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def top_usage(conn, regulation=None, limit=10, best_of=1, cutoff=DEFAULT_CUTOFF, month=None):
    """Los `limit` pokémon más usados del último mes de la regulación (o del
    `month` 'YYYY-MM' indicado). Cada fila: rank, pokemon_id, name,
    sprite_url, usage_pct, raw_count."""
    period = latest_period(conn, regulation, best_of, cutoff)
    if month and period:
        row = conn.execute(
            "SELECT * FROM smogon_formats WHERE regulation = ? AND best_of = ? AND cutoff = ? AND month = ?",
            (period["regulation"], best_of, cutoff, month)).fetchone()
        period = dict(row) if row else None
    if not period:
        return []
    rows = conn.execute(
        """SELECT u.rank, u.pokemon_id, p.name, p.sprite_url, u.usage_pct, u.raw_count
           FROM smogon_usage u JOIN pokemon p ON p.id = u.pokemon_id
           WHERE u.format = ? AND u.month = ? AND u.cutoff = ?
           ORDER BY u.usage_pct DESC LIMIT ?""",
        (period["format"], period["month"], cutoff, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def parse_spread(spread):
    """'Jolly:0/32/0/0/2/32' -> {'nature': 'jolly', 'sp': {'hp':0,...,'spe':32}}.
    Los números son Puntos de Esfuerzo (0-32 por stat), no EVs."""
    nature, _, nums = spread.partition(":")
    values = [int(x) for x in nums.split("/")] if nums else []
    values += [0] * (6 - len(values))
    return {"nature": nature.lower(), "sp": dict(zip(_STAT_KEYS, values))}


def fallback_spread(conn, pokemon_id, nature=None):
    """Reparto más usado en Smogon para `pokemon_id` (el mes más reciente que lo
    tenga, de cualquier regulación), preferiendo la misma naturaleza. Para sets
    de torneo publicados sin PE. None si Smogon no tiene repartos suyos.
    Devuelve {'nature', 'sp' (Puntos de Esfuerzo), 'pct', 'format', 'month'}."""
    rows = conn.execute(
        """SELECT format, month, name, pct FROM smogon_details
           WHERE pokemon_id = ? AND kind = 'spread'
             AND month = (SELECT MAX(month) FROM smogon_details WHERE pokemon_id = ? AND kind = 'spread')
           ORDER BY pct DESC""", (pokemon_id, pokemon_id)).fetchall()
    if not rows:
        return None
    want = (nature or "").lower()
    row = next((r for r in rows if want and r["name"].lower().startswith(want + ":")), rows[0])
    return {**parse_spread(row["name"]), "pct": row["pct"], "format": row["format"], "month": row["month"]}


def pokemon_stats(conn, pokemon_id, regulation=None, best_of=1):
    """Ficha de uso de un pokémon en una regulación (mes con detalle, cutoff
    1760). Devuelve None si no hay datos; si no, un dict con:
      period, usage_pct, rank, raw_count,
      abilities / items / moves / tera : [{name, pct}]
      spreads   : [{name, pct, nature, sp}]       (sp = Puntos de Esfuerzo)
      teammates : [{pokemon_id, name, sprite_url, pct}]
      counters  : [{pokemon_id, name, sprite_url, pct, samples, deviation}]
                  (lo normal es que Smogon no publique counters en VGC)"""
    period = _detail_period(conn, regulation, best_of)
    if not period:
        return None
    key = (period["format"], period["month"], period["cutoff"], pokemon_id)
    usage = conn.execute(
        "SELECT usage_pct, rank, raw_count FROM smogon_usage "
        "WHERE format=? AND month=? AND cutoff=? AND pokemon_id=?", key).fetchone()
    if not usage:
        return None
    result = {"period": period, **dict(usage)}
    details = conn.execute(
        """SELECT d.kind, d.name, d.ref_id, d.pct, d.extra1, d.extra2, p.name AS ref_name, p.sprite_url
           FROM smogon_details d LEFT JOIN pokemon p ON p.id = d.ref_id
           WHERE d.format=? AND d.month=? AND d.cutoff=? AND d.pokemon_id=?
           ORDER BY d.pct DESC""", key).fetchall()
    result.update(abilities=[], items=[], moves=[], tera=[], spreads=[], teammates=[], counters=[])
    plural = {"ability": "abilities", "item": "items", "move": "moves", "tera": "tera"}
    for d in details:
        kind = d["kind"]
        if kind in plural:
            result[plural[kind]].append({"name": d["name"], "pct": d["pct"]})
        elif kind == "spread":
            result["spreads"].append({"name": d["name"], "pct": d["pct"], **parse_spread(d["name"])})
        elif kind == "teammate":
            result["teammates"].append({"pokemon_id": d["ref_id"], "name": d["ref_name"] or d["name"],
                                        "sprite_url": d["sprite_url"], "pct": d["pct"]})
        elif kind == "counter":
            result["counters"].append({"pokemon_id": d["ref_id"], "name": d["ref_name"] or d["name"],
                                       "sprite_url": d["sprite_url"], "pct": d["pct"],
                                       "samples": d["extra1"], "deviation": d["extra2"]})
    return result


def usage_trend(conn, pokemon_id, best_of=1, cutoff=DEFAULT_CUTOFF):
    """Uso mes a mes de un pokémon: [{month, regulation, format, usage_pct,
    rank, battles}] ordenado por mes. Un mes con cambio de regulación aparece
    dos veces (una por regulación). Meses sin el pokémon no aparecen."""
    rows = conn.execute(
        """SELECT u.month, u.regulation, u.format, u.usage_pct, u.rank, f.battles
           FROM smogon_usage u
           JOIN smogon_formats f ON f.format = u.format AND f.month = u.month AND f.cutoff = u.cutoff
           WHERE u.pokemon_id = ? AND u.best_of = ? AND u.cutoff = ?
           ORDER BY u.month, u.regulation""",
        (pokemon_id, best_of, cutoff),
    ).fetchall()
    return [dict(r) for r in rows]


def speed_tiers(conn, regulation=None, best_of=1, top_pokemon=30, spreads_per_pokemon=2, min_pct=5.0):
    """Velocidad final (nivel 50, IV 31) de los repartos más usados de los
    pokémon más usados. Lista ordenada de más a menos rápida, cada fila:
      pokemon_id, name, usage_pct, spread (texto Smogon), spread_pct, nature,
      speed_sp (Puntos de Esfuerzo en Vel), speed (stat final), speed_scarf
      (x1.5 Pañuelo Elegido), base_speed.
    Conversión: los repartos de Smogon en Champions ya son Puntos de Esfuerzo
    (0-32), no EVs. El proyecto los pasa a EVs con 1 PE = 8 EVs (web.py,
    PE_TO_EV) y aplica damage_calc.calc_stat, así que aquí se hace igual:
    stat = ((2*base+31 + 2*PE)*50//100 + 5) * naturaleza (1.1/1.0/0.9).
    Se ignoran repartos con menos de `min_pct`% entre los del pokémon."""
    period = _detail_period(conn, regulation, best_of)
    if not period:
        return []
    top = conn.execute(
        """SELECT u.pokemon_id, p.name, p.speed AS base_speed, u.usage_pct
           FROM smogon_usage u JOIN pokemon p ON p.id = u.pokemon_id
           WHERE u.format=? AND u.month=? AND u.cutoff=?
           ORDER BY u.usage_pct DESC LIMIT ?""",
        (period["format"], period["month"], period["cutoff"], top_pokemon),
    ).fetchall()
    out = []
    for mon in top:
        spreads = conn.execute(
            """SELECT name, pct FROM smogon_details
               WHERE format=? AND month=? AND cutoff=? AND pokemon_id=? AND kind='spread' AND pct >= ?
               ORDER BY pct DESC LIMIT ?""",
            (period["format"], period["month"], period["cutoff"], mon["pokemon_id"], min_pct,
             spreads_per_pokemon),
        ).fetchall()
        for sp in spreads:
            parsed = parse_spread(sp["name"])
            pe = parsed["sp"]["spe"]
            nat = damage_calc.nature_modifier(parsed["nature"], "speed")
            speed = damage_calc.calc_stat(mon["base_speed"], pe * 8, 31, 50, nat)
            out.append({"pokemon_id": mon["pokemon_id"], "name": mon["name"],
                        "usage_pct": mon["usage_pct"], "spread": sp["name"], "spread_pct": sp["pct"],
                        "nature": parsed["nature"], "speed_sp": pe, "speed": speed,
                        "speed_scarf": speed * 3 // 2, "base_speed": mon["base_speed"]})
    out.sort(key=lambda r: -r["speed"])
    return out
