"""ETL: superpone los datos de movimientos de Pokémon Showdown (mod Champions).

PokeAPI no refleja los cambios de equilibrio de Pokémon Champions (poder,
precisión, PP, tipo...) ni trae descripción para algunos movimientos de Gen 9.
Showdown sí: su mod de Champions (el del formato "VGC 2026 Reg M-?" más
reciente; hoy `champions` = Reg M-D) los lleva al día. Esto es un *overlay*: corre justo después de `populate` (que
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

import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent.parent / "tools" / "showdown"

# Pokémon Showdown se usa desde su repo (no desde npm: el paquete npm va por
# detrás de las regulaciones de Champions) fijado a un commit concreto para que
# los datos sean reproducibles; se descarga y compila solo, una carpeta por SHA
# (ver _vendor_dir). Qué commit se usa, por orden:
#   1. env SHOWDOWN_SHA (scripts/scheduled_update.py prueba así el master nuevo),
#   2. instance/showdown_sha.txt: el último commit con el que una actualización
#      automática pasó la comprobación de salud y los tests (lo escribe
#      scheduled_update; así Showdown se actualiza solo, sin tocar código),
#   3. DEFAULT_SHOWDOWN_SHA (respaldo, p. ej. en un clon nuevo del repo).
DEFAULT_SHOWDOWN_SHA = "59d1ddf8aa3d01bb54ad3a5a0721b8543f5ceeb4"  # master, 2026-12-08
PIN_FILE = Path(__file__).resolve().parent.parent / "instance" / "showdown_sha.txt"
_SHA_RE = re.compile(r"[0-9a-f]{40}")


def current_sha():
    """Commit de Showdown a usar (ver arriba). Solo acepta SHA completos."""
    import os
    env = os.environ.get("SHOWDOWN_SHA", "").strip().lower()
    if _SHA_RE.fullmatch(env):
        return env
    try:
        pinned = PIN_FILE.read_text(encoding="utf-8").strip().lower()
    except OSError:
        pinned = ""
    return pinned if _SHA_RE.fullmatch(pinned) else DEFAULT_SHOWDOWN_SHA


SHOWDOWN_SHA = current_sha()


def _vendor_dir():
    """Dónde se compila Showdown. FUERA del proyecto a propósito: el proyecto
    vive en OneDrive, que bloquea ficheros al sincronizar (EPERM en npm) y no
    debe subir miles de ficheros de node_modules. Override: SHOWDOWN_DIR."""
    import os
    if os.environ.get("SHOWDOWN_DIR"):
        return Path(os.environ["SHOWDOWN_DIR"])
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "pokemon-champions-wiki" / "showdown" / SHOWDOWN_SHA[:12]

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


def ensure_showdown(node, npm):
    """Descarga y compila Pokémon Showdown en el commit SHOWDOWN_SHA (una vez).

    Se compila en una carpeta temporal hermana y solo se renombra a la final
    si todo fue bien: una instalación a medias nunca queda como "buena"."""
    vendor = _vendor_dir()
    stamp = vendor / ".sha"
    if stamp.exists() and stamp.read_text().strip() == SHOWDOWN_SHA and (vendor / "dist" / "sim").exists():
        return vendor
    print(f"  Descargando pokemon-showdown @ {SHOWDOWN_SHA[:10]} desde GitHub -> {vendor}")
    work = vendor.with_name(vendor.name + ".tmp")
    for d in (work, vendor):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    url = f"https://codeload.github.com/smogon/pokemon-showdown/tar.gz/{SHOWDOWN_SHA}"
    with urllib.request.urlopen(url, timeout=180) as resp:
        blob = resp.read()
    work.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
        for member in tf.getmembers():
            parts = Path(member.name).parts[1:]  # quita la carpeta raíz del tarball
            if not parts or ".." in parts or member.islnk() or member.issym():
                continue
            member.name = "/".join(parts)
            tf.extract(member, work)
    # npm ci: versiones exactas del package-lock de Showdown. Sin --omit: el
    # binario de esbuild (necesario para `node build`) es dependencia opcional.
    print("  Instalando dependencias y compilando (npm ci + node build)...")
    install = [npm, "ci" if (work / "package-lock.json").exists() else "install", "--no-audit", "--no-fund"]
    r = subprocess.run(install, cwd=str(work))
    if r.returncode != 0:
        raise RuntimeError(f"npm falló compilando Showdown en {work}")
    r = subprocess.run([node, "build"], cwd=str(work))
    if r.returncode != 0:
        raise RuntimeError(f"node build falló compilando Showdown en {work}")
    (work / ".sha").write_text(SHOWDOWN_SHA)
    work.rename(vendor)
    return vendor


def run_exporter():
    """Ejecuta tools/showdown/export_moves.js y devuelve el JSON parseado."""
    import os
    node, npm = _node()
    vendor = ensure_showdown(node, npm)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "moves.json"
        r = subprocess.run(
            [node, str(TOOL_DIR / "export_moves.js"), str(out)],
            cwd=str(TOOL_DIR), capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "SHOWDOWN_DIR": str(vendor)},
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


def _multihit_json(move):
    """`moves.multihit`: JSON {"min", "max", "acc"} o None si el movimiento
    golpea una sola vez. `acc` = cada golpe tira precisión (Triple Axel,
    Population Bomb): pueden ser de 1 a `max` golpes."""
    mh = move.get("multihit")
    if not mh:
        return None
    lo, hi = (mh, mh) if isinstance(mh, int) else (mh[0], mh[1])
    acc = bool(move.get("multiaccuracy"))
    return json.dumps({"min": 1 if acc else lo, "max": hi, "acc": acc})


def populate_showdown(conn):
    data = run_exporter()
    sd_moves = {m["id"]: m for m in data["moves"]}
    print(f"  Showdown @ {SHOWDOWN_SHA[:10]} (paquete {data['showdownVersion']}), formato '{data['format']}' "
          f"-> mod '{data['mod']}' ({data['regulation']}): {len(sd_moves)} movimientos")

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
                      damage_class=?, target=?, effect=?, short_effect=?, flags=?, secondaries=?,
                      multihit=?, will_crit=?
               WHERE id=?""",
            (
                power, m["accuracy"], m["pp"], m["priority"],
                type_ids.get(m["type"].lower()), category, target,
                effect, short_effect, json.dumps(m["flags"]),
                json.dumps(sec) if sec else None,
                _multihit_json(m), int(bool(m.get("willCrit"))), row["id"],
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
    _store_champions_pokemon(conn, data.get("species") or [])
    _store_regulation_changes(conn, data)
    return overlaid


def _store_champions_pokemon(conn, species):
    """Especies legales en Champions (la usa prune_roster.py, que corre al
    final, para conservar las legales sin uso todavía: el roster sigue solo
    a cada regulación nueva). Si Showdown no marca ninguna, se conserva la
    lista anterior."""
    legal = [(s["id"], s["name"]) for s in species if s.get("legal")]
    if not legal:
        print("  AVISO: Showdown no marcó especies legales; se conserva la lista anterior.")
        return
    conn.execute("DELETE FROM champions_pokemon")
    conn.executemany("INSERT OR IGNORE INTO champions_pokemon (id, name) VALUES (?, ?)", legal)
    conn.commit()
    print(f"  Especies legales en Champions según Showdown: {len(legal)}")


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


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _store_regulation_changes(conn, data):
    """Diferencias entre la regulación anterior (otro mod de Showdown) y la
    actual: campos de combate de movimientos, legalidad de objetos y learnsets
    por Pokémon. Si Showdown no tiene mod anterior, se vacía la tabla."""
    prev = data.get("prev")
    conn.execute("DELETE FROM regulation_changes")
    mods = ", ".join(f"{m['reg']}->{m['mod']}" for m in data.get("mods", []))
    print(f"  Mods de regulación en Showdown: {mods}")
    if not prev:
        conn.commit()
        print("  Sin mod de regulación anterior: no hay comparación entre regulaciones.")
        return
    from_reg, to_reg = prev["reg"], data["regulation"]
    rows = []

    # Movimientos: mismos campos que move_changes, mod anterior vs actual.
    cur_moves = {m["id"]: m for m in data["moves"]}
    prev_moves = {m["id"]: m for m in prev["moves"]}
    ours = {}  # id Showdown -> nombre (slug) en nuestra BD
    for r in conn.execute("SELECT id, name FROM moves"):
        ours[ID_REMAPS.get(r["name"], r["name"].replace("-", ""))] = r["name"]
    for sid, cm in cur_moves.items():
        pm = prev_moves.get(sid)
        if pm is None or sid not in ours:
            continue
        for f in DIFF_FIELDS:
            b, c = _norm(f, pm), _norm(f, cm)
            if b != c:
                rows.append(("move", ours[sid], f, str(b), str(c), from_reg, to_reg))
    n_moves = len({r[1] for r in rows})

    # Objetos: legalidad (sin isNonstandard) en cada mod.
    cur_items = {i["id"]: i["name"] for i in data["items"]}
    prev_items = {i["id"]: i["name"] for i in prev["items"]}
    added = sorted(set(cur_items) - set(prev_items))
    removed = sorted(set(prev_items) - set(cur_items))
    for iid in added:
        rows.append(("item", _slug(cur_items[iid]), "legal", "illegal", "legal", from_reg, to_reg))
    for iid in removed:
        rows.append(("item", _slug(prev_items[iid]), "legal", "legal", "illegal", from_reg, to_reg))

    # Learnsets por Pokémon.
    cur_sp = {s["id"]: set(s["learnset"]) for s in data["species"]}
    prev_sp = {s["id"]: set(s["learnset"]) for s in prev["species"]}
    n_learn = 0
    for p in conn.execute("SELECT name FROM pokemon").fetchall():
        sid = _species_id(p["name"])
        if sid not in cur_sp or sid not in prev_sp:
            continue
        add = sorted(ours[m] for m in cur_sp[sid] - prev_sp[sid] if m in ours)
        rem = sorted(ours[m] for m in prev_sp[sid] - cur_sp[sid] if m in ours)
        if add:
            rows.append(("learnset", p["name"], "added", None, ", ".join(add), from_reg, to_reg))
        if rem:
            rows.append(("learnset", p["name"], "removed", ", ".join(rem), None, from_reg, to_reg))
        if add or rem:
            n_learn += 1
    conn.executemany("INSERT OR REPLACE INTO regulation_changes VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    print(f"  Cambios {from_reg} -> {to_reg} (mod '{prev['mod']}' -> '{data['mod']}'): "
          f"{n_moves} movimientos, {len(added)} objetos añadidos / {len(removed)} retirados, "
          f"{n_learn} pokémon con learnset distinto")


# Nombres de Pokémon de PokeAPI cuyo id en Showdown no es "quitar guiones".
SPECIES_ID_REMAPS = {
    "basculegion-female": "basculegionf",
    "indeedee-female": "indeedeef",
    "indeedee-male": "indeedee",
    "meowstic-female": "meowsticf",
    "meowstic-male-mega": "meowsticmmega",   # Showdown: meowsticmmega / meowsticfmega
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
