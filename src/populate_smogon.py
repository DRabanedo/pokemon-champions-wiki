"""ETL: estadísticas mensuales de uso de Smogon (https://www.smogon.com/stats/)
para los formatos VGC de Pokémon Champions (gen9championsvgc2026reg<x>[bo3]).

Qué guarda (ver tablas en db.py):
  smogon_formats  — un registro por formato/mes/cutoff (+ nº de batallas)
  smogon_usage    — uso % y ranking de cada pokémon
  smogon_details  — habilidades, objetos, repartos, movimientos, compañeros,
                    counters y teras más usados de cada pokémon

Decisiones:
  - Cutoff 1760 (ladder alto): es el que Smogon recomienda para "meta real" y
    el único con detalle completo. Cutoff 0 (todos los jugadores) se guarda
    solo como uso (smogon_usage), útil para ver el meta de la gente "normal";
    el detalle de 0 no aporta y multiplicaría el tamaño de la BD.
  - Unidades: el chaos JSON da PESOS, no porcentajes. `usage` es la fracción
    de equipos que llevan el pokémon (suma 6 en dobles) -> usage_pct = usage*100.
    Habilidades/objetos/repartos/tera suman W (peso total del pokémon) ->
    pct = peso/W*100 (suman 100). Movimientos y compañeros también se dividen
    entre W, pero cada pokémon lleva 4 movimientos / 5 compañeros, así que
    suman ~400% / ~500% (es "% de sets que llevan ese movimiento").
  - Los repartos de Smogon para Champions YA vienen en Puntos de Esfuerzo
    (0-32 por stat, ver web.py PE_TO_EV), no en EVs: no se convierte nada.
  - Detalle (habilidades/objetos/...) solo del mes con MÁS batallas de cada
    formato (el mes de transición entre regulaciones es parcial y ruidoso);
    el uso, en cambio, se guarda de todos los meses para ver tendencias.
    Sin esto la BD pasaba de 13 a 31 MB (se sube entera a PythonAnywhere).
  - Los archivos de cada mes son inmutables una vez publicados -> se cachean
    (get_json por defecto). Los índices (lista de meses y de archivos) NO.
"""

import re

from .api_client import get_json, get_text
from .roster import resolve_pokemon_id

STATS_URL = "https://www.smogon.com/stats/"
# Champions salió en abril de 2026; no hace falta mirar meses anteriores.
MIN_MONTH = "2026-04"
# Cutoffs que descargamos: 1760 con detalle, 0 solo para el uso.
DETAIL_CUTOFF = 1760
USAGE_ONLY_CUTOFFS = (0,)
CUTOFFS = (DETAIL_CUTOFF,) + USAGE_ONLY_CUTOFFS

# Cuántas filas de detalle se guardan por pokémon y tipo (y pct mínimo), para
# no inflar pokedex.db (que se sube entero a PythonAnywhere).
TOP_N = {"ability": 4, "item": 12, "spread": 8, "move": 16, "teammate": 15,
         "counter": 10, "tera": 6}
MIN_PCT = 0.5

FORMAT_RE = re.compile(r"^gen9championsvgc2026reg(m[a-z])(bo3)?$")
FILE_RE = re.compile(r'href="(gen9championsvgc2026reg[a-z0-9]+)-(\d+)\.json"')


def _discover():
    """Devuelve [(month, format, cutoff)] para todos los formatos VGC de
    Champions. Los índices se piden SIEMPRE sin caché: crecen cada mes."""
    index = get_text(STATS_URL, use_cache=False)
    months = sorted(set(re.findall(r'href="(\d{4}-\d{2})/"', index)))
    found = []
    for month in months:
        if month < MIN_MONTH:
            continue
        try:
            listing = get_text(f"{STATS_URL}{month}/chaos/", use_cache=False)
        except RuntimeError:
            continue
        for fmt, cutoff in sorted(set(FILE_RE.findall(listing))):
            if FORMAT_RE.match(fmt) and int(cutoff) in CUTOFFS:
                found.append((month, fmt, int(cutoff)))
    return found


# Valores "vacío" de Smogon que no son pokémon/objeto/habilidad/movimiento reales.
JUNK = {"", "empty", "nothing", "noability", "other"}
# Objetos que Smogon nombra distinto a PokeAPI (Leek = Stick en PokeAPI).
ALIASES = {"leek": "stick"}


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _lookup(conn, table):
    return {_norm(r["name"]): r["name"] for r in conn.execute(f"SELECT name FROM {table}")}


def _top(rows, kind):
    rows = [r for r in rows if r[1] >= MIN_PCT]
    rows.sort(key=lambda r: -r[1])
    return rows[:TOP_N[kind]]


def _details_for(mon, resolve, lookups, stats):
    """Filas (kind, name, ref_id, pct, extra1, extra2) de un pokémon."""
    total = sum(mon.get("Abilities", {}).values()) or 1.0
    out = []

    def simple(key, kind, table, per_total=total):
        rows = []
        for raw, w in mon.get(key, {}).items():
            if _norm(raw) in JUNK:
                continue
            key = ALIASES.get(_norm(raw), _norm(raw))
            slug = lookups[table].get(key) if table else None
            if table and slug is None:
                stats["unresolved_" + table].add(raw)
            rows.append((slug or raw, 100.0 * w / per_total))
        for name, pct in _top(rows, kind):
            out.append((kind, name, None, pct, None, None))

    simple("Abilities", "ability", "abilities")
    simple("Items", "item", "items")
    simple("Moves", "move", "moves")
    spreads = [(raw, 100.0 * w / total) for raw, w in mon.get("Spreads", {}).items()]
    for name, pct in _top(spreads, "spread"):
        out.append(("spread", name, None, pct, None, None))
    tera = [(raw, 100.0 * w / total) for raw, w in mon.get("Tera Types", {}).items()
            if raw != "nothing"]
    for name, pct in _top(tera, "tera"):
        out.append(("tera", name, None, pct, None, None))

    for raw, w in mon.get("Teammates", {}).items():
        if _norm(raw) in JUNK:
            continue
        rid = resolve(raw)
        if rid is None:
            stats["unresolved_pokemon"].add(raw)
            continue
        pct = 100.0 * w / total
        if pct >= MIN_PCT:
            out.append(("teammate", raw, rid, pct, None, None))
    # Los teammates se ordenan/recortan tras resolver
    tm = sorted((r for r in out if r[0] == "teammate"), key=lambda r: -r[3])
    out = [r for r in out if r[0] != "teammate"] + tm[:TOP_N["teammate"]]

    # "Checks and Counters": {rival: {n: muestras, p: prob. de que el rival
    # gane/te fuerce a cambiar, d: desviación}}. Smogon ordena por p-4d.
    # pct = p*100, extra1 = n (muestras), extra2 = d*100.
    counters = []
    for raw, vals in mon.get("Checks and Counters", {}).items():
        rid = resolve(raw)
        if rid is None:
            stats["unresolved_pokemon"].add(raw)
            continue
        n, p, d = vals["n"], vals["p"], vals["d"]
        counters.append((p - 4 * d, ("counter", raw, rid, 100.0 * p, n, 100.0 * d)))
    counters.sort(key=lambda t: -t[0])
    out += [row for _, row in counters[:TOP_N["counter"]]]
    return out


def populate_smogon(conn):
    found = _discover()
    if not found:
        print("No se encontró ningún formato VGC de Champions en smogon.com/stats "
              "(¿cambió la estructura del listado?)")
        return

    for t in ("smogon_formats", "smogon_usage", "smogon_details"):
        conn.execute(f"DELETE FROM {t}")

    regs = {r["code"] for r in conn.execute("SELECT code FROM regulations")}
    lookups = {t: _lookup(conn, t) for t in ("abilities", "items", "moves")}
    cache = {}
    # Mes con más batallas por formato -> el único con detalle (ver docstring).
    # Hace falta leer el número de batallas de cada archivo antes de decidir.
    files = {}
    for month, fmt, cutoff in found:
        try:
            files[(month, fmt, cutoff)] = get_json(f"{STATS_URL}{month}/chaos/{fmt}-{cutoff}.json")
        except RuntimeError as exc:
            print(f"  [!] {fmt} {month} cutoff {cutoff}: {exc}")
    best_month = {}
    for (month, fmt, cutoff), data in files.items():
        if cutoff == DETAIL_CUTOFF:
            b = data.get("info", {}).get("number of battles") or 0
            if fmt not in best_month or b > best_month[fmt][0]:
                best_month[fmt] = (b, month)

    def resolve(name):
        if name not in cache:
            cache[name] = resolve_pokemon_id(conn, name)
        return cache[name]

    stats = {"unresolved_pokemon": set(), "unresolved_abilities": set(),
             "unresolved_items": set(), "unresolved_moves": set()}
    n_usage = n_details = 0
    loaded = []

    for month, fmt, cutoff in found:
        m = FORMAT_RE.match(fmt)
        reg = "M-" + m.group(1)[1].upper()
        best_of = 3 if m.group(2) else 1
        if reg not in regs:
            reg_db = None  # regulación aún no listada en `regulations`
        else:
            reg_db = reg
        data = files.get((month, fmt, cutoff))
        if data is None:
            continue
        with_detail = cutoff == DETAIL_CUTOFF and best_month[fmt][1] == month

        mons = data.get("data", {})
        ranked = sorted(mons.items(), key=lambda kv: -kv[1].get("usage", 0))
        # Una misma forma puede llegar con dos nombres de Smogon: se queda la de más uso.
        seen = {}
        rank = 0
        for name, mon in ranked:
            rank += 1
            pid = None if _norm(name) in JUNK else resolve(name)
            if pid is None:
                if _norm(name) in JUNK:
                    continue
                stats["unresolved_pokemon"].add(name)
                continue
            if pid in seen:
                continue
            seen[pid] = (name, mon, rank)

        conn.execute(
            "INSERT INTO smogon_formats VALUES (?,?,?,?,?,?,?)",
            (fmt, month, cutoff, reg_db, best_of,
             data.get("info", {}).get("number of battles"), len(seen)),
        )
        for pid, (name, mon, rank) in seen.items():
            conn.execute(
                "INSERT INTO smogon_usage VALUES (?,?,?,?,?,?,?,?,?)",
                (fmt, month, cutoff, reg_db, best_of, pid,
                 100.0 * mon.get("usage", 0), mon.get("Raw count"), rank),
            )
            n_usage += 1
            if not with_detail:
                continue
            rows = _details_for(mon, resolve, lookups, stats)
            conn.executemany(
                "INSERT INTO smogon_details VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(fmt, month, cutoff, pid, k, n, rid, pct, e1, e2)
                 for (k, n, rid, pct, e1, e2) in rows],
            )
            n_details += len(rows)
        loaded.append((fmt, month, cutoff, len(seen)))
        conn.commit()

    conn.commit()
    conn.execute("VACUUM")  # recupera el espacio de las filas borradas (la BD se sube entera)
    print(f"Smogon: {len(loaded)} archivos, {n_usage} filas de uso, {n_details} de detalle")
    for fmt, month, cutoff, n in loaded:
        if cutoff == DETAIL_CUTOFF:
            mark = "  (con detalle)" if best_month[fmt][1] == month else ""
            print(f"  {month}  {fmt:<34} {n} pokémon{mark}")
    for key, label in (("unresolved_pokemon", "Pokémon"), ("unresolved_abilities", "habilidades"),
                       ("unresolved_items", "objetos"), ("unresolved_moves", "movimientos")):
        if stats[key]:
            print(f"Sin coincidencia ({label}, {len(stats[key])}): {', '.join(sorted(stats[key]))}")


def main():
    from . import db
    conn = db.get_connection()
    db.create_schema(conn)
    populate_smogon(conn)
    conn.close()


if __name__ == "__main__":
    main()
