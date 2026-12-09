"""ETL: superpone los datos de movimientos de Pokémon Showdown (mod Champions).

PokeAPI no refleja los cambios de equilibrio de Pokémon Champions (poder,
precisión, PP, tipo...) ni trae descripción para algunos movimientos de Gen 9.
Showdown sí: su mod `champions` (regulación vigente, VGC 2026 Reg M-B) los
lleva al día. Esto es un *overlay*: corre justo después de `populate` (que
inserta los movimientos de PokeAPI) y puede repetirse sin problema.

Precedencia: Showdown (mod Champions) gana en poder, precisión, PP, prioridad,
tipo, clase de daño, objetivo y textos; el texto de PokeAPI solo se conserva si
Showdown no tiene descripción. Además guarda:
  - `moves.flags`: lista JSON de flags de mecánica (contact, sound, punch...)
    que usa la calculadora.
  - `move_changes`: una fila por campo de combate que difiere entre Gen 9 base
    y el mod Champions (se reconstruye en cada ejecución).

Requiere Node + npm (el exportador vive en tools/showdown/).
"""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent.parent / "tools" / "showdown"

# Campos de combate que se comparan Gen 9 base vs Champions.
DIFF_FIELDS = ("basePower", "accuracy", "pp", "priority", "type", "category", "target", "flags", "secondary")

# Showdown -> PokeAPI para objetivos sin ambigüedad. Los ambiguos (normal, any,
# adjacentFoe, all, scripted...) no tienen equivalente 1:1, así que se conserva
# el valor de PokeAPI (ningún movimiento cambia de objetivo en Champions).
TARGET_MAP = {
    "allAdjacentFoes": "all-opponents",
    "allAdjacent": "all-other-pokemon",
    "self": "user",
    "adjacentAlly": "ally",
    "allySide": "users-field",
    "foeSide": "opponents-field",
    "allyTeam": "user-and-allies",
    "randomNormal": "random-opponent",
}


# Nombres de PokeAPI que no coinciden con el id de Showdown tras quitar guiones.
ID_REMAPS = {"vice-grip": "visegrip"}


def _node():
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        raise RuntimeError(
            "Node.js/npm no encontrado en el PATH. populate_showdown necesita Node "
            "(https://nodejs.org) para exportar los movimientos de Pokémon Showdown."
        )
    return node, npm


def run_exporter():
    """Ejecuta tools/showdown/export_moves.js y devuelve el JSON parseado."""
    node, npm = _node()
    if not (TOOL_DIR / "node_modules" / "pokemon-showdown").exists():
        print("  Instalando pokemon-showdown (npm install)...")
        r = subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=str(TOOL_DIR))
        if r.returncode != 0:
            raise RuntimeError("npm install falló en tools/showdown")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "moves.json"
        r = subprocess.run(
            [node, str(TOOL_DIR / "export_moves.js"), str(out)],
            cwd=str(TOOL_DIR), capture_output=True, text=True, encoding="utf-8",
        )
        if r.returncode != 0:
            raise RuntimeError(f"export_moves.js falló: {r.stderr.strip() or r.stdout.strip()}")
        return json.loads(out.read_text(encoding="utf-8"))


def _norm(field, move):
    """Valor comparable/almacenable de un campo de un movimiento exportado."""
    v = move.get(field)
    if field == "flags":
        return ", ".join(v or [])
    if field == "secondary":
        sec = move.get("secondaries") or ([v] if v else None)
        return json.dumps(sec, sort_keys=True) if sec else ""
    if field == "accuracy" and v is None:
        return "never"
    return v


def compute_changes(move):
    base = move.get("base")
    if not base:
        return []
    out = []
    for f in DIFF_FIELDS:
        b, c = _norm(f, base), _norm(f, move)
        if b != c:
            out.append((f, str(b), str(c)))
    return out


def populate_showdown(conn):
    data = run_exporter()
    sd_moves = {m["id"]: m for m in data["moves"]}
    print(f"  Showdown {data['showdownVersion']}, mod '{data['mod']}': {len(sd_moves)} movimientos")

    type_ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM types")}
    ours = conn.execute(
        "SELECT id, name, power, target, effect, short_effect FROM moves"
    ).fetchall()

    overlaid = 0
    unmatched_ours = []
    matched_ids = set()
    changes = []
    for row in ours:
        sid = ID_REMAPS.get(row["name"], row["name"].replace("-", ""))
        m = sd_moves.get(sid)
        if not m:
            unmatched_ours.append(row["name"])
            continue
        matched_ids.add(sid)

        category = m["category"].lower()
        bp = m["basePower"]
        # Showdown usa basePower 0 también para poder variable (Low Kick...), que
        # en PokeAPI es NULL; solo se machaca si Showdown da un poder real.
        power = bp if bp > 0 else (None if category == "status" else row["power"])

        target = TARGET_MAP.get(m["target"], row["target"])

        effect = m["desc"] or row["effect"]
        short_effect = m["shortDesc"] or row["short_effect"]

        # Efectos secundarios (Sheer Force los potencia). Algunos movimientos
        # tienen el efecto en código (hasSheerForce) en vez de en `secondaries`.
        sec = m.get("secondaries") or ([m["secondary"]] if m.get("secondary") else None)
        if not sec and m.get("hasSheerForce"):
            sec = [{"hasSheerForce": True}]

        conn.execute(
            """UPDATE moves SET power=?, accuracy=?, pp=?, priority=?, type_id=COALESCE(?, type_id),
                      damage_class=?, target=?, effect=?, short_effect=?, flags=?, secondaries=?
               WHERE id=?""",
            (
                power, m["accuracy"], m["pp"], m["priority"],
                type_ids.get(m["type"].lower()), category, target,
                effect, short_effect, json.dumps(m["flags"]),
                json.dumps(sec) if sec else None, row["id"],
            ),
        )
        overlaid += 1
        for f, b, c in compute_changes(m):
            changes.append((row["id"], f, b, c))

    conn.execute("DELETE FROM move_changes")
    conn.executemany(
        "INSERT INTO move_changes (move_id, field, base_value, champions_value) VALUES (?, ?, ?, ?)",
        changes,
    )
    conn.commit()

    unmatched_sd = sorted(i for i in sd_moves if i not in matched_ids)
    changed_moves = len({c[0] for c in changes})
    print(f"  Movimientos superpuestos: {overlaid}/{len(ours)}")
    print(f"  Cambios Champions vs Gen 9: {len(changes)} campos en {changed_moves} movimientos")
    print(f"  Sin equivalente en Showdown ({len(unmatched_ours)}): {', '.join(unmatched_ours[:15])}{'...' if len(unmatched_ours) > 15 else ''}")
    print(f"  En Showdown pero no en nuestra BD ({len(unmatched_sd)}): {', '.join(unmatched_sd[:15])}{'...' if len(unmatched_sd) > 15 else ''}")

    _overlay_species(conn, data.get("species") or [])
    _overlay_ability_texts(conn, data.get("abilities") or [])
    _store_champions_items(conn, data.get("items") or [])
    return overlaid


def _store_champions_items(conn, items):
    """Lista de objetos legales en Champions (la usa prune_items.py, que corre
    después de populate_items, para no borrar los que no tienen uso aún)."""
    if not items:
        print("  AVISO: Showdown no devolvió objetos; se conserva la lista anterior.")
        return
    conn.execute("DELETE FROM champions_items")
    conn.executemany(
        "INSERT OR IGNORE INTO champions_items (id, name) VALUES (?, ?)",
        [(i["id"], i["name"]) for i in items],
    )
    conn.commit()
    print(f"  Objetos legales en Champions según Showdown: {len(items)}")


# Nombres de Pokémon de PokeAPI cuyo id en Showdown no es "quitar guiones".
SPECIES_ID_REMAPS = {
    "basculegion-female": "basculegionf",
    "indeedee-female": "indeedeef",
    "indeedee-male": "indeedee",
    "meowstic-male-mega": "meowsticmega",
    "tauros-paldea-aqua-breed": "taurospaldeaaqua",
    "tauros-paldea-blaze-breed": "taurospaldeablaze",
    "tauros-paldea-combat-breed": "taurospaldeacombat",
}


def _species_id(pokemon_name):
    return SPECIES_ID_REMAPS.get(pokemon_name, pokemon_name.replace("-", ""))


def _ability_slug(name):
    return name.lower().replace("'", "").replace(" ", "-")


def _overlay_species(conn, species):
    """Datos de especie de Showdown (mod Champions):
      - `pokemon.nfe` (para Eviolite).
      - Movimientos aprendibles: Showdown manda (Champions tiene su propia
        lista, distinta de la de Escarlata/Púrpura, p. ej. Feint en Maushold).
        Se reemplaza `pokemon_moves` con learn_method='champions' (Champions no
        tiene niveles ni MT). Si Showdown no tiene lista, se conserva PokeAPI.
      - Habilidades solo para formas que PokeAPI deja sin ninguna (Megas
        nuevas de Champions); para el resto manda PokeAPI."""
    sd = {s["id"]: s for s in species}
    ability_ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM abilities")}
    move_ids = {}
    for r in conn.execute("SELECT id, name FROM moves"):
        move_ids[ID_REMAPS.get(r["name"], r["name"].replace("-", ""))] = r["id"]
    nfe_set = 0
    unmatched = []
    filled = []
    learnsets = 0
    kept_pokeapi = []
    unknown_moves = set()
    for p in conn.execute("SELECT id, name FROM pokemon").fetchall():
        s = sd.get(_species_id(p["name"]))
        # Formas con nombre largo en PokeAPI (tauros-paldea-combat-breed...):
        # el estado evolutivo es el de la especie base.
        base = s or sd.get(p["name"].split("-")[0])
        if base is None:
            unmatched.append(p["name"])
            conn.execute("UPDATE pokemon SET nfe=NULL WHERE id=?", (p["id"],))
            continue
        conn.execute("UPDATE pokemon SET nfe=? WHERE id=?", (int(base["nfe"]), p["id"]))
        nfe_set += 1

        if s is None:
            continue

        pool = [move_ids[m] for m in s.get("learnset") or [] if m in move_ids]
        unknown_moves.update(m for m in s.get("learnset") or [] if m not in move_ids)
        if pool:
            conn.execute("DELETE FROM pokemon_moves WHERE pokemon_id=?", (p["id"],))
            conn.executemany(
                "INSERT OR IGNORE INTO pokemon_moves (pokemon_id, move_id, learn_method, level_learned_at) "
                "VALUES (?, ?, 'champions', NULL)",
                [(p["id"], mid) for mid in pool],
            )
            learnsets += 1
        else:
            kept_pokeapi.append(p["name"])

        has_any = conn.execute(
            "SELECT 1 FROM pokemon_abilities WHERE pokemon_id=? LIMIT 1", (p["id"],)
        ).fetchone()
        if has_any:
            continue
        for slot, (key, ab_name) in enumerate(s["abilities"].items(), start=1):
            ab_id = ability_ids.get(_ability_slug(ab_name))
            if ab_id is None:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO pokemon_abilities (pokemon_id, ability_id, is_hidden, slot) "
                "VALUES (?, ?, ?, ?)",
                (p["id"], ab_id, int(key == "H"), slot),
            )
            filled.append(f"{p['name']}:{ab_name}")
    conn.commit()
    print(f"  Especies con nfe desde Showdown: {nfe_set} (sin equivalente: {len(unmatched)}"
          f"{': ' + ', '.join(unmatched[:10]) if unmatched else ''})")
    print(f"  Movimientos aprendibles desde Showdown: {learnsets} Pokémon"
          f" (sin lista en Showdown, se queda PokeAPI: {', '.join(kept_pokeapi) or 'ninguno'})")
    if unknown_moves:
        print(f"  Movimientos de Showdown que no están en nuestra BD ({len(unknown_moves)}): "
              f"{', '.join(sorted(unknown_moves)[:15])}")
    if filled:
        print(f"  Habilidades rellenadas desde Showdown (PokeAPI no tenía): {', '.join(filled)}")


def _overlay_ability_texts(conn, abilities):
    """Textos de habilidades: Showdown (mod Champions) manda, porque refleja
    los cambios de Champions (Healer 50 %, Unseen Fist...). Si Showdown no
    tiene texto, se conserva el de PokeAPI."""
    n = 0
    for a in abilities:
        if not (a.get("desc") or a.get("shortDesc")):
            continue
        cur = conn.execute(
            "UPDATE abilities SET effect=COALESCE(NULLIF(?, ''), effect), "
            "short_effect=COALESCE(NULLIF(?, ''), short_effect) WHERE name=?",
            (a.get("desc"), a.get("shortDesc"), _ability_slug(a["name"]).replace("(", "").replace(")", "")),
        )
        n += cur.rowcount
    conn.commit()
    print(f"  Textos de habilidades desde Showdown: {n}")
