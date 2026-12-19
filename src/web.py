"""Wiki Pokémon: interfaz web sobre pokedex.db, construida con Flask."""

import json
import math
import re

from flask import Flask, abort, g, jsonify, redirect, render_template, request, url_for

from . import auth, damage_calc, db, i18n, names as gamenames, showdown_paste, stats as smogon_stats, team_index, user_db
from .auth import login_required
from .i18n import N_, translate as tr

app = Flask(__name__)
user_db.ensure(db.DB_PATH)  # crea user.db y migra datos legados de pokedex.db
i18n.init_app(app, auth._safe_next)  # antes que auth: el 400 de CSRF también se traduce
auth.init_app(app)
app.jinja_env.globals.update(
    pname=lambda x, en=None: gamenames.label("pokemon", x, en),
    mname=lambda x, en=None: gamenames.label("move", x, en),
    aname=lambda x, en=None: gamenames.label("ability", x, en),
    tname=lambda x, en=None: gamenames.label("type", x, en),
    iname=lambda x, en=None: gamenames.label("item", x, en),
    nname=lambda x, en=None: gamenames.label("nature", x, en),
    gname=gamenames.label,
    genname=gamenames.generation_label,
)


def _field(row, key):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


# Estado de la última actualización automática (lo escribe y sube
# scripts/scheduled_update.py). Solo se muestra a quien ha iniciado sesión.
UPDATE_STATUS_FILE = db.DB_PATH.parent / "instance" / "update_status.json"
UPDATE_STALE_DAYS = 3   # la tarea es diaria: 3 días sin éxito = algo pasa


def update_status():
    """dict del último estado + `stale` (días sin una actualización buena por
    encima de UPDATE_STALE_DAYS) y `warn` (hay que avisar); None si no hay."""
    from datetime import datetime
    try:
        data = json.loads(UPDATE_STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        last_ok = datetime.fromisoformat(data["last_ok"]) if data.get("last_ok") else None
    except ValueError:
        last_ok = None
    data["days_since_ok"] = (datetime.now() - last_ok).days if last_ok else None
    data["stale"] = last_ok is None or data["days_since_ok"] > UPDATE_STALE_DAYS
    sd = data.get("showdown") or {}
    data["showdown_rejected"] = bool(sd.get("candidate")) and sd.get("candidate_ok") is False
    data["warn"] = (not data.get("ok")) or data["stale"] or data["showdown_rejected"]
    return data


@app.context_processor
def _update_status_ctx():
    return {"update_status": update_status() if auth.is_logged_in() else None}


_MONTHS = (N_("January"), N_("February"), N_("March"), N_("April"), N_("May"), N_("June"),
           N_("July"), N_("August"), N_("September"), N_("October"), N_("November"), N_("December"))


@app.template_filter("ldate")
def localized_date(text):
    """Fecha scrapeada en inglés ('2 December 2026') en el idioma activo
    ('2 de diciembre de 2026'). Cualquier otro formato se deja tal cual."""
    m = re.fullmatch(r"\s*(\d{1,2}) ([A-Z][a-z]+) (\d{4})\s*", text or "")
    if not m or m.group(2) not in _MONTHS or i18n.current_lang() != "es":
        return text
    return f"{int(m.group(1))} de {tr(m.group(2)).lower()} de {m.group(3)}"


@app.template_global("desc")
def localized_description(row, changed=False):
    """Descripción corta de un movimiento/habilidad/objeto en el idioma activo.

    En español usa el texto oficial de PokeAPI (`flavor_es`) salvo que el dato
    tenga cambios en Champions (`changed`): ahí el texto de los juegos estaría
    mal y se deja el de Showdown (inglés), que sí los refleja."""
    if i18n.current_lang() == "es" and not changed:
        es = _field(row, "flavor_es")
        if es:
            return es
    return _field(row, "short_effect") or _field(row, "effect") or _field(row, "description") or ""

# Asegura que las tablas nuevas (p.ej. "Mi equipo") existen sin tener que
# re-ejecutar populate.py; create_schema usa CREATE TABLE/INDEX IF NOT EXISTS.
db.create_schema(db.get_connection())

STAT_LABELS = [
    ("hp", N_("HP")),
    ("attack", N_("Attack")),
    ("defense", N_("Defense")),
    ("special_attack", N_("Sp. Attack")),
    ("special_defense", N_("Sp. Defense")),
    ("speed", N_("Speed")),
]

# Valores de `moves.damage_class` que las plantillas traducen con `_(m.damage_class)`
# (se marcan aquí para que scripts/check_translations.py los vea).
N_("physical"), N_("special"), N_("status")

STAT_MAX = 200  # referencia para las barras de estadísticas

METHOD_LABELS = {
    "level-up": N_("Level"),
    "machine": N_("TM/HM"),
    "egg": N_("Egg"),
    "tutor": N_("Tutor"),
    "form-change": N_("Form change"),
    "light-ball-egg": N_("Egg (Light Ball)"),
    "stadium-surfing-pikachu": N_("Stadium Surfing Pikachu"),
    "xd-purification": N_("Purification (XD)"),
    "zygarde-cube": N_("Zygarde Cube"),
}

VGC_FORMAT_LABELS = {
    "champions": N_("Pokémon Champions"),
    "championsvgc2026": N_("VGC 2026"),
    "replica": N_("Victory Road"),
    "user": N_("My Sets"),
}

WEATHER_LABELS = {
    "": N_("None"),
    "rain": N_("Rain"),
    "sun": N_("Harsh Sunlight"),
    "sand": N_("Sandstorm"),
    "snow": N_("Snow"),
}

ITEM_CATEGORY_LABELS = {
    "all-machines":       "TMs / HMs",
    "all-mail":           "Mail",
    "apricorn-balls":     "Apricorn Balls",
    "apricorn-box":       "Apricorn Box",
    "bad-held-items":     "Detrimental held items",
    "baking-only":        "Baking",
    "catching-bonus":     "Catch bonus",
    "choice":             "Choice items",
    "collectibles":       "Collectibles",
    "curry-ingredients":  "Curry ingredients",
    "data-cards":         "Data cards",
    "dex-completion":     "Pokédex",
    "dynamax-crystals":   "Dynamax Crystals",
    "effort-drop":        "EV reset",
    "effort-training":    "EV training",
    "event-items":        "Event items",
    "evolution":          "Evolution",
    "flutes":             "Flutes",
    "gameplay":           "Key items",
    "healing":            "Healing",
    "held-items":         "Held items",
    "in-a-pinch":         "Pinch Berries",
    "jewels":             "Gems",
    "loot":               "Loot",
    "medicine":           "Medicine",
    "mega-stones":        "Mega Stones",
    "memories":           "Memories",
    "miracle-shooter":    "Miracle Shooter",
    "mulch":              "Mulch",
    "nature-mints":       "Nature Mints",
    "other":              "Other",
    "picky-healing":      "Healing Berries",
    "picnic":             "Picnic",
    "plates":             "Plates",
    "plot-advancement":   "Story items",
    "pp-recovery":        "PP Recovery",
    "revival":            "Revival",
    "sandwich-ingredients": "Sandwich ingredients",
    "scarves":            "Scarves",
    "special-balls":      "Special Balls",
    "species-candies":    "Species Candies",
    "species-specific":   "Species-specific",
    "spelunking":         "Spelunking",
    "standard-balls":     "Poké Balls",
    "stat-boosts":        "Stat boosts",
    "status-cures":       "Status cures",
    "tera-shard":         "Tera Shards",
    "tm-materials":       "TM Materials",
    "training":           "Training",
    "type-enhancement":   "Type enhancement",
    "type-protection":    "Type protection",
    "unused":             "Unused",
    "vitamins":           "Vitamins",
    "z-crystals":         "Z-Crystals",
}

# ─── Ability effect constants ───
# ATE: Normal-type moves → new type + ×1.2 power
_ATE_ABILITIES = {
    "pixilate":    "fairy",
    "refrigerate": "ice",
    "aerilate":    "flying",
    "galvanize":   "electric",
}

# Defender ability → set of immune types
_DEF_TYPE_IMMUNITIES = {
    "levitate":       {"ground"},
    "flash-fire":     {"fire"},
    "water-absorb":   {"water"},
    "volt-absorb":    {"electric"},
    "storm-drain":    {"water"},
    "lightning-rod":  {"electric"},
    "sap-sipper":     {"grass"},
    "motor-drive":    {"electric"},
    "well-baked-body": {"fire"},
    "earth-eater":    {"ground"},
    "dry-skin":       {"water"},
}

# Flags de mecánica de los movimientos (contact, sound, punch, bite, pulse,
# slicing, wind...) vienen de Pokémon Showdown (mod Champions) y se guardan en
# `moves.flags` (lista JSON) vía populate_showdown.py — no hay listas a mano.
def _move_flags(move) -> frozenset:
    try:
        return frozenset(json.loads(move["flags"] or "[]"))
    except (IndexError, KeyError, TypeError, ValueError):
        return frozenset()


def _has_secondary(move) -> bool:
    """¿Tiene efecto secundario? (Sheer Force). Viene de Showdown vía
    `moves.secondaries`, igual que los flags."""
    try:
        return bool(move["secondaries"])
    except (IndexError, KeyError):
        return False


# Movimientos de potencia variable que la calculadora fija igual que Showdown
# (Return/Frustration asumen amistad máxima/mínima → 102). Es una regla de
# mecánica, no una lista de datos: la potencia en BD sigue siendo NULL.
_FIXED_VARIABLE_POWER = {"return": 102, "frustration": 102}


def _calc_power(move):
    """Potencia que usa la calculadora, o None si no puede calcularla."""
    return move["power"] or _FIXED_VARIABLE_POWER.get(move["name"])


def _is_nfe(conn, pokemon_name) -> bool:
    """¿Puede evolucionar todavía? (Eviolite). Dato de Showdown en `pokemon.nfe`."""
    row = conn.execute("SELECT nfe FROM pokemon WHERE name=?", (pokemon_name,)).fetchone()
    return bool(row and row["nfe"])


# Etiquetas y formato de move_changes (cambios de movimientos en Champions,
# vienen de Pokémon Showdown vía populate_showdown.py).
_CHANGE_LABELS = {
    "basePower": N_("Power"), "accuracy": N_("Accuracy"), "pp": "PP", "priority": N_("Priority"),
    "type": N_("Type"), "category": N_("Category"), "target": N_("Target"),
    "flags": "Flags", "secondary": N_("Side effect"),
}


def _fmt_change_value(field, value):
    if value in (None, ""):
        return "—" if field != "secondary" else tr("no side effect")
    if field == "accuracy":
        return tr("never misses") if value == "never" else f"{value}%"
    if field == "secondary":
        parts = []
        for sec in json.loads(value):
            bits = [f"{sec['chance']}%"] if "chance" in sec else []
            for k in ("status", "volatileStatus"):
                if sec.get(k):
                    bits.append(sec[k])
            if sec.get("boosts"):
                bits.append(", ".join(f"{st} {v:+d}" for st, v in sec["boosts"].items()))
            if sec.get("self"):
                bits.append("(self)")
            parts.append(" ".join(bits) or tr("yes"))
        return "; ".join(parts)
    return str(value)


def _load_move_changes(conn, move_ids=None):
    """Filas de move_changes con valores ya formateados, agrupadas por move_id."""
    sql = ("SELECT mc.move_id, m.name, mc.field, mc.base_value, mc.champions_value "
           "FROM move_changes mc JOIN moves m ON m.id = mc.move_id")
    params = ()
    if move_ids is not None:
        move_ids = list(move_ids)
        if not move_ids:
            return {}
        sql += f" WHERE mc.move_id IN ({','.join('?' * len(move_ids))})"
        params = tuple(move_ids)
    grouped = {}
    for r in conn.execute(sql + " ORDER BY m.name, mc.field", params):
        grouped.setdefault(r["move_id"], []).append({
            "move": r["name"],
            "field": r["field"],
            "label": tr(_CHANGE_LABELS.get(r["field"], r["field"])),
            "before": _fmt_change_value(r["field"], r["base_value"]),
            "after": _fmt_change_value(r["field"], r["champions_value"]),
        })
    return grouped


def _load_regulation_changes(conn):
    """Cambios entre la regulación anterior y la actual (tabla regulation_changes,
    de Showdown): None si no hay datos; si no, dict con from_reg/to_reg, movimientos
    (con valores formateados), objetos añadidos/retirados y learnsets."""
    rows = conn.execute("SELECT * FROM regulation_changes ORDER BY kind, subject, field").fetchall()
    if not rows:
        return None
    out = {"from_reg": rows[0]["from_reg"], "to_reg": rows[0]["to_reg"],
           "moves": [], "items_added": [], "items_removed": [], "learnsets": {}}
    item_rows = {r["name"]: r for r in conn.execute(
        "SELECT name, display_name, display_name_es FROM items")}
    for r in rows:
        if r["kind"] == "move":
            out["moves"].append({
                "move": r["subject"], "field": r["field"],
                "label": tr(_CHANGE_LABELS.get(r["field"], r["field"])),
                "before": _fmt_change_value(r["field"], r["before"]),
                "after": _fmt_change_value(r["field"], r["after"]),
            })
        elif r["kind"] == "item":
            it = item_rows.get(r["subject"])
            entry = {"slug": r["subject"],
                     "label": gamenames.label("item", r["subject"]),
                     "known": it is not None}
            (out["items_added"] if r["after"] == "legal" else out["items_removed"]).append(entry)
        elif r["kind"] == "learnset":
            d = out["learnsets"].setdefault(r["subject"], {"added": [], "removed": []})
            d[r["field"]] = [m for m in (r["after"] if r["field"] == "added" else r["before"]).split(", ")]
    out["learnsets"] = sorted(out["learnsets"].items())
    return out


# `moves.target` values (PokeAPI) that hit several targets in doubles
# (receive the 0.75x spread modifier). Data comes from the DB, not a list.
_SPREAD_TARGETS = frozenset({"all-opponents", "all-other-pokemon"})


def _is_spread_move(move) -> bool:
    try:
        return move["target"] in _SPREAD_TARGETS
    except (IndexError, KeyError):
        return False

def _normalize_ability(s: str) -> str:
    """'Thick Fat' → 'thick-fat', 'Dragon's Maw' → 'dragons-maw'."""
    return s.strip().lower().replace("'", "").replace(" ", "-")


def _normalize_item(s: str) -> str:
    """'Life Orb' → 'life-orb', 'King\'s Shield' → 'kings-shield'. También
    acepta el nombre en español ('Cinta Elección' → 'choice-band'): el
    autocompletado de la calculadora en español escribe el nombre traducido."""
    return (gamenames.resolve("items", s) if s else None) or \
        re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


_ITEM_TYPE_BOOST = {
    "mystic-water": "water",    "sea-incense": "water",     "wave-incense": "water",
    "charcoal": "fire",         "miracle-seed": "grass",    "rose-incense": "grass",
    "magnet": "electric",       "twisted-spoon": "psychic", "odd-incense": "psychic",
    "black-belt": "fighting",   "poison-barb": "poison",    "soft-sand": "ground",
    "hard-stone": "rock",       "rock-incense": "rock",     "silver-powder": "bug",
    "spell-tag": "ghost",       "metal-coat": "steel",      "dragon-fang": "dragon",
    "black-glasses": "dark",    "silk-scarf": "normal",     "sharp-beak": "flying",
    "never-melt-ice": "ice",
    "flame-plate": "fire",      "splash-plate": "water",    "zap-plate": "electric",
    "meadow-plate": "grass",    "icicle-plate": "ice",      "fist-plate": "fighting",
    "toxic-plate": "poison",    "earth-plate": "ground",    "sky-plate": "flying",
    "mind-plate": "psychic",    "insect-plate": "bug",      "stone-plate": "rock",
    "spooky-plate": "ghost",    "draco-plate": "dragon",    "dread-plate": "dark",
    "iron-plate": "steel",      "pixie-plate": "fairy",
}

# Items that multiply a specific stat.
# Keys match the stat keys used throughout the calc (atk/def/spa/spd/spe/hp).
_ITEM_STAT_MULT: dict[str, dict[str, float]] = {
    "choice-scarf":   {"spe": 1.5},
    "choice-band":    {"atk": 1.5},
    "choice-specs":   {"spa": 1.5},
    "assault-vest":   {"spd": 1.5},
    "eviolite":       {"def": 1.5, "spd": 1.5},
    "light-ball":     {"atk": 2.0, "spa": 2.0},   # Pikachu
    "thick-club":     {"atk": 2.0},                # Cubone / Marowak
    "deep-sea-tooth": {"spa": 2.0},                # Clamperl
    "deep-sea-scale": {"spd": 2.0},                # Clamperl
}

_NATURE_STAT_SHORT = {"attack": "atk", "defense": "def", "special_attack": "spa",
                      "special_defense": "spd", "speed": "spe"}

STAT_SPREAD_LABELS = [
    ("hp", N_("HP")),
    ("atk", N_("Atk")),
    ("def", N_("Def")),
    ("spa", N_("SpA")),
    ("spd", N_("SpD")),
    ("spe", N_("Spe")),
]

# En Pokémon Champions las estadísticas se entrenan con Puntos de Esfuerzo
# (PE), de 0 a 32 por estadística; cada PE equivale a 8 EVs del sistema
# clásico (máx. 256 EVs), y los IVs son siempre 31.
PE_TO_EV = 8
MAX_PE = 32
# Presupuesto total de Puntos de Esfuerzo por Pokémon en Champions (todos los
# sets reales de competitive_sets suman exactamente 66).
MAX_PE_TOTAL = 66

SEARCH_FILTERS = [
    ("min_hp", "p.hp"),
    ("min_attack", "p.attack"),
    ("min_defense", "p.defense"),
    ("min_special_attack", "p.special_attack"),
    ("min_special_defense", "p.special_defense"),
    ("min_speed", "p.speed"),
]

CATEGORIES = {
    "pokemon": ("pokemon", "pokemon_detail"),
    "move": ("moves", "move_detail"),
    "ability": ("abilities", "ability_detail"),
    "type": ("types", "type_detail"),
    "item": ("items", None),
}


# Solo se listan movimientos que algún pokémon aprende (excluye Z-moves,
# shadow-*, etc.); las fichas directas /move/<name> siguen funcionando.
_LEARNABLE_MOVE_SQL = "EXISTS (SELECT 1 FROM pokemon_moves pm WHERE pm.move_id = m.id)"


def current_lang_is_es():
    return i18n.current_lang() == "es"


def _item_label(item):
    """Nombre visible de un objeto; si falta display_name, deriva del slug."""
    return item["display_name"] or item["name"].replace("-", " ").title()


def get_db():
    if "db" not in g:
        g.db = db.get_connection()
        user_db.attach(g.db)  # my_teams, saved_calculations... (ver user_db.py)
    return g.db


@app.teardown_appcontext
def close_db(_exception=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


# Fuentes de datos mostradas en el pie de página.
DATA_SOURCES = [
    ("PokeAPI", "https://pokeapi.co/"),
    ("Pokémon Showdown", "https://pokemonshowdown.com/"),
    ("Smogon stats", "https://www.smogon.com/stats/"),
    ("metavgc.com", "https://metavgc.com/"),
    ("Victory Road", "https://victoryroad.pro/"),
]

SITE_NAME = "Pokémon Champions Wiki"
DEFAULT_DESCRIPTION = N_(
    "Competitive reference for Pokémon Champions (VGC doubles): Pokédex, moves, "
    "damage calculator, meta teams, Smogon usage stats and regulation history."
)


def _page_meta(conn):
    """Descripción e imagen para <meta>/Open Graph de las páginas de detalle,
    deducidas del endpoint (así las plantillas de detalle no tienen que
    tocarse). Devuelve {} si no hay nada específico."""
    ep, args = request.endpoint, request.view_args or {}
    name = (args.get("name") or "").lower().replace(" ", "-")
    try:
        if ep == "pokemon_detail":
            p = conn.execute("SELECT id, name, sprite_url FROM pokemon WHERE name = ?", (name,)).fetchone()
            if p:
                types = "/".join(t.capitalize() for t in _pokemon_types(conn, p["id"]))
                label = gamenames.label("pokemon", p["name"])
                return {"description": tr("%(label)s (%(types)s) in Pokémon Champions: base stats, abilities, "
                                          "learnset, competitive sets and usage.", label=label, types=types),
                        "image": p["sprite_url"], "title": f"{label} - {SITE_NAME}"}
        elif ep == "move_detail":
            m = conn.execute("SELECT name, short_effect FROM moves WHERE name = ?", (name,)).fetchone()
            if m:
                label = gamenames.label("move", m["name"])
                return {"description": tr("%(label)s in Pokémon Champions: ", label=label) + (m["short_effect"] or tr("power, accuracy, "
                        "PP and the Pokémon that learn it.")), "title": f"{label} - {SITE_NAME}"}
        elif ep == "ability_detail":
            a = conn.execute("SELECT name, short_effect FROM abilities WHERE name = ?", (name,)).fetchone()
            if a:
                label = gamenames.label("ability", a["name"])
                return {"description": tr("%(label)s in Pokémon Champions: ", label=label) + (a["short_effect"] or tr("effect and "
                        "Pokémon that can have it.")), "title": f"{label} - {SITE_NAME}"}
        elif ep == "team_detail":
            t = conn.execute("SELECT title FROM teams WHERE id = ?", (args.get("team_id"),)).fetchone()
            if t:
                return {"description": tr("Pokémon Champions team: %(title)s. Six sets, speed order and coverage analysis.",
                                          title=_clean_team_title(t["title"]))}
    except Exception:
        pass
    return {}


@app.context_processor
def inject_globals():
    ctx = {"categories": CATEGORIES, "site_name": SITE_NAME, "data_sources": DATA_SOURCES,
           "data_updated": None, "page_meta": {}, "canonical_url": request.base_url}
    try:
        conn = get_db()
        ctx["data_updated"] = db.get_meta(conn, "last_update")
        ctx["page_meta"] = _page_meta(conn)
    except Exception:
        pass  # una página de error no debe fallar por la BD
    ctx["page_meta"].setdefault("description", tr(DEFAULT_DESCRIPTION))
    return ctx


def _find_one(conn, table, name):
    """Busca por nombre exacto y, si no hay, por coincidencia parcial.

    Devuelve (row, matches): row es la fila exacta/única encontrada (o None),
    matches es la lista de coincidencias parciales cuando hay varias.
    """
    name = name.lower().replace(" ", "-")
    row = conn.execute(f"SELECT * FROM {table} WHERE name = ?", (name,)).fetchone()
    if row:
        return row, []
    # Nombre en español (o inglés con otra grafía) exacto: "lanzallamas".
    slug = gamenames.resolve(table, name)
    if slug:
        row = conn.execute(f"SELECT * FROM {table} WHERE name = ?", (slug,)).fetchone()
        if row:
            return row, []
    matches = conn.execute(
        f"SELECT * FROM {table} WHERE name LIKE ? ORDER BY name LIMIT 25", (f"%{name}%",)
    ).fetchall()
    if not matches:  # parcial en español ("lanzall"), sin tildes
        slugs = gamenames.search(table, name)
        if slugs:
            matches = conn.execute(
                f"SELECT * FROM {table} WHERE name IN ({','.join('?' * len(slugs))}) ORDER BY name", slugs
            ).fetchall()
    if len(matches) == 1:
        return matches[0], []
    return None, matches


def _format_method(method, level):
    label = tr(METHOD_LABELS.get(method, method.replace("-", " ").capitalize()))
    if method == "level-up" and level:
        return f"{label} {level}"
    return label


def _stat_color(pct):
    """Rojo para valores bajos, verde para valores altos."""
    hue = max(0, min(120, pct * 1.2))
    return f"hsl({hue:.0f}, 65%, 45%)"


def _slugify(name):
    return name.lower().replace(".", "").replace("'", "").replace(" ", "-")


app.jinja_env.filters["slugify"] = lambda text: _slugify(text or "")


def _as_options(value):
    """None | str | list[str] -> list[str]."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _format_spread(values, default):
    """Formatea un diccionario de EVs/IVs omitiendo los valores por defecto."""
    if not isinstance(values, dict):
        values = {}
    parts = []
    for key, label in STAT_SPREAD_LABELS:
        value = values.get(key, default)
        if value != default:
            parts.append(f"{value} {tr(label)}")
    return " / ".join(parts)


def _build_spread_variants(natures, evs_raw, ivs_raw):
    """Combina naturaleza/EVs/IVs en una o varias variantes de spread.

    pkmn/smogon a veces da varias naturalezas alternativas, cada una con su
    propio reparto de EVs/IVs (listas paralelas); otras veces un único
    reparto vale para todas las naturalezas alternativas.
    """
    count = len(natures) if natures else 1
    if isinstance(evs_raw, list):
        count = max(count, len(evs_raw))
    if isinstance(ivs_raw, list):
        count = max(count, len(ivs_raw))

    evs_list = evs_raw if isinstance(evs_raw, list) else [evs_raw] * count
    ivs_list = ivs_raw if isinstance(ivs_raw, list) else [ivs_raw] * count

    variants = []
    for i in range(count):
        nature = natures[i] if i < len(natures) else (natures[0] if natures else None)
        evs_text = _format_spread(evs_list[i] if i < len(evs_list) else None, 0)
        ivs_text = _format_spread(ivs_list[i] if i < len(ivs_list) else None, 31)
        variants.append({"nature": nature, "evs": evs_text, "ivs": ivs_text})
    return variants


def _source_item_label(name):
    """Nombre de objeto tal como viene de una fuente ('Choice Scarf') -> nombre
    en el idioma activo (español de PokeAPI si existe). Distinto de
    `_item_label(row)`, que da el nombre inglés de una fila de `items`."""
    return gamenames.label("item", _normalize_item(name), en=name) if name else name


def _nature_label(name):
    return gamenames.label("nature", name.lower(), en=name.capitalize()) if name else name


def _ability_label(name):
    return gamenames.label("ability", _normalize_ability(name), en=name) if name else name


def _set_summary_label(item_options, nature_label, evs_text):
    """Resumen legible de un set: objeto, naturaleza y reparto de EVs, p.ej.
    'Dragoninite — Adamant (2 PS / 32 Atq / 32 Vel)', en el idioma activo."""
    parts = []
    if item_options:
        parts.append(" / ".join(_source_item_label(i) for i in item_options))
    nature_evs = _nature_label(nature_label) if nature_label else ""
    if evs_text:
        nature_evs = f"{nature_evs} ({evs_text})" if nature_evs else f"({evs_text})"
    if nature_evs:
        parts.append(nature_evs)
    return " — ".join(parts) if parts else "Set"


def _mega_ability_name(conn, pokemon_id):
    """Habilidad en combate de una forma Mega (display "Tough Claws"), o None.

    Los sets guardan la habilidad de la forma base (es la que se elige al
    montar el equipo); al megaevolucionar cambia a la propia de la Mega. Si el
    pokémon no es Mega o no tiene habilidades en la BD, devuelve None."""
    p = conn.execute("SELECT name FROM pokemon WHERE id = ?", (pokemon_id,)).fetchone()
    if p is None or "-mega" not in p["name"]:
        return None
    row = conn.execute(
        """SELECT a.name FROM pokemon_abilities pa
           JOIN abilities a ON a.id = pa.ability_id
           WHERE pa.pokemon_id = ? ORDER BY pa.is_hidden, pa.slot LIMIT 1""",
        (pokemon_id,),
    ).fetchone()
    return row["name"].replace("-", " ").title() if row else None


def _build_set(row, set_name_override=None, team_ids=None, mega_ability=None):
    moves = [
        [{"name": opt, "slug": _slugify(opt)} for opt in _as_options(slot)]
        for slot in json.loads(row["moves"])
    ]
    abilities = [
        {"name": opt, "slug": _slugify(opt)}
        for opt in _as_options(json.loads(row["ability"]))
    ]
    base_ability = None
    if mega_ability:
        mega_slug = _slugify(mega_ability)
        # Nota solo si la habilidad guardada (la de antes de megaevolucionar)
        # es distinta de la de la Mega; si coincide sería redundante.
        if any(a["slug"] != mega_slug for a in abilities):
            base_ability = " / ".join(a["name"] for a in abilities)
        abilities = [{"name": mega_ability, "slug": mega_slug}]
    variants = _build_spread_variants(
        _as_options(json.loads(row["nature"])),
        json.loads(row["evs"]),
        json.loads(row["ivs"]),
    )
    if team_ids is None:
        team_ids = [row["team_id"]] if row["team_id"] is not None else []
    return {
        "format_label": tr(VGC_FORMAT_LABELS.get(row["format"], row["format"])),
        "set_name": set_name_override or row["set_name"],
        "item_options": _as_options(json.loads(row["item"])),
        "abilities": abilities,
        "base_ability": base_ability,
        "teratypes": _as_options(json.loads(row["teratypes"])),
        "variants": variants,
        "moves": moves,
        "team_ids": team_ids,
    }


def _to_pe(values):
    """Reparto -> Puntos de Esfuerzo (0-32). Los sets importados de un paste
    guardan EVs crudos (hasta 252); si algún valor supera MAX_PE se asume que
    son EVs y se convierten."""
    if not isinstance(values, dict):
        return {}
    clean = {k: int(v) for k, v in values.items() if isinstance(v, (int, float)) and v}
    if any(v > MAX_PE for v in clean.values()):
        clean = {k: _ev_to_pe(v) for k, v in clean.items()}
    return {k: v for k, v in clean.items() if v}


def _set_export_fields(row):
    """Primera opción de cada campo de un set de BD (fila de competitive_sets
    o user_sets) en el formato de `showdown_paste.format_set`."""
    def load(key):
        try:
            return json.loads(row[key]) if row[key] else None
        except (TypeError, ValueError):
            return None

    evs = load("evs")
    if isinstance(evs, list):
        evs = evs[0] if evs else {}
    first = lambda v: (_as_options(v) or [""])[0]
    return {
        "item": first(load("item")),
        "ability": first(load("ability")),
        "nature": first(load("nature")),
        "pe": _to_pe(evs),
        "moves": [first(slot) for slot in (load("moves") or []) if first(slot)],
        "tera": first(load("teratypes")) or None,
    }


def _set_calc_url(pokemon_slug, fields, side="atk"):
    """Enlace a /calculadora con el set cargado en un lado (atk|def), con los
    parámetros documentados: <side>=<slug>, <side>_item/_ability/_nature,
    <side>_pe_<stat> y <side>_move1..4. Aquí se usa el slug completo (las
    Megas se calculan como Mega, a diferencia del export a Showdown).
    Delega en `calc_url` (global de Jinja) para que solo haya un formato."""
    return calc_url({**fields, "pokemon": pokemon_slug}, side)


def _attach_export(built, pokemon_slug, row=None, fields=None):
    """Añade a un set de `_build_set` su paste de Showdown y su enlace a la
    calculadora (`paste`, `calc_url`). Devuelve el mismo dict."""
    fields = fields or _set_export_fields(row)
    built["paste"] = showdown_paste.format_set(pokemon_slug, **fields)
    built["calc_url"] = _set_calc_url(pokemon_slug, fields)
    return built


def _sets_for_pokemon(conn, pokemon_id):
    """Sets de un pokémon: los de pokedex.db más los manuales de user.db
    (`user_sets`, que se presentan con format='user' como siempre)."""
    return conn.execute(
        """SELECT id, pokemon_id, format, set_name, ability, item, nature, teratypes,
                  evs, ivs, moves, team_id FROM main.competitive_sets WHERE pokemon_id = ?
           UNION ALL
           SELECT id, pokemon_id, 'user', set_name, ability, item, nature, teratypes,
                  evs, ivs, moves, NULL FROM user_sets WHERE pokemon_id = ?
           ORDER BY format ASC, set_name""",
        (pokemon_id, pokemon_id),
    ).fetchall()


def _load_competitive_sets(conn, pokemon_id):
    # Orden ascendente: "champions" precede a "championsvgc2026" alfabéticamente,
    # así los sets de Pokémon Champions se muestran antes que los de respaldo.
    rows = _sets_for_pokemon(conn, pokemon_id)
    mega_ability = _mega_ability_name(conn, pokemon_id)
    slug_row = conn.execute("SELECT name FROM pokemon WHERE id = ?", (pokemon_id,)).fetchone()
    slug = slug_row["name"] if slug_row else ""

    # Los sets de "champions" vienen de equipos de torneo individuales y se
    # repiten mucho (el mismo build aparece en decenas de equipos). Se
    # agrupan por contenido (ignorando el orden de EVs/IVs/movimientos) y se
    # muestran ordenados por popularidad con un contador de equipos, junto
    # con los ids de los equipos donde aparece (para enlazar a /equipos).
    grouped = {}
    grouped_order = []
    other_rows = []
    for row in rows:
        if row["format"] != "champions":
            other_rows.append(row)
            continue
        key = (
            row["item"], row["ability"], row["nature"], row["teratypes"],
            tuple(sorted(json.loads(row["evs"]).items())),
            tuple(sorted(json.loads(row["ivs"]).items())),
            tuple(sorted(json.loads(row["moves"]))),
        )
        if key not in grouped:
            grouped[key] = {"row": row, "count": 0, "team_ids": []}
            grouped_order.append(key)
        grouped[key]["count"] += 1
        if row["team_id"] is not None:
            grouped[key]["team_ids"].append(row["team_id"])

    grouped_order.sort(key=lambda key: -grouped[key]["count"])

    sets = []
    for key in grouped_order:
        entry = grouped[key]
        built = _build_set(entry["row"], team_ids=entry["team_ids"], mega_ability=mega_ability)
        _attach_export(built, slug, entry["row"])
        variant = built["variants"][0] if built["variants"] else {"nature": None, "evs": ""}
        built["set_name"] = _set_summary_label(built["item_options"], variant["nature"], variant["evs"])
        sets.append(built)
    for row in other_rows:
        sets.append(_attach_export(_build_set(row, mega_ability=mega_ability), slug, row))
    return sets


def _clean_team_title(title: str) -> str:
    import html as _html, re as _re
    title = _html.unescape(title)
    title = _re.sub(r"^[A-Za-z0-9_.]+'\s*[sS]?\s+", "", title)
    title = _re.sub(r"\s+[A-Z0-9]{6,12}$", "", title)
    return title.strip()


_REG_MA_KEYWORDS = ["M-A", "M/A", " MA ", "REG MA", "PJCS", "INDIANAPOLIS", "NAIC 2026", "INDY", "TURIN", "VR JUNE"]
_REG_MB_KEYWORDS = ["M-B", "REG MB", "REG M-B"]
_REG_MC_KEYWORDS = ["M-C", "REG MC", "REG M-C"]
_REG_MD_KEYWORDS = ["M-D", "REG MD", "REG M-D"]

# Regulación vigente a día de hoy: los equipos sin etiqueta explícita en el
# título vienen de colecciones de metavgc.com que solo muestran el meta
# actual, así que es una mejor suposición por defecto que la heurística de
# pokémon/objetos de M-B (pensada para datos de Community sin fecha).
_CURRENT_REGULATION = "M-D"

_MB_POKEMON = frozenset({
    "annihilape", "appletun", "beartic", "blaziken", "blaziken-mega",
    "chesnaught-mega", "dragalge", "dragalge-mega", "drampa-mega", "eelektross-mega",
    "gholdengo", "grimmsnarl", "krookodile", "malamar-mega", "mawile-mega",
    "metagross-mega", "mudsdale", "ninetales", "overqwil", "pyroar-mega",
    "quaquaval", "raichu-alola", "raichu-mega-x", "raichu-mega-y",
    "sceptile", "sceptile-mega", "scrafty", "staraptor", "staraptor-mega",
    "stunfisk", "swampert", "swampert-mega", "umbreon", "victreebel-mega", "vileplume",
})

_MB_ITEMS = frozenset({
    "Big Root", "Blazikenite", "Chesnaughtite", "Damp Rock", "Dragalgite",
    "Drampanite", "Eelektrossite", "Expert Belt", "Life Orb", "Light Clay",
    "Malamarite", "Mawilite", "Metagrossite", "Pyroarite", "Raichunite X",
    "Raichunite Y", "Sceptilite", "Scraftinite", "Shell Bell", "Staraptite",
    "Swampertite", "Victreebelite", "Wacan Berry", "Wide Lens", "Wise Glasses",
})


def _detect_regulation(title: str) -> str:
    t = title.upper()
    if any(k in t for k in _REG_MD_KEYWORDS):
        return "M-D"
    if any(k in t for k in _REG_MC_KEYWORDS):
        return "M-C"
    if any(k in t for k in _REG_MB_KEYWORDS):
        return "M-B"
    if any(k in t for k in _REG_MA_KEYWORDS):
        return "M-A"
    return ""


def _team_source(source_url: str) -> str:
    if "metavgc" in source_url:
        return "metavgc"
    if "victoryroad" in source_url:
        return "victoryroad"
    return "Community"


def _load_teams(conn, team_ids=None, reg_filter=None, src_filter=None, search=None):
    """Carga equipos completos (con sus 6 pokémon) desde la tabla `teams`.

    reg_filter: 'M-A', 'M-B', 'M-C', 'M-D', or None (all)
    src_filter: 'metavgc', 'victoryroad', 'Community', or None (all)
    search: substring (case-insensitive) buscado en el título ya limpio
        (jugador, torneo...), or None
    Metavgc teams appear first, then Victory Road, then Community Excel.
    """
    query = """SELECT t.id AS team_id, t.title, t.format, t.source_url, t.team_code,
                      t.placement, t.tournament,
                      p.name AS pokemon_name, p.sprite_url, cs.item
               FROM teams t
               JOIN competitive_sets cs ON cs.team_id = t.id
               JOIN pokemon p ON p.id = cs.pokemon_id"""
    where, params = [], []
    if team_ids is not None:
        if not team_ids:
            return []
        placeholders = ",".join("?" * len(team_ids))
        where.append(f"t.id IN ({placeholders})")
        params = list(team_ids)
    if src_filter == "metavgc":
        where.append("t.source_url LIKE '%metavgc%'")
    elif src_filter == "victoryroad":
        where.append("t.source_url LIKE '%victoryroad%'")
    elif src_filter == "Community":
        where.append("t.source_url NOT LIKE '%metavgc%' AND t.source_url NOT LIKE '%victoryroad%'")
    if where:
        query += " WHERE " + " AND ".join(where)
    query += """ ORDER BY CASE WHEN t.source_url LIKE '%metavgc%' THEN 0
                          WHEN t.source_url LIKE '%victoryroad%' THEN 1
                          ELSE 2 END,
                          t.id, cs.id"""
    rows = conn.execute(query, params).fetchall()

    teams = {}
    order = []
    for row in rows:
        tid = row["team_id"]
        if tid not in teams:
            source_url = row["source_url"] or ""
            clean = _clean_team_title(row["title"])
            reg = _detect_regulation(clean)
            teams[tid] = {
                "id": tid,
                "title": clean,
                "regulation": reg,
                "source": _team_source(source_url),
                "team_code": row["team_code"],
                "placement": row["placement"],
                "tournament": row["tournament"],
                "members": [],
                "_pokes": set(),
                "_items": set(),
            }
            order.append(tid)
        if tid in teams:
            teams[tid]["members"].append(
                {"name": row["pokemon_name"], "sprite_url": row["sprite_url"]}
            )
            teams[tid]["_pokes"].add(row["pokemon_name"])
            if row["item"]:
                teams[tid]["_items"].add(row["item"])

    result = []
    for tid in order:
        t = teams[tid]
        if not t["regulation"]:
            if t["source"] != "metavgc" and (t["_pokes"] & _MB_POKEMON or t["_items"] & _MB_ITEMS):
                # Community: dato importado a mano sin fecha fiable; la
                # huella de pokémon/objetos de M-B es la única pista que hay.
                t["regulation"] = "M-B"
            else:
                # metavgc.com solo lista colecciones del meta vigente, así
                # que un equipo sin etiqueta explícita es de la regulación
                # actual, no de la era M-B.
                t["regulation"] = _CURRENT_REGULATION
        del t["_pokes"]
        del t["_items"]
        if reg_filter and t["regulation"] != reg_filter:
            continue
        if search and search not in t["title"].lower():
            continue
        result.append(t)
    return result


def _pokemon_types(conn, pokemon_id):
    rows = conn.execute(
        """SELECT t.name FROM pokemon_types pt JOIN types t ON t.id = pt.type_id
           WHERE pt.pokemon_id = ? ORDER BY pt.slot""",
        (pokemon_id,),
    ).fetchall()
    return [row["name"] for row in rows]


def _type_effectiveness(conn, attacking_type_name, defending_type_names):
    """Multiplicador combinado de `attacking_type_name` contra uno o varios
    tipos defensivos, usando la tabla `type_effectiveness` (una fila ausente
    significa multiplicador 1.0)."""
    atk_row = conn.execute("SELECT id FROM types WHERE name = ?", (attacking_type_name,)).fetchone()
    if atk_row is None:
        return 1.0
    multiplier = 1.0
    for name in defending_type_names:
        def_row = conn.execute("SELECT id FROM types WHERE name = ?", (name,)).fetchone()
        if def_row is None:
            continue
        eff_row = conn.execute(
            "SELECT multiplier FROM type_effectiveness WHERE attacking_type_id = ? AND defending_type_id = ?",
            (atk_row["id"], def_row["id"]),
        ).fetchone()
        multiplier *= eff_row["multiplier"] if eff_row else 1.0
    return multiplier


def _effectiveness_label(multiplier):
    if multiplier == 0:
        return tr("No effect (immune)")
    if multiplier < 1:
        return tr("Resisted (x%(m)s)", m=f"{multiplier:g}")
    if multiplier > 1:
        return tr("Super effective (x%(m)s)", m=f"{multiplier:g}")
    return tr("Normal (x1)")


def _int_arg(args, key, default, lo, hi):
    raw = args.get(key, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(lo, min(hi, value))


def _normalize_spread(values, default):
    """dict parcial (hp/atk/def/spa/spd/spe) -> dict completo con `default`
    para las claves ausentes."""
    if not isinstance(values, dict):
        values = {}
    return {key: values.get(key, default) for key, _ in STAT_SPREAD_LABELS}


def _parse_spread(args, prefix, default, hi):
    """Lee del query string un reparto de EVs/IVs con campos
    `<prefix>_hp`, `<prefix>_atk`, etc."""
    return {key: _int_arg(args, f"{prefix}_{key}", default, 0, hi) for key, _ in STAT_SPREAD_LABELS}


def _pe_spread_to_evs(pe_values):
    """dict de Puntos de Esfuerzo (0-32) -> dict de EVs (0-256) para
    `damage_calc`."""
    return {key: value * PE_TO_EV for key, value in pe_values.items()}


def _ev_to_pe(ev):
    """EVs (0-256) -> Puntos de Esfuerzo (0-32), redondeando al más cercano."""
    return max(0, min(MAX_PE, round(ev / PE_TO_EV)))


def _move_usage_for_pokemon(conn, pokemon_id):
    """% de aparición de cada movimiento en los sets con detalle real (equipos
    de torneo "champions" + estadísticas de uso "championsvgc2026") del
    pokémon. Se excluye "replica" (sin movimientos, solo código de equipo) y
    "user" (sets guardados a mano) porque no aportan datos reales de uso.
    Devuelve lista [{"move": slug, "pct": float}] ordenada desc."""
    rows = conn.execute(
        "SELECT moves FROM competitive_sets WHERE pokemon_id=? AND format IN ('champions', 'championsvgc2026')",
        (pokemon_id,),
    ).fetchall()
    total = len(rows)
    if not total:
        return []
    counts: dict = {}
    for row in rows:
        seen: set = set()
        for slot in json.loads(row["moves"]):
            # Algunos sets de "championsvgc2026" listan varias alternativas
            # por ranura (p.ej. ["Draco Meteor", "Flamethrower"]); todas son
            # opciones reales del set y cuentan para el uso.
            options = slot if isinstance(slot, list) else [slot]
            for mv in options:
                if not mv:
                    continue
                key = mv.lower().strip().replace(" ", "-")
                if key not in seen:
                    counts[key] = counts.get(key, 0) + 1
                    seen.add(key)
    return sorted(
        [{"move": mv, "pct": round(cnt / total * 100, 1)} for mv, cnt in counts.items()],
        key=lambda x: -x["pct"],
    )


def _triplet_usage_for_pokemon(conn, pokemon_id):
    """% de aparición de cada cuarteta (ability, item, nature, PE spread) en
    los sets con detalle real ("champions" + "championsvgc2026").
    Devuelve lista de dicts ordenada desc, ignorando los ataques."""
    rows = conn.execute(
        "SELECT ability, item, nature, evs FROM competitive_sets WHERE pokemon_id=? AND format IN ('champions', 'championsvgc2026')",
        (pokemon_id,),
    ).fetchall()
    total = len(rows)
    if not total:
        return []
    counts: dict = {}
    for row in rows:
        ab_raw = json.loads(row["ability"]) if row["ability"] else ""
        ability = (ab_raw[0] if isinstance(ab_raw, list) else ab_raw or "").strip()
        item_raw = json.loads(row["item"])
        item_disp = (item_raw[0] if isinstance(item_raw, list) else item_raw) or ""
        nat_raw = json.loads(row["nature"])
        nature = ((nat_raw[0] if isinstance(nat_raw, list) else nat_raw) or "hardy").lower()
        evs_raw = json.loads(row["evs"])
        evs = evs_raw[0] if isinstance(evs_raw, list) else evs_raw
        evs_key = tuple(sorted((k, v) for k, v in (evs or {}).items() if v))
        key = (ability, item_disp, nature, evs_key)
        counts[key] = counts.get(key, 0) + 1
    result = []
    for (ability, item_disp, nature, evs_tuple), cnt in sorted(counts.items(), key=lambda x: -x[1]):
        evs_dict = dict(evs_tuple)
        pct = round(cnt / total * 100, 1)
        spread_text = _format_spread(_normalize_spread(evs_dict, 0), 0)
        parts = [_ability_label(ability) or "—", _source_item_label(item_disp) or "—", _nature_label(nature)]
        if spread_text:
            parts.append(spread_text)
        label = f"{' · '.join(parts)} ({pct}%)"
        result.append({
            "ability": ability,
            "item": _normalize_item(item_disp),
            "item_display": item_disp,
            "nature": nature,
            "evs": _normalize_spread(evs_dict, 0),
            "pct": pct,
            "label": label,
        })
    return result


def _field_usage_for_pokemon(conn, pokemon_id):
    """% de aparición individual de ability, nature e item en los sets con
    detalle real ("champions" + "championsvgc2026")."""
    rows = conn.execute(
        "SELECT ability, nature, item FROM competitive_sets WHERE pokemon_id=? AND format IN ('champions', 'championsvgc2026')",
        (pokemon_id,),
    ).fetchall()
    total = len(rows)
    if not total:
        return {"ability": [], "nature": [], "item": []}
    ab_counts: dict = {}
    nat_counts: dict = {}
    item_counts: dict = {}
    for row in rows:
        ab_raw = json.loads(row["ability"]) if row["ability"] else ""
        ab = (ab_raw[0] if isinstance(ab_raw, list) else ab_raw or "").strip()
        if ab:
            ab_counts[ab] = ab_counts.get(ab, 0) + 1
        nat_raw = json.loads(row["nature"])
        nat = ((nat_raw[0] if isinstance(nat_raw, list) else nat_raw) or "hardy").lower()
        nat_counts[nat] = nat_counts.get(nat, 0) + 1
        item_raw = json.loads(row["item"])
        item_disp = (item_raw[0] if isinstance(item_raw, list) else item_raw) or ""
        if item_disp:
            item_counts[item_disp] = item_counts.get(item_disp, 0) + 1

    def _pct_list(counts):
        return sorted(
            [{"name": k, "pct": round(v / total * 100, 1)} for k, v in counts.items()],
            key=lambda x: -x["pct"],
        )

    return {
        "ability": _pct_list(ab_counts),
        "nature": _pct_list(nat_counts),
        "item": _pct_list(item_counts),
    }


def _set_options_for_pokemon(conn, pokemon_id):
    """Sets competitivos de un pokémon resumidos para la calculadora de daño:
    naturaleza, EVs/IVs y los 4 movimientos (la primera opción de cada
    ranura). Los sets "champions" idénticos se agrupan por popularidad, igual
    que en la ficha del pokémon."""
    rows = _sets_for_pokemon(conn, pokemon_id)
    # Una Mega usa en combate su propia habilidad, no la de la forma base.
    mega_ability = _mega_ability_name(conn, pokemon_id)

    def _parse(row):
        item_options = _as_options(json.loads(row["item"]))
        nature = _as_options(json.loads(row["nature"]))
        nature = nature[0].lower() if nature else "hardy"
        evs_raw = json.loads(row["evs"])
        evs_raw = evs_raw[0] if isinstance(evs_raw, list) else evs_raw
        moves = []
        for slot in json.loads(row["moves"]):
            slot_options = _as_options(slot)
            if slot_options:
                moves.append(slot_options[0])
        ability_opts = _as_options(json.loads(row["ability"])) if row["ability"] else []
        ability = mega_ability or (ability_opts[0] if ability_opts else "")
        return {
            "item_options": item_options,
            "item": _normalize_item(item_options[0]) if item_options else "",
            "nature": nature,
            "evs": _normalize_spread(evs_raw, 0),
            "moves": moves,
            "ability": ability,
        }

    grouped = {}
    grouped_order = []
    user_options = []
    other_options = []
    for row in rows:
        parsed = _parse(row)
        if row["format"] == "champions":
            key = (
                parsed["ability"],
                tuple(parsed["item_options"]),
                parsed["nature"],
                tuple(sorted(parsed["evs"].items())),
                tuple(parsed["moves"]),
            )
            if key not in grouped:
                grouped[key] = {"parsed": parsed, "count": 0}
                grouped_order.append(key)
            grouped[key]["count"] += 1
        elif row["format"] == "user":
            parsed["label"] = f"{row['set_name']} ({tr(VGC_FORMAT_LABELS['user'])})"
            user_options.append(parsed)
        else:
            parsed["label"] = f"{row['set_name']} ({tr(VGC_FORMAT_LABELS.get(row['format'], row['format']))})"
            other_options.append(parsed)

    grouped_order.sort(key=lambda k: -grouped[k]["count"])
    champions_options = []
    for key in grouped_order:
        entry = grouped[key]
        parsed = entry["parsed"]
        summary = _set_summary_label(
            parsed["item_options"], parsed["nature"].capitalize(), _format_spread(parsed["evs"], 0)
        )
        ability_prefix = f"{_ability_label(parsed['ability'])} · " if parsed.get("ability") else ""
        parsed["label"] = f"{ability_prefix}{summary} ({tr(VGC_FORMAT_LABELS['champions'])})"
        champions_options.append(parsed)

    # Los sets de torneo ("champions") y las muestras de Smogon
    # ("championsvgc2026") ya vienen en PE (0-32); solo los sets propios de
    # /sets-input guardan los EVs crudos del paste (0-252).
    for parsed in user_options:
        parsed["evs"] = {key: _ev_to_pe(value) for key, value in parsed["evs"].items()}

    # User sets siempre aparecen primero; el resto limitado a 8 en total.
    champ_slots = max(0, 8 - len(user_options))
    return (user_options + champions_options[:champ_slots] + other_options)[: 8 + len(user_options)]


def _run_speed_comparator(conn, args):
    """Calcula la velocidad final de hasta 6 pokémon (EVs/IVs/naturaleza/
    nivel/etapa, Choice Scarf y Tailwind) y los ordena de mayor a menor
    velocidad (de menor a mayor si hay Trick Room)."""
    tailwind_side = args.get("tailwind", "").strip()
    trick_room = args.get("trick_room") == "1"

    rows = []
    for i in range(1, 7):
        name = args.get(f"p{i}_name", "").strip()
        if not name:
            continue
        pokemon, _ = _find_one(conn, "pokemon", name)
        if pokemon is None:
            continue

        level = _int_arg(args, f"p{i}_level", 50, 1, 100)
        ev_spe = _int_arg(args, f"p{i}_pe_spe", 0, 0, MAX_PE) * PE_TO_EV
        iv_spe = 31
        nature = args.get(f"p{i}_nature", "hardy").strip().lower()
        stage = _int_arg(args, f"p{i}_stage", 0, -6, 6)
        scarf = args.get(f"p{i}_scarf") == "1"
        side = args.get(f"p{i}_side", "").strip()

        base = damage_calc.calc_stat(
            pokemon["speed"], ev_spe, iv_spe, level, damage_calc.nature_modifier(nature, "speed")
        )
        speed = damage_calc.apply_stage(base, stage)
        if scarf:
            speed = int(speed * 1.5)
        if tailwind_side and side == tailwind_side:
            speed = int(speed * 2)

        rows.append({"pokemon": pokemon, "speed": speed, "side": side, "scarf": scarf})

    rows.sort(key=lambda r: r["speed"], reverse=not trick_room)
    return rows


def _run_matchup_checker(conn, args):
    """Compara los tipos de "tu pokémon" con hasta 6 rivales (vista previa de
    equipo): para cada rival, la efectividad de tus tipos atacando y de los
    suyos defendiendo.

    Devuelve (result, errors): si no se ha indicado "tu pokémon" todavía,
    result es None y errors está vacío (formulario sin completar).
    """
    mine_name = args.get("mine", "").strip()
    if not mine_name:
        return None, []

    mine, _ = _find_one(conn, "pokemon", mine_name)
    if mine is None:
        return None, [f"Pokémon «{mine_name}» not found."]

    mine_types = _pokemon_types(conn, mine["id"])

    def _entries(attacker_types, defender_types, favorable_above_one):
        entries = []
        for t in attacker_types:
            mult = _type_effectiveness(conn, t, defender_types)
            if favorable_above_one:
                badge = "bg-success" if mult > 1 else ("bg-secondary" if mult == 1 else "bg-danger")
            else:
                badge = "bg-danger" if mult > 1 else ("bg-secondary" if mult == 1 else "bg-success")
            entries.append({"type": t, "multiplier": mult, "label": _effectiveness_label(mult), "badge_class": badge})
        return entries

    rivals = []
    errors = []
    for i in range(1, 7):
        name = args.get(f"rival{i}", "").strip()
        if not name:
            continue
        rival, _ = _find_one(conn, "pokemon", name)
        if rival is None:
            errors.append(tr("Pokémon «%(name)s» not found.", name=name))
            continue
        rival_types = _pokemon_types(conn, rival["id"])
        rivals.append({
            "pokemon": rival,
            "types": rival_types,
            "attacking": _entries(mine_types, rival_types, True),
            "defending": _entries(rival_types, mine_types, False),
        })

    return {"mine": mine, "mine_types": mine_types, "rivals": rivals}, errors


def _empty_team_slot():
    return {
        "pokemon_name": "",
        "item": "",
        "ability": "",
        "nature": "hardy",
        "level": 50,
        "evs": _normalize_spread(None, 0),
        "moves": ["", "", "", ""],
    }


def _team_form_prefill(form=None, team=None):
    """Datos para precargar `mi_equipo_form.html`: nombre del equipo y hasta
    6 "slots" (uno por miembro), a partir de un formulario enviado (tras un
    error de validación) o de un equipo cargado con `_load_my_team`. Sin
    ninguno de los dos, devuelve slots vacíos."""
    if form is not None:
        slots = []
        for i in range(1, 7):
            slot = _empty_team_slot()
            slot["pokemon_name"] = form.get(f"p{i}_name", "").strip()
            slot["item"] = form.get(f"p{i}_item", "").strip()
            slot["ability"] = form.get(f"p{i}_ability", "").strip()
            slot["nature"] = form.get(f"p{i}_nature", "hardy").strip().lower()
            slot["level"] = _int_arg(form, f"p{i}_level", 50, 1, 100)
            slot["evs"] = _parse_spread(form, f"p{i}_pe", 0, MAX_PE)
            slot["moves"] = [form.get(f"p{i}_move{j}", "").strip() for j in range(1, 5)]
            slots.append(slot)
        return {"name": form.get("name", "").strip(), "slots": slots}

    if team is not None:
        slots = []
        for member in team["members"]:
            slot = _empty_team_slot()
            slot["pokemon_name"] = member["pokemon"]["name"]
            slot["item"] = member["item"]
            slot["ability"] = member["ability"]
            slot["nature"] = member["nature"]
            slot["level"] = member["level"]
            slot["evs"] = dict(member["evs"])
            moves = list(member["moves"]) + [""] * 4
            slot["moves"] = moves[:4]
            slots.append(slot)
        while len(slots) < 6:
            slots.append(_empty_team_slot())
        return {"name": team["name"], "slots": slots}

    return {"name": "", "slots": [_empty_team_slot() for _ in range(6)]}


_EV_STAT_MAP = {
    "hp": "hp", "atk": "atk", "def": "def",
    "spa": "spa", "spd": "spd", "spe": "spe",
    "spatk": "spa", "spdef": "spd", "speed": "spe",
    "attack": "atk", "defense": "def",
}

# Default form variants for ambiguous Pokémon names in pokepaste exports
_POKEPASTE_FORM_DEFAULTS = {
    # Pokepaste usa nombre de forma que no coincide con el slug Champions
    "maushold-four":         "maushold",
    "sinistcha-masterpiece": "sinistcha",
    "vivillon-fancy":        "vivillon",
    "vivillon-pokeball":     "vivillon",
    "vivillon-elegant":      "vivillon",
    # Formas de género/variante remapeadas al slug base durante el cleanup
    "basculegion-male":      "basculegion",
    "basculegion-m":         "basculegion",
    "maushold-family-of-four": "maushold",
    "palafin-hero":          "palafin",
    "mimikyu-disguised":     "mimikyu",
    "meowstic-male":         "meowstic",
    "meowstic-m":            "meowstic",
    "pyroar-male":           "pyroar",
    "morpeko-full-belly":    "morpeko",
    "gourgeist-small":       "gourgeist",
}


def _find_pokemon_for_paste(conn, paste_name):
    """Resuelve un nombre de especie de pokepaste a una fila de la tabla pokemon.
    Devuelve la fila o None."""
    slug = _slugify(paste_name)
    slug = _POKEPASTE_FORM_DEFAULTS.get(slug, slug)
    row = conn.execute("SELECT * FROM pokemon WHERE name = ?", (slug,)).fetchone()
    if row:
        return row
    matches = conn.execute(
        "SELECT * FROM pokemon WHERE name LIKE ? ORDER BY name LIMIT 10", (f"%{slug}%",)
    ).fetchall()
    if len(matches) == 1:
        return matches[0]
    prefix = [m for m in matches if m["name"].startswith(slug)]
    if len(prefix) == 1:
        return prefix[0]
    return None


def _parse_pokepaste(text):
    """Parsea un export de Showdown/Pokepaste. Devuelve lista de dicts con
    name, item, ability, level, evs, ivs, nature, moves."""
    members = []
    for block in re.split(r'\n\s*\n', text.strip()):
        block = block.strip()
        if not block:
            continue
        parsed = _parse_paste_block(block)
        if parsed:
            members.append(parsed)
    return members


def _parse_paste_block(block):
    lines = [l.rstrip() for l in block.splitlines() if l.strip()]
    if not lines:
        return None

    # Línea 1: species (y opcionalmente item)
    first = lines[0]
    item = ""
    if " @ " in first:
        species_part, item = first.rsplit(" @ ", 1)
        item = item.strip()
    else:
        species_part = first

    # Manejar "Nickname (Species)", "Species (M/F)" y "Nickname (Species) (F)"
    paren = re.search(r'\(([^)]+)\)\s*$', species_part.strip())
    if paren:
        inner = paren.group(1).strip()
        if inner in ("M", "F", "♂", "♀"):
            remaining = species_part[: paren.start()].strip()
            # "Nickname (Species) (F)" → extraer Species del segundo paren
            paren2 = re.search(r'\(([^)]+)\)\s*$', remaining)
            if paren2 and paren2.group(1).strip() not in ("M", "F", "♂", "♀"):
                name = paren2.group(1).strip()
            else:
                name = remaining
        else:
            name = inner  # el nombre de especie está en paréntesis
    else:
        name = species_part.strip()

    ability, level, nature = "", 50, "hardy"
    evs: dict = {}
    ivs: dict = {}
    moves: list = []

    for line in lines[1:]:
        line = line.strip()
        low = line.lower()
        if low.startswith("ability:"):
            ability = line[8:].strip()
        elif low.startswith("level:"):
            try:
                level = int(line[6:].strip())
            except ValueError:
                level = 50
        elif low.startswith("evs:"):
            for part in line[4:].split("/"):
                m = re.match(r'(\d+)\s+(.+)', part.strip())
                if m:
                    key = _EV_STAT_MAP.get(m.group(2).strip().lower(), m.group(2).strip().lower())
                    evs[key] = int(m.group(1))
        elif low.startswith("ivs:"):
            for part in line[4:].split("/"):
                m = re.match(r'(\d+)\s+(.+)', part.strip())
                if m:
                    key = _EV_STAT_MAP.get(m.group(2).strip().lower(), m.group(2).strip().lower())
                    ivs[key] = int(m.group(1))
        elif low.endswith(" nature"):
            nature = line[: line.lower().rfind(" nature")].strip().lower()
        elif line.startswith("- "):
            moves.append(line[2:].strip())

    return {
        "name": name,
        "item": item,
        "ability": ability,
        "level": level,
        "evs": evs,
        "ivs": ivs,
        "nature": nature,
        "moves": moves[:4],
    } if name else None


def _parse_team_form(conn, form):
    """Valida un formulario de "Mi equipo" enviado por POST.

    Devuelve (name, members, errors): `members` es una lista de hasta 6
    dicts listos para `_save_team_members` (uno por ranura con pokémon), y
    `errors` contiene los mensajes de validación.
    """
    name = form.get("name", "").strip() or "Mi equipo"
    members = []
    errors = []
    for i in range(1, 7):
        pokemon_name = form.get(f"p{i}_name", "").strip()
        if not pokemon_name:
            continue
        pokemon, _ = _find_one(conn, "pokemon", pokemon_name)
        if pokemon is None:
            errors.append(tr("Pokémon «%(name)s» not found (slot %(slot)s).", name=pokemon_name, slot=i))
            continue
        moves = [form.get(f"p{i}_move{j}", "").strip() for j in range(1, 5)]
        members.append({
            "slot": i,
            "pokemon_id": pokemon["id"],
            "item": form.get(f"p{i}_item", "").strip(),
            "ability": form.get(f"p{i}_ability", "").strip(),
            "nature": form.get(f"p{i}_nature", "hardy").strip().lower(),
            "level": _int_arg(form, f"p{i}_level", 50, 1, 100),
            "evs": _parse_spread(form, f"p{i}_pe", 0, MAX_PE),
            "ivs": {},
            "moves": [m for m in moves if m],
        })

    if not members:
        errors.append(tr("Add at least one Pokémon to the team."))

    return name, members, errors


def _save_team_members(conn, team_id, members):
    """Reemplaza los miembros de `team_id` por `members` (ver
    `_parse_team_form`)."""
    conn.execute("DELETE FROM my_team_members WHERE team_id = ?", (team_id,))
    for member in members:
        conn.execute(
            """INSERT INTO my_team_members
               (team_id, slot, pokemon_id, item, ability, nature, level, evs, ivs, moves)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                team_id,
                member["slot"],
                member["pokemon_id"],
                member["item"],
                member["ability"],
                member["nature"],
                member["level"],
                json.dumps(member["evs"]),
                json.dumps(member["ivs"]),
                json.dumps(member["moves"]),
            ),
        )
    conn.commit()


def _load_my_teams(conn):
    """Lista de equipos guardados con los sprites de sus miembros, para
    `/mis-equipos`."""
    teams = conn.execute("SELECT id, name, created_at FROM my_teams ORDER BY id DESC").fetchall()
    result = []
    for team in teams:
        members = conn.execute(
            """SELECT p.name, p.sprite_url FROM my_team_members m
               JOIN pokemon p ON p.id = m.pokemon_id
               WHERE m.team_id = ? ORDER BY m.slot""",
            (team["id"],),
        ).fetchall()
        result.append({
            "id": team["id"],
            "name": team["name"],
            "created_at": team["created_at"],
            "members": members,
        })
    return result


def _load_my_team(conn, team_id):
    """Carga un equipo guardado con sus miembros, cada uno con su pokémon,
    EVs/IVs normalizados y un dict `set` listo para `_competitive_set.html`.
    Devuelve None si no existe."""
    team = conn.execute("SELECT * FROM my_teams WHERE id = ?", (team_id,)).fetchone()
    if team is None:
        return None

    rows = conn.execute(
        "SELECT * FROM my_team_members WHERE team_id = ? ORDER BY slot", (team_id,)
    ).fetchall()

    members = []
    export_members = []
    for row in rows:
        pokemon = conn.execute("SELECT * FROM pokemon WHERE id = ?", (row["pokemon_id"],)).fetchone()
        evs = _normalize_spread(json.loads(row["evs"]), 0)
        ivs = _normalize_spread(json.loads(row["ivs"]), 31)
        moves = json.loads(row["moves"])
        fields = {"item": row["item"] or "", "ability": row["ability"] or "",
                  "nature": row["nature"] or "", "pe": _to_pe(evs),
                  "moves": [m for m in moves if m], "tera": None}
        export_members.append({"species": pokemon["name"], "level": row["level"], **fields})
        members.append({
            "id": row["id"],
            "slot": row["slot"],
            "pokemon": pokemon,
            "item": row["item"] or "",
            "ability": row["ability"] or "",
            "nature": row["nature"],
            "level": row["level"],
            "evs": evs,
            "ivs": ivs,
            "moves": moves,
            "set": {
                "item_options": [row["item"]] if row["item"] else [],
                "abilities": [{"name": row["ability"], "slug": _slugify(row["ability"])}] if row["ability"] else [],
                "teratypes": [],
                "variants": [{
                    "nature": row["nature"].capitalize(),
                    "evs": _format_spread(evs, 0),
                    "ivs": _format_spread(ivs, 31),
                }],
                "moves": [[{"name": m, "slug": _slugify(m)}] for m in moves],
                "paste": showdown_paste.format_set(pokemon["name"], level=row["level"], **fields),
                "calc_url": _set_calc_url(pokemon["name"], fields),
            },
        })

    return {
        "id": team["id"],
        "name": team["name"],
        "created_at": team["created_at"],
        "notes": team["notes"] if "notes" in team.keys() else "",
        "lead_notes": team["lead_notes"] if "lead_notes" in team.keys() else "",
        "members": members,
        "paste": showdown_paste.format_team(export_members),
    }


def _team_speed_order(conn, members, trick_room=False):
    """Ordena los miembros de un equipo por velocidad final (EVs/IVs/
    naturaleza/nivel), de mayor a menor (de menor a mayor con Trick Room)."""
    rows = []
    for member in members:
        speed = damage_calc.calc_stat(
            member["pokemon"]["speed"],
            member["evs"]["spe"] * PE_TO_EV,
            member["ivs"]["spe"],
            member["level"],
            damage_calc.nature_modifier(member["nature"], "speed"),
        )
        rows.append({"member": member, "speed": speed})
    rows.sort(key=lambda r: r["speed"], reverse=not trick_room)
    return rows


def _team_coverage(conn, members):
    """Cobertura ofensiva y debilidades defensivas compartidas del equipo
    frente a cada uno de los 18 tipos.

    - `best_offense`: mejor multiplicador que logra algún miembro atacando
      con uno de sus propios tipos (STAB) contra ese tipo.
    - `weak_count`: número de miembros débiles (multiplicador > 1) frente a
      ataques de ese tipo.
    """
    types = [row["name"] for row in conn.execute("SELECT name FROM types ORDER BY name")]
    member_types = [_pokemon_types(conn, member["pokemon"]["id"]) for member in members]

    coverage = []
    for type_name in types:
        best_offense = 0
        weak_count = 0
        for types_for_member in member_types:
            for own_type in types_for_member:
                best_offense = max(best_offense, _type_effectiveness(conn, own_type, [type_name]))
            if _type_effectiveness(conn, type_name, types_for_member) > 1:
                weak_count += 1

        if best_offense > 1:
            offense_badge = "bg-success"
        elif best_offense == 1:
            offense_badge = "bg-secondary"
        else:
            offense_badge = "bg-danger"

        if weak_count >= 2:
            weak_badge = "bg-danger"
        elif weak_count == 1:
            weak_badge = "bg-warning"
        else:
            weak_badge = ""

        coverage.append({
            "type": type_name,
            "best_offense": best_offense,
            "offense_label": _effectiveness_label(best_offense),
            "offense_badge": offense_badge,
            "weak_count": weak_count,
            "weak_badge": weak_badge,
        })
    return coverage


# ── Análisis de estrategia ────────────────────────────────────────────────────

_TR_MOVES    = {"trick-room"}
_TW_MOVES    = {"tailwind"}
_REDIR_MOVES = {"follow-me", "rage-powder"}
_FAKEOUT     = {"fake-out"}
_WEATHER_ABILITIES = {
    "drought": "sun", "drizzle": "rain",
    "sand-stream": "sand", "snow-warning": "hail",
}
_WEATHER_MOVES_MAP = {
    "sunny-day": "sun", "rain-dance": "rain", "sandstorm": "sand", "hail": "hail",
}
_WEATHER_ABUSER_MOVES = {
    "sun":  {"solar-beam", "solar-blade", "weather-ball"},
    "rain": {"thunder", "hurricane", "weather-ball"},
    "sand": {"weather-ball"},
    "hail": {"blizzard", "weather-ball"},
}
_STRATEGY_BADGE_CLASS = {
    "Trick Room": "bg-primary",
    "Tailwind":   "bg-info text-dark",
    "Sun":        "bg-warning text-dark",
    "Rain":       "bg-primary",
    "Sand":       "bg-secondary",
    "Hail":       "bg-light text-dark border",
}
_WEATHER_LABEL = {"sun": "Sun", "rain": "Rain", "sand": "Sand", "hail": "Hail"}  # claves de _STRATEGY_BADGE_CLASS
_WEATHER_TEXT = {"sun": N_("Sun"), "rain": N_("Rain"), "sand": N_("Sand"), "hail": N_("Hail")}
_SYNERGY_BADGE = {
    "trick_room":  ("bg-primary",          N_("Trick Room")),
    "tailwind":    ("bg-info text-dark",    N_("Tailwind")),
    "weather":     ("bg-warning text-dark", N_("Weather")),
    "redirection": ("bg-success",           N_("Redirection")),
    "type_cover":  ("bg-secondary",         N_("Coverage")),
}
_SLOW_NATURES = {n for n, (up, down) in damage_calc.NATURES.items() if down == "speed"}
_FAST_NATURES = {n for n, (up, down) in damage_calc.NATURES.items() if up == "speed"}


def _analyze_team_strategy(conn, members):
    """Detecta estrategia, sinergias, roles y genera un resumen textual del equipo."""
    # Precarga la matriz de efectividad de tipos para evitar N consultas
    type_ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM types")}
    eff_matrix = {
        (r["attacking_type_id"], r["defending_type_id"]): r["multiplier"]
        for r in conn.execute(
            "SELECT attacking_type_id, defending_type_id, multiplier FROM type_effectiveness"
        )
    }

    # Precarga clase de daño de cada movimiento
    move_dc = {
        r["name"]: r["damage_class"]
        for r in conn.execute("SELECT name, damage_class FROM moves")
    }

    def eff(atk, def_types):
        atk_id = type_ids.get(atk)
        if not atk_id:
            return 1.0
        mult = 1.0
        for d in def_types:
            def_id = type_ids.get(d)
            if def_id:
                mult *= eff_matrix.get((atk_id, def_id), 1.0)
        return mult

    def compute_display_roles(e):
        """Devuelve lista de (label, badge_class) para mostrar el rol del miembro."""
        display = []
        evs = e["evs"]
        nat_up = damage_calc.NATURES.get(e["nature"], (None, None))[0]
        slug_moves = e["slug_moves"]

        # Roles de control/soporte
        if "trick_room_setter" in e["roles"]:
            display.append((tr("TR Setter"), "bg-primary"))
        if "tailwind_setter" in e["roles"]:
            display.append((tr("Tailwind"), "bg-info text-dark"))
        if "redirector" in e["roles"]:
            display.append((tr("Redirector"), "bg-success"))
        if "fake_out_user" in e["roles"]:
            display.append((tr("Fake Out"), "bg-success"))
        if "weather_setter" in e["roles"] and not (
            "trick_room_setter" in e["roles"] or "tailwind_setter" in e["roles"]
        ):
            display.append((tr("Weather"), "bg-warning text-dark"))

        # Offensive type: moves first, EVs/nature as tiebreaker
        phys = sum(1 for mv in slug_moves if move_dc.get(mv) == "physical")
        spec = sum(1 for mv in slug_moves if move_dc.get(mv) == "special")
        atk_ev = evs.get("atk", 0)
        spa_ev = evs.get("spa", 0)

        if phys + spec >= 2:
            if phys >= 2 and spec >= 2:
                atk_type = "mixed"
            elif phys > spec:
                atk_type = "physical"
            else:
                atk_type = "special"
        elif phys == 1 and spec == 1:
            atk_type = "physical" if (atk_ev >= spa_ev or nat_up == "attack") else "special"
        elif phys == 1:
            atk_type = "physical" if (atk_ev >= 64 or nat_up == "attack") else None
        elif spec == 1:
            atk_type = "special" if (spa_ev >= 64 or nat_up == "special_attack") else None
        else:
            if atk_ev >= 64 or nat_up == "attack":
                atk_type = "physical"
            elif spa_ev >= 64 or nat_up == "special_attack":
                atk_type = "special"
            else:
                atk_type = None

        # Tank vs attacker based on dominant EV investment
        main_off_ev = max(atk_ev, spa_ev)
        max_def_ev  = max(evs.get("hp", 0), evs.get("def", 0), evs.get("spd", 0))
        if main_off_ev >= 128:
            is_bulky = False
        elif max_def_ev >= 128:
            is_bulky = True
        else:
            is_bulky = max_def_ev >= main_off_ev

        if atk_type:
            role_prefix = tr("Tank") if is_bulky else tr("Attacker")
            type_word = {"physical": tr("physical"), "special": tr("special"), "mixed": tr("mixed")}[atk_type]
            badge = "bg-secondary" if is_bulky else "bg-danger"
            display.append((tr("%(role)s %(type)s", role=role_prefix, type=type_word), badge))
        elif not display:
            display.append((tr("Support"), "bg-secondary"))

        return display

    # Enriquecer cada miembro con slug_moves, ability_slug y tipos
    enriched = []
    for m in members:
        moves = m.get("moves") or []
        slug_moves = {_slugify(mv) for mv in moves if mv}
        enriched.append({
            **m,
            "slug_moves":   slug_moves,
            "ability_slug": _slugify(m.get("ability") or ""),
            "types":        _pokemon_types(conn, m["pokemon"]["id"]),
        })

    # Detectar clima (habilidad primero, luego movimiento)
    weather, weather_setter_name = "none", ""
    for e in enriched:
        w = _WEATHER_ABILITIES.get(e["ability_slug"])
        if not w:
            for mv_slug, wt in _WEATHER_MOVES_MAP.items():
                if mv_slug in e["slug_moves"]:
                    w = wt
                    break
        if w:
            weather, weather_setter_name = w, e["pokemon"]["name"]
            break

    # Asignar roles
    for e in enriched:
        roles = set()
        if _TR_MOVES & e["slug_moves"]:
            roles.add("trick_room_setter")
        if _TW_MOVES & e["slug_moves"]:
            roles.add("tailwind_setter")
        if _REDIR_MOVES & e["slug_moves"]:
            roles.add("redirector")
        if _FAKEOUT & e["slug_moves"]:
            roles.add("fake_out_user")
        if _WEATHER_ABILITIES.get(e["ability_slug"]) or any(
            mv in e["slug_moves"] for mv in _WEATHER_MOVES_MAP
        ):
            roles.add("weather_setter")
        if e["nature"] in _SLOW_NATURES or e["pokemon"]["speed"] < 60:
            roles.add("tr_attacker")
        if e["nature"] in _FAST_NATURES and e["pokemon"]["speed"] >= 80:
            roles.add("fast_attacker")
        if weather != "none" and (e["slug_moves"] & _WEATHER_ABUSER_MOVES.get(weather, set())):
            roles.add("weather_abuser")
        e["roles"] = roles

    # Calcular roles de visualización por miembro (requiere roles ya asignados)
    member_roles = [
        {
            "name":          e["pokemon"]["name"],
            "sprite":        e["pokemon"]["sprite_url"],
            "display_roles": compute_display_roles(e),
        }
        for e in enriched
    ]

    has_tr = any("trick_room_setter" in e["roles"] for e in enriched)
    has_tw = any("tailwind_setter" in e["roles"] for e in enriched)
    speed_control = "dual" if (has_tr and has_tw) else ("trick_room" if has_tr else ("tailwind" if has_tw else "none"))

    # Badges de estrategia
    strategies = []
    if has_tr:
        strategies.append((tr("Trick Room"), _STRATEGY_BADGE_CLASS["Trick Room"]))
    if has_tw:
        strategies.append((tr("Tailwind"), _STRATEGY_BADGE_CLASS["Tailwind"]))
    if weather != "none":
        lbl = _WEATHER_LABEL[weather]
        strategies.append((tr(lbl), _STRATEGY_BADGE_CLASS[lbl]))

    # Construir sinergias (máx 5)
    synergies = []
    seen = set()

    def add_syn(a, b, stype, desc):
        key = (a["pokemon"]["id"], b["pokemon"]["id"], stype)
        if key in seen or len(synergies) >= 5:
            return
        seen.add(key)
        badge_class, label = _SYNERGY_BADGE[stype]
        synergies.append({
            "a_name":    a["pokemon"]["name"],
            "a_sprite":  a["pokemon"]["sprite_url"],
            "b_name":    b["pokemon"]["name"],
            "b_sprite":  b["pokemon"]["sprite_url"],
            "badge_class": badge_class,
            "label":     tr(label),
            "desc":      desc,
        })

    for e in enriched:
        if "trick_room_setter" in e["roles"]:
            for o in enriched:
                if o is e or "trick_room_setter" in o["roles"]:
                    continue
                if "tr_attacker" in o["roles"]:
                    reason = tr("speed-reducing nature") if o["nature"] in _SLOW_NATURES else tr("low base speed")
                    add_syn(e, o, "trick_room",
                            tr("%(setter)s sets up Trick Room favouring %(attacker)s (%(reason)s)",
                               setter=gamenames.label("pokemon", e["pokemon"]["name"]), attacker=gamenames.label("pokemon", o["pokemon"]["name"]), reason=reason))

    for e in enriched:
        if "tailwind_setter" in e["roles"]:
            for o in enriched:
                if o is e:
                    continue
                if "fast_attacker" in o["roles"]:
                    add_syn(e, o, "tailwind",
                            tr("%(setter)s sets up Tailwind boosting the speed of %(ally)s",
                               setter=gamenames.label("pokemon", e["pokemon"]["name"]), ally=gamenames.label("pokemon", o["pokemon"]["name"])))

    for e in enriched:
        if "weather_setter" in e["roles"]:
            for o in enriched:
                if o is e:
                    continue
                if "weather_abuser" in o["roles"]:
                    abuser_moves = sorted(
                        o["slug_moves"] & _WEATHER_ABUSER_MOVES.get(weather, set())
                    )
                    moves_txt = ", ".join(gamenames.label("move", m) for m in abuser_moves)
                    add_syn(e, o, "weather",
                            tr("%(setter)s activates weather boosting %(ally)s's %(moves)s",
                               setter=gamenames.label("pokemon", e["pokemon"]["name"]), ally=gamenames.label("pokemon", o["pokemon"]["name"]), moves=moves_txt))

    for e in enriched:
        if "redirector" in e["roles"]:
            targets = [o for o in enriched if o is not e and
                       ("fast_attacker" in o["roles"] or o["evs"].get("spa", 0) >= 128)]
            for o in (targets or [o for o in enriched if o is not e])[:2]:
                add_syn(e, o, "redirection",
                        tr("%(setter)s redirects attacks to protect %(ally)s",
                           setter=gamenames.label("pokemon", e["pokemon"]["name"]), ally=gamenames.label("pokemon", o["pokemon"]["name"])))

    # Cobertura de tipos (rellena huecos hasta 5)
    if len(synergies) < 5:
        all_types = list(type_ids.keys())
        for i, a in enumerate(enriched):
            for b in enriched[i + 1:]:
                if len(synergies) >= 5:
                    break
                b_weak = [t for t in all_types if eff(t, b["types"]) >= 2]
                covered = [t for t in b_weak if eff(t, a["types"]) < 1]
                if len(covered) >= 2:
                    add_syn(a, b, "type_cover",
                            tr("%(a)s resists the %(types)s types that threaten %(b)s",
                               a=gamenames.label("pokemon", a["pokemon"]["name"]), types=', '.join(gamenames.label("type", c) for c in covered[:3]), b=gamenames.label("pokemon", b["pokemon"]["name"])))
            if len(synergies) >= 5:
                break

    # Texto de resumen
    tr_setters = [e["pokemon"]["name"] for e in enriched if "trick_room_setter" in e["roles"]]
    tw_setters = [e["pokemon"]["name"] for e in enriched if "tailwind_setter" in e["roles"]]
    redirectors = [e["pokemon"]["name"] for e in enriched if "redirector" in e["roles"]]
    parts = []

    if speed_control == "dual":
        parts.append(tr(
            "Team with dual speed control: %(tr_setters)s can set up Trick Room to favour slower attackers, "
            "while %(tw_setters)s offers Tailwind as a fast alternative.",
            tr_setters=tr(" and ").join(gamenames.label("pokemon", c) for c in tr_setters), tw_setters=tr(" and ").join(gamenames.label("pokemon", c) for c in tw_setters)))
    elif speed_control == "trick_room":
        parts.append(tr(
            "Trick Room team with %(setters)s as setter. Under Trick Room, slower Pokémon move first, "
            "giving an advantage to the team's powerful attackers.", setters=tr(" and ").join(gamenames.label("pokemon", c) for c in tr_setters)))
    elif speed_control == "tailwind":
        parts.append(tr(
            "Tailwind team with %(setters)s as setter. Tailwind doubles the side's speed for 4 turns, "
            "allowing you to attack before the opponent.", setters=tr(" and ").join(gamenames.label("pokemon", c) for c in tw_setters)))
    else:
        parts.append(tr("The team has no explicit speed control and relies on each Pokémon's base speed."))

    _weather_label_en = {"sun": tr("sun"), "rain": tr("rain"), "sand": tr("sandstorm"), "hail": tr("hail")}
    _weather_generic = {
        "sun":  tr("boosting the team's Fire-type attacks."),
        "rain": tr("boosting the team's Water-type attacks."),
        "sand": tr("dealing passive damage to non-Rock, Steel, or Ground types."),
        "hail": tr("dealing passive damage to the opposing team."),
    }
    if weather != "none" and weather_setter_name:
        # Only mention moves actually present in the team
        abuser_moves_in_team = set()
        for e in enriched:
            if "weather_abuser" in e["roles"]:
                abuser_moves_in_team |= (e["slug_moves"] & _WEATHER_ABUSER_MOVES.get(weather, set()))
        if abuser_moves_in_team:
            moves_txt = ", ".join(
                gamenames.label("move", m) for m in sorted(abuser_moves_in_team)
            )
            parts.append(tr("%(setter)s sets up %(weather)s, powering up moves like %(moves)s on the team.",
                            setter=gamenames.label("pokemon", weather_setter_name),
                            weather=_weather_label_en[weather], moves=moves_txt))
        else:
            parts.append(tr("%(setter)s sets up %(weather)s, %(effect)s",
                            setter=gamenames.label("pokemon", weather_setter_name),
                            weather=_weather_label_en[weather], effect=_weather_generic[weather]))

    if redirectors:
        parts.append(tr("%(redirectors)s can redirect opposing attacks to protect allies at key moments.",
                        redirectors=tr(" and ").join(gamenames.label("pokemon", c) for c in redirectors)))

    return {
        "strategies":   strategies,
        "synergies":    synergies,
        "summary":      " ".join(parts),
        "member_roles": member_roles,
    }


def _analyze_leads(conn, my_members, rival_names):
    """Score every 2-member lead pair from our team against a list of rival Pokémon names.
    Returns (top3_results, rival_pokemon_list)."""
    from itertools import combinations

    rivals = []
    for name in rival_names:
        name = (name or "").strip()
        if not name:
            continue
        poke, _ = _find_one(conn, "pokemon", name)
        if poke:
            types = _pokemon_types(conn, poke["id"])
            rivals.append({"name": poke["name"], "types": types, "sprite_url": poke["sprite_url"]})

    if not rivals or len(my_members) < 2:
        return [], rivals

    type_ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM types")}
    eff_matrix = {
        (r["attacking_type_id"], r["defending_type_id"]): r["multiplier"]
        for r in conn.execute(
            "SELECT attacking_type_id, defending_type_id, multiplier FROM type_effectiveness"
        )
    }

    def type_mult(atk, def_types):
        atk_id = type_ids.get(atk)
        if not atk_id:
            return 1.0
        mult = 1.0
        for d in def_types:
            def_id = type_ids.get(d)
            if def_id:
                mult *= eff_matrix.get((atk_id, def_id), 1.0)
        return mult

    enriched = []
    for m in my_members:
        slug_moves = {_slugify(mv) for mv in (m.get("moves") or []) if mv}
        ability_slug = _slugify(m.get("ability") or "")
        types = _pokemon_types(conn, m["pokemon"]["id"])
        roles = set()
        if _TR_MOVES & slug_moves:    roles.add("trick_room_setter")
        if _TW_MOVES & slug_moves:    roles.add("tailwind_setter")
        if _REDIR_MOVES & slug_moves: roles.add("redirector")
        if _FAKEOUT & slug_moves:     roles.add("fake_out_user")
        if _WEATHER_ABILITIES.get(ability_slug) or any(mv in slug_moves for mv in _WEATHER_MOVES_MAP):
            roles.add("weather_setter")
        enriched.append({**m, "types": types, "slug_moves": slug_moves, "roles": roles})

    results = []
    for a, b in combinations(enriched, 2):
        score = 0.0
        parts = []

        # Offensive coverage: STAB effectiveness against each rival
        se_rivals = []
        for rival in rivals:
            best = 0.0
            for member in (a, b):
                for atk_type in member["types"]:
                    best = max(best, type_mult(atk_type, rival["types"]) * 1.5)
            if best >= 3.0:
                score += 2
                se_rivals.append(gamenames.label("pokemon", rival["name"]))
            elif best >= 1.5:
                score += 0.5
        if se_rivals:
            parts.append(tr("Super-effective coverage vs %(rivals)s", rivals=", ".join(se_rivals)))

        # Defensive safety: penalise if lead members are easily threatened
        threatened = []
        for rival in rivals:
            for member in (a, b):
                for atk_type in rival["types"]:
                    if type_mult(atk_type, member["types"]) >= 2:
                        threatened.append(gamenames.label("pokemon", rival["name"]))
                        score -= 0.5
                        break
        if not threatened:
            parts.append(tr("No type weaknesses exposed"))
        elif len(threatened) >= 3:
            weak_names = list(dict.fromkeys(threatened))
            parts.append(tr("Caution: weak vs %(rivals)s", rivals=", ".join(weak_names[:3])))

        # Strategic role bonuses
        role_labels = []
        for member in (a, b):
            if "fake_out_user" in member["roles"]:
                score += 2; role_labels.append(tr("Fake Out"))
            if "redirector" in member["roles"]:
                score += 1; role_labels.append(tr("Redirection"))
            if "trick_room_setter" in member["roles"]:
                score += 1; role_labels.append(tr("Trick Room"))
            if "tailwind_setter" in member["roles"]:
                score += 1; role_labels.append(tr("Tailwind"))
            if "weather_setter" in member["roles"]:
                score += 1; role_labels.append(tr("Weather"))
        if role_labels:
            parts.append(tr("Strategic roles: %(roles)s", roles=", ".join(dict.fromkeys(role_labels))))

        results.append({
            "a": a, "b": b,
            "score": round(score, 1),
            "reason": ". ".join(parts) if parts else tr("Neutral matchup."),
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:3], rivals


_SPECIES_ITEMS = {
    # item -> (species prefixes that can use it, stat keys it boosts)
    "light-ball":     (("pikachu",), ("atk", "spa")),
    "thick-club":     (("cubone", "marowak"), ("atk",)),
    "deep-sea-tooth": (("clamperl",), ("spa",)),
    "deep-sea-scale": (("clamperl",), ("spd",)),
}


def _item_fits_species(item, name):
    """Light Ball / Thick Club / Clamperl items only work on their species."""
    spec = _SPECIES_ITEMS.get(item)
    return spec is None or (name or "").startswith(spec[0])


# Abilidades que impiden la bajada de Ataque de Intimidación / que la invierten
# (mecánica, igual que `checkIntimidate` de @smogon/calc).
_INTIMIDATE_BLOCKERS = frozenset({
    "clear-body", "white-smoke", "hyper-cutter", "full-metal-body",
    "inner-focus", "own-tempo", "oblivious", "scrappy",
})
_INTIMIDATE_RAISERS = frozenset({"contrary", "defiant", "guard-dog"})

# Movimientos cuya potencia sube con cada golpe (base × nº de golpe). Es una
# regla de mecánica de Showdown (basePowerCallback), no un dato de la tabla.
_ESCALATING_MULTIHIT = frozenset({"triple-axel", "triple-kick"})


def intimidate_stages(stages, ability="", item=""):
    """Etapas tras recibir Intimidación (-1 Atq), respetando lo que la bloquea
    (Clear Amulet y las habilidades de `_INTIMIDATE_BLOCKERS`), lo que la
    invierte (Contrary/Defiant/Guard Dog: +1), Simple (-2) y Competitive
    (+2 At. Esp.). Devuelve un dict nuevo."""
    st = dict(stages)
    if ability in _INTIMIDATE_BLOCKERS or item == "clear-amulet":
        return st
    if ability in _INTIMIDATE_RAISERS:
        st["atk"] = min(6, st["atk"] + 1)
    elif ability == "simple":
        st["atk"] = max(-6, st["atk"] - 2)
    else:
        st["atk"] = max(-6, st["atk"] - 1)
    if ability == "competitive":
        st["spa"] = min(6, st["spa"] + 2)
    return st


def _move_col(move, key):
    try:
        return move[key]
    except (IndexError, KeyError):
        return None


def _multihit_info(move):
    """`moves.multihit` (JSON de Showdown) -> {"min","max","acc"} o None."""
    raw = _move_col(move, "multihit")
    if not raw:
        return None
    try:
        info = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return info if isinstance(info, dict) and info.get("max", 1) > 1 else None


def _resolve_hits(mh, requested, ability):
    """Nº de golpes: el pedido (acotado al rango del movimiento) o el de por
    defecto de @smogon/calc (fijos: ese número; 2-5: 3, o 5 con Skill Link;
    los que tiran precisión por golpe, como Triple Axel: el máximo)."""
    if not mh:
        return 1
    lo, hi = mh["min"], mh["max"]
    if requested:
        return max(lo, min(hi, requested))
    if mh.get("acc") or lo == hi:
        return hi
    return hi if ability == "skill-link" else lo + 1


def _calc_move_damage(conn, move, atk, dfn, field):
    """Pipeline de daño único (orden Gen 9 de Pokémon Showdown) usado por
    `_run_damage_calc` y por `/calculadora/calc`.

    `atk`/`dfn`: dict con name, types, stats (hp/atk/def/spa/spd/spe finales),
    stages, level, ability, item (+ burned e intimidated en el atacante,
    cur_hp en el defensor: sin él se asume vida llena). `field`: weather,
    terrain, spread, crit, hits (nº de golpes pedido), helping_hand, reflect,
    light_screen, aurora_veil, friend_guard (pantallas/friend guard son del
    lado defensor), battery, power_spot, steely_spirit, flower_gift_atk,
    flower_gift_def, ruin_sword/beads/tablets/vessel (Ruin de un tercero).
    Devuelve dict con move_type/type_eff/immune y, si no es inmune: rolls
    (suma de los golpes), hit_rolls (por golpe, primer uso), later_hit_rolls
    (por golpe, usos siguientes: sin Multiscale), hits, multihit, power,
    attack, defense y stab.
    """
    type_row = conn.execute("SELECT name FROM types WHERE id=?", (move["type_id"],)).fetchone()
    move_type = type_row["name"] if type_row else None
    is_phys = move["damage_class"] == "physical"
    slug = move["name"].lower()
    flags = _move_flags(move)
    power = int(_calc_power(move))
    weather = field.get("weather", "")
    terrain = field.get("terrain", "")
    crit = bool(field.get("crit")) or bool(_move_col(move, "will_crit"))
    a_ab, d_ab = atk.get("ability", ""), dfn.get("ability", "")
    a_it, d_it = atk.get("item", ""), dfn.get("item", "")
    sun = weather == "sun"

    # ── Weather Ball: type and power depend on weather ──
    weather_ball = slug == "weather-ball"
    if weather_ball and weather:
        wb_type = {"rain": "water", "sun": "fire", "sand": "rock", "snow": "ice"}.get(weather)
        if wb_type:
            move_type = wb_type
            power = 100

    # ── Type-changing abilities (before STAB / effectiveness) ──
    has_ate = False
    if not weather_ball:
        ate_type = _ATE_ABILITIES.get(a_ab)
        if ate_type and move_type == "normal":
            move_type, has_ate = ate_type, True
        elif a_ab == "liquid-voice" and "sound" in flags:
            move_type = "water"
        elif a_ab == "normalize":
            move_type, has_ate = "normal", True

    # ── Effectiveness / immunities ──
    type_eff = _type_effectiveness(conn, move_type, dfn["types"])
    if move_type in _DEF_TYPE_IMMUNITIES.get(d_ab, set()):
        type_eff = 0.0
    if d_ab == "wonder-guard" and type_eff <= 1.0:
        type_eff = 0.0
    if move_type == "ground" and d_it == "air-balloon":
        type_eff = 0.0
    if type_eff == 0.0:
        return {"immune": True, "move_type": move_type, "type_eff": 0.0}

    # ── Hits / Intimidate / current HP ──
    mh = _multihit_info(move)
    n_hits = _resolve_hits(mh, field.get("hits"), a_ab)
    a_stages = atk["stages"]
    if atk.get("intimidated"):
        a_stages = intimidate_stages(a_stages, a_ab, a_it)
    max_hp = dfn["stats"]["hp"]
    cur_hp = dfn.get("cur_hp")
    full_hp = cur_hp is None or cur_hp >= max_hp

    # ── Base power modifiers (chained, base 4096) ──
    a_grounded = damage_calc.is_grounded(atk["types"], a_ab, a_it)
    d_grounded = damage_calc.is_grounded(dfn["types"], d_ab, d_it)

    def bp_mods_for(bp):
        mods = []
        if slug == "facade" and atk.get("burned"):
            mods.append(8192)
        if slug in ("solar-beam", "solar-blade") and weather and weather != "sun":
            mods.append(2048)
        if field.get("helping_hand"):
            mods.append(6144)
        if a_grounded and (terrain, move_type) in (("electric", "electric"), ("grassy", "grass"), ("psychic", "psychic")):
            mods.append(5325)
        if d_grounded and ((terrain == "misty" and move_type == "dragon")
                           or (terrain == "grassy" and slug in ("earthquake", "bulldoze", "magnitude"))):
            mods.append(2048)
        if ((a_ab == "technician" and bp <= 60)
                or (a_ab == "mega-launcher" and "pulse" in flags)
                or (a_ab == "strong-jaw" and "bite" in flags)
                or (a_ab == "sharpness" and "slicing" in flags)
                or (a_ab == "steely-spirit" and move_type == "steel")):
            mods.append(6144)
        if (a_ab == "tough-claws" and "contact" in flags) \
                or (a_ab == "sheer-force" and _has_secondary(move)) \
                or (a_ab == "punk-rock" and "sound" in flags):
            mods.append(5325)
        if field.get("battery") and not is_phys:       # Ally Battery
            mods.append(5325)
        if field.get("power_spot"):                    # Ally Power Spot
            mods.append(5325)
        if has_ate:
            mods.append(4915)
        if a_ab == "iron-fist" and "punch" in flags:
            mods.append(4915)
        if d_ab == "dry-skin" and move_type == "fire":
            mods.append(5120)
        if _ITEM_TYPE_BOOST.get(a_it) == move_type:
            mods.append(4915)
        elif (a_it == "muscle-band" and is_phys) or (a_it == "wise-glasses" and not is_phys):
            mods.append(4505)
        return mods

    # ── Attack ──
    a_key = "atk" if is_phys else "spa"
    attack = damage_calc.apply_stage(
        atk["stats"][a_key], damage_calc.stage_for(a_stages[a_key], crit, True))
    at_mods = []
    if a_ab == "flower-gift" and (atk.get("name") or "").startswith("cherrim") and sun and is_phys:
        at_mods.append(6144)
    elif a_ab == "gorilla-tactics" and is_phys:
        at_mods.append(6144)
    elif a_ab == "guts" and atk.get("burned") and is_phys:
        at_mods.append(6144)
    elif a_ab == "dragons-maw" and move_type == "dragon":
        at_mods.append(6144)
    elif a_ab == "transistor" and move_type == "electric":
        at_mods.append(5325)
    elif (a_ab in ("huge-power", "pure-power") and is_phys) \
            or (a_ab == "water-bubble" and move_type == "water"):
        at_mods.append(8192)
    if field.get("flower_gift_atk") and a_ab != "flower-gift" and sun and is_phys:
        at_mods.append(6144)                           # ally Flower Gift
    if field.get("steely_spirit") and move_type == "steel":
        at_mods.append(6144)                           # ally Steely Spirit
    if ((d_ab in ("thick-fat",) and move_type in ("fire", "ice"))
            or (d_ab in ("water-bubble", "heatproof") and move_type == "fire")):
        at_mods.append(2048)
    # Ruin del defensor (o de un tercero) debilitan el Ataque/At. Esp. rival.
    if is_phys and a_ab != "tablets-of-ruin" and (d_ab == "tablets-of-ruin" or field.get("ruin_tablets")):
        at_mods.append(3072)
    if not is_phys and a_ab != "vessel-of-ruin" and (d_ab == "vessel-of-ruin" or field.get("ruin_vessel")):
        at_mods.append(3072)
    if _item_fits_species(a_it, atk.get("name")) and a_it in _SPECIES_ITEMS:
        if a_key in _SPECIES_ITEMS[a_it][1]:
            at_mods.append(8192)
    elif (a_it == "choice-band" and is_phys) or (a_it == "choice-specs" and not is_phys):
        at_mods.append(6144)

    # ── Defense ──
    d_key = "def" if is_phys else "spd"
    defense = damage_calc.apply_stage(
        dfn["stats"][d_key], damage_calc.stage_for(dfn["stages"][d_key], crit, False))
    if damage_calc.weather_defense_boost(dfn["types"], weather, move["damage_class"]) != 1.0:
        defense = damage_calc.poke_round(defense, 6144)
    df_mods = []
    if d_ab == "flower-gift" and (dfn.get("name") or "").startswith("cherrim") and sun and not is_phys:
        df_mods.append(6144)
    elif field.get("flower_gift_def") and sun and not is_phys:
        df_mods.append(6144)                           # ally Flower Gift
    # Ruin del atacante (o de un tercero) debilitan la Defensa/Def. Esp.
    if is_phys and d_ab != "sword-of-ruin" and (a_ab == "sword-of-ruin" or field.get("ruin_sword")):
        df_mods.append(3072)
    if not is_phys and d_ab != "beads-of-ruin" and (a_ab == "beads-of-ruin" or field.get("ruin_beads")):
        df_mods.append(3072)
    if (d_it == "eviolite" and _is_nfe(conn, dfn.get("name"))) \
            or (d_it == "assault-vest" and not is_phys):
        df_mods.append(6144)
    elif d_it in _SPECIES_ITEMS and _item_fits_species(d_it, dfn.get("name")) \
            and d_key in _SPECIES_ITEMS[d_it][1]:
        df_mods.append(8192)

    # ── STAB ──
    if move_type in atk["types"]:
        stab_mod = 8192 if a_ab == "adaptability" else 6144
    else:
        stab_mod = 4096

    # ── Final modifiers (screens, abilities, items) ──
    def final_mods_for(multiscale):
        mods = []
        if not crit:
            if field.get("aurora_veil") or (field.get("reflect") and is_phys) \
                    or (field.get("light_screen") and not is_phys):
                mods.append(2732)  # doubles (VGC); 2048 would be singles
        if a_ab == "neuroforce" and type_eff > 1:
            mods.append(5120)
        elif a_ab == "tinted-lens" and type_eff < 1:
            mods.append(8192)
        # Multiscale/Shadow Shield: solo con vida llena y en el primer golpe.
        if multiscale:
            mods.append(2048)
        if (d_ab == "fluffy" and "contact" in flags) or (d_ab == "punk-rock" and "sound" in flags):
            mods.append(2048)
        if d_ab in ("filter", "solid-rock", "prism-armor") and type_eff > 1:
            mods.append(3072)
        if field.get("friend_guard"):
            mods.append(3072)
        if d_ab == "fluffy" and move_type == "fire":
            mods.append(8192)
        if a_it == "expert-belt" and type_eff > 1:
            mods.append(4915)
        elif a_it == "life-orb":
            mods.append(5324)
        return mods

    burn = bool(atk.get("burned")) and is_phys and a_ab != "guts" and slug != "facade"
    spread = bool(field.get("spread")) and _is_spread_move(move)
    weather_mod = damage_calc.weather_damage_mod(move_type, weather)

    def hit_rolls(bp, multiscale=False, child=False):
        return damage_calc.damage_rolls(
            atk["level"], bp, bp_mods_for(bp), attack, at_mods, defense, df_mods,
            spread=spread, weather_mod=weather_mod,
            crit=crit, stab_mod=stab_mod, type_eff=type_eff, burn=burn,
            final_mods=final_mods_for(multiscale), parental_child=child,
        )

    multiscale_on = d_ab in ("multiscale", "shadow-shield") and full_hp
    escalating = slug in _ESCALATING_MULTIHIT
    turn1, later = [], []
    first_bp = att = dfv = None
    for k in range(1, n_hits + 1):
        hit_power = power * k if escalating else power
        ms = multiscale_on and k == 1
        r1, bp, a_val, d_val = hit_rolls(hit_power, ms)
        turn1.append(r1)
        later.append(hit_rolls(hit_power, False)[0] if ms else r1)
        if k == 1:
            first_bp, att, dfv = bp, a_val, d_val
    # Parental Bond: un segundo golpe a 1/4 del daño base (no en movimientos
    # que golpean a varios objetivos ni de golpes múltiples). Como Showdown,
    # es un golpe más con su propia tirada.
    if a_ab == "parental-bond" and not spread and n_hits == 1:
        child = hit_rolls(power, False, child=True)[0]
        turn1.append(child)
        later.append(child)
    return {
        "immune": False, "move_type": move_type, "type_eff": type_eff,
        "rolls": damage_calc.sum_hit_rolls(turn1),
        "hit_rolls": turn1, "later_hit_rolls": later,
        "hits": n_hits, "multihit": mh, "will_crit": bool(_move_col(move, "will_crit")),
        "power": first_bp, "attack": att, "defense": dfv,
        "stab": stab_mod > 4096, "stab_mod": stab_mod,
    }


def _ko_info(calc, dfn, terrain):
    """Texto/probabilidad de KO al estilo Showdown para un resultado de
    `_calc_move_damage` no inmune. Tiene en cuenta la Baya Zidra del defensor
    y su recuperación de fin de turno (Restos, Campo de Hierba, Black Sludge)."""
    max_hp = dfn["stats"]["hp"]
    cur_hp = dfn.get("cur_hp") or max_hp
    d_ab, d_it = dfn.get("ability", ""), dfn.get("item", "")
    recovery, texts = 0, []
    if terrain == "grassy" and damage_calc.is_grounded(dfn["types"], d_ab, d_it):
        recovery += max_hp // 16
        texts.append(tr("Grassy Terrain recovery"))
    if d_it == "leftovers":
        recovery += max_hp // 16
        texts.append(tr("Leftovers recovery"))
    elif d_it == "black-sludge" and "poison" in dfn["types"]:
        recovery += max_hp // 16
        texts.append(tr("Black Sludge recovery"))
    return damage_calc.ko_summary(
        calc["hit_rolls"], calc["later_hit_rolls"], cur_hp, max_hp,
        sitrus=(d_it == "sitrus-berry"), recovery=recovery,
        recovery_texts=texts, multihit=len(calc["hit_rolls"]) > 1)



@app.template_global("calc_url")
def calc_url(set_dict, side="atk"):
    """URL de /calculadora con un set cargado en un lado del cálculo.

    calc_url(set_dict, side="atk") -> "/calculadora?atk=...&atk_item=..."

    `set_dict`: dict con `pokemon` (o `name`; slug de pokemon), y opcionalmente
    `item`, `ability`, `nature`, `moves` (hasta 4), `pe` (puntos de estadística
    0-32 por hp/atk/def/spa/spd/spe; si solo hay `evs`, se convierten) y
    `level`. Sin `pokemon` devuelve la calculadora vacía. `side`: "atk"
    (atacante) o "def" (defensor). Es global de Jinja: {{ calc_url(set, 'def') }}.
    """
    side = "def" if side == "def" else "atk"
    name = set_dict.get("pokemon") or set_dict.get("name") or ""
    if not name:
        return url_for("calculadora")
    params = {side: name}
    for key in ("item", "ability", "nature"):
        if set_dict.get(key):
            params[f"{side}_{key}"] = set_dict[key]
    pe = set_dict.get("pe")
    if pe is None and set_dict.get("evs"):
        pe = _to_pe(set_dict["evs"])
    for stat, value in (pe or {}).items():
        if value:
            params[f"{side}_pe_{stat}"] = value
    for i, move in enumerate((set_dict.get("moves") or [])[:4], 1):
        if move:
            params[f"{side}_move{i}"] = move
    if set_dict.get("level"):
        params[f"{side}_level"] = set_dict["level"]
    return url_for("calculadora", **params)


def _run_damage_calc(conn, args):
    """Resuelve atacante/defensor/movimiento y calcula el rango de daño.

    Devuelve (result, errors): si faltan datos o hay errores de validación,
    result es None y errors contiene los mensajes; si no se ha enviado ningún
    dato todavía, ambos son vacíos (formulario sin completar).
    """
    atk_name = args.get("atk", "").strip()
    def_name = args.get("def", "").strip()
    move_name = args.get("move", "").strip()

    if not (atk_name and def_name and move_name):
        return None, []

    errors = []
    attacker, _ = _find_one(conn, "pokemon", atk_name)
    if attacker is None:
        errors.append(tr("Attacker Pokémon «%(name)s» not found.", name=atk_name))
    defender, _ = _find_one(conn, "pokemon", def_name)
    if defender is None:
        errors.append(tr("Defender Pokémon «%(name)s» not found.", name=def_name))
    move, _ = _find_one(conn, "moves", move_name)
    if move is None:
        errors.append(tr("Move «%(name)s» not found.", name=move_name))

    if errors:
        return None, errors

    if move["damage_class"] == "status" or _calc_power(move) is None:
        errors.append(
            tr("«%(name)s» does not deal direct damage (it is a status move or has variable power).",
               name=gamenames.label("move", move))
        )
        return None, errors

    atk_types = _pokemon_types(conn, attacker["id"])
    def_types = _pokemon_types(conn, defender["id"])
    move_type_row = conn.execute("SELECT name FROM types WHERE id = ?", (move["type_id"],)).fetchone()
    move_type = move_type_row["name"] if move_type_row else None

    atk_level = _int_arg(args, "atk_level", 50, 1, 100)
    def_level = _int_arg(args, "def_level", 50, 1, 100)
    atk_evs = _pe_spread_to_evs(_parse_spread(args, "atk_pe", 0, MAX_PE))
    atk_ivs = _normalize_spread(None, 31)
    def_evs = _pe_spread_to_evs(_parse_spread(args, "def_pe", 0, MAX_PE))
    def_ivs = _normalize_spread(None, 31)
    atk_stage = _int_arg(args, "atk_stage", 0, -6, 6)
    def_stage = _int_arg(args, "def_stage", 0, -6, 6)

    atk_nature = args.get("atk_nature", "hardy").strip().lower()
    def_nature = args.get("def_nature", "hardy").strip().lower()
    weather = args.get("weather", "").strip().lower()
    crit = args.get("crit") == "1"
    spread = args.get("spread") == "1"
    burn = args.get("burn") == "1"

    is_physical = move["damage_class"] == "physical"
    atk_stat_key = "atk" if is_physical else "spa"
    def_stat_key = "def" if is_physical else "spd"

    atk_stats = damage_calc.calc_all_stats(attacker, atk_evs, atk_ivs, atk_nature, atk_level)
    def_stats = damage_calc.calc_all_stats(defender, def_evs, def_ivs, def_nature, def_level)

    hp_stat = def_stats["hp"]

    zero = {k: 0 for k in damage_calc.STAT_COLUMNS}
    calc = _calc_move_damage(
        conn, move,
        {"name": attacker["name"], "types": atk_types, "stats": atk_stats,
         "stages": {**zero, atk_stat_key: atk_stage}, "level": atk_level,
         "ability": "", "item": "", "burned": burn},
        {"name": defender["name"], "types": def_types, "stats": def_stats,
         "stages": {**zero, def_stat_key: def_stage}, "level": def_level,
         "ability": "", "item": ""},
        {"weather": weather, "spread": spread, "crit": crit},
    )
    move_type = calc["move_type"]
    type_eff = calc["type_eff"]
    stab = 1.5 if calc.get("stab") else 1.0
    if calc["immune"]:
        rolls, power, attack_stat, defense_stat = [0] * 16, 0, 0, 0
    else:
        rolls, power = calc["rolls"], calc["power"]
        attack_stat, defense_stat = calc["attack"], calc["defense"]
    dmg_min, dmg_max = min(rolls), max(rolls)

    hits_min = -(-hp_stat // dmg_max) if dmg_max > 0 else None
    hits_max = -(-hp_stat // dmg_min) if dmg_min > 0 else None

    result = {
        "attacker": attacker,
        "defender": defender,
        "move": move,
        "move_type": move_type,
        "power": power,
        "is_physical": is_physical,
        "atk_stat_label": tr("Attack") if is_physical else tr("Sp. Attack"),
        "def_stat_label": tr("Defense") if is_physical else tr("Sp. Defense"),
        "attack_stat": attack_stat,
        "defense_stat": defense_stat,
        "hp_stat": hp_stat,
        "stab": stab,
        "type_eff": type_eff,
        "type_eff_label": _effectiveness_label(type_eff),
        "dmg_min": dmg_min,
        "dmg_max": dmg_max,
        "pct_min": round(dmg_min / hp_stat * 100, 1) if hp_stat else 0,
        "pct_max": round(dmg_max / hp_stat * 100, 1) if hp_stat else 0,
        "hits_min": hits_min,
        "hits_max": hits_max,
    }
    return result, []


@app.route("/favicon.ico")
def favicon():
    return redirect(url_for("static", filename="favicon.svg"))


# --- Páginas meta: portada, regulaciones, robots/sitemap, errores ---------

_WIN_PLACEMENTS = ("1st", "1st place", "1st (SR)", "Champion")


def _parse_json_list(text):
    try:
        return json.loads(text or "[]")
    except ValueError:
        return []


def _localized_item_display(display_name):
    """Nombre de objeto scrapeado ("Assault Vest") -> nombre localizado si el objeto existe."""
    slug = gamenames.resolve("items", display_name)
    return gamenames.label("item", slug, display_name) if slug else display_name


def _regulation_rows(conn):
    """Regulaciones (de la más antigua a la más reciente) con megas/objetos ya
    parseados. Cada mega lleva `slug` si existe en `pokemon`, si no None."""
    out = []
    for r in conn.execute("SELECT * FROM regulations ORDER BY order_index").fetchall():
        megas = []
        for display_name in _parse_json_list(r["new_megas"]):
            slug = _mega_display_to_slug(display_name)
            exists = conn.execute("SELECT 1 FROM pokemon WHERE name = ?", (slug,)).fetchone()
            megas.append({"name": gamenames.label("pokemon", slug, display_name) if exists else display_name,
                          "slug": slug if exists else None})
        out.append({
            "code": r["code"], "date_start": r["date_start"], "date_end": r["date_end"],
            "description": r["description"],
            "pokemon_additions_count": r["pokemon_additions_count"],
            "new_megas": megas, "new_items": [_localized_item_display(i) for i in _parse_json_list(r["new_items"])],
            "tournaments": _parse_json_list(r["tournaments"]),
        })
    return out


def _usage_for_regulations(conn, regs, limit=10):
    """{codigo: {"period": dict|None, "top": [...]}} con el top de uso de Smogon
    de cada regulación; sin datos -> period None y top vacío."""
    out = {}
    for code in regs:
        out[code] = {"period": smogon_stats.latest_period(conn, code),
                     "top": smogon_stats.top_usage(conn, code, limit=limit)}
    return out


def _regulation_changes_by_reg(conn):
    """Cambios de Showdown agrupados por regulación de destino (to_reg):
    {to_reg: {from_reg, moves, items_added, items_removed, learnsets}}."""
    grouped = {}
    for r in conn.execute("SELECT * FROM regulation_changes ORDER BY kind, subject, field"):
        g_ = grouped.setdefault(r["to_reg"], {"from_reg": r["from_reg"], "moves": [],
                                              "items_added": [], "items_removed": [], "learnsets": 0})
        if r["kind"] == "move":
            g_["moves"].append({
                "move": r["subject"], "label": tr(_CHANGE_LABELS.get(r["field"], r["field"])),
                "before": _fmt_change_value(r["field"], r["before"]),
                "after": _fmt_change_value(r["field"], r["after"])})
        elif r["kind"] == "item":
            (g_["items_added"] if r["after"] == "legal" else g_["items_removed"]).append(r["subject"])
        elif r["kind"] == "learnset":
            g_["learnsets"] += 1
    return grouped


@app.route("/")
def index():
    conn = get_db()
    regs = _regulation_rows(conn)
    current = regs[-1] if regs else None
    period = smogon_stats.latest_period(conn)
    top = smogon_stats.top_usage(conn, period["regulation"], limit=10) if period else []

    win_ids = [r["id"] for r in conn.execute(
        "SELECT id FROM teams WHERE placement IN (%s) ORDER BY id DESC LIMIT 6"
        % ",".join("?" * len(_WIN_PLACEMENTS)), _WIN_PLACEMENTS)]
    winners = {t["id"]: t for t in _load_teams(conn, team_ids=win_ids)}
    winners = [winners[i] for i in win_ids if i in winners]

    # Cambios de balance recientes: movimientos del mod Champions (sin los de
    # solo-PP) y cambios entre regulaciones según Showdown.
    balance = []
    for rows in _load_move_changes(conn).values():
        if not all(c["field"] == "pp" for c in rows):
            balance.extend(rows)
    balance.sort(key=lambda c: (c["move"], c["field"]))
    reg_changes = _regulation_changes_by_reg(conn)
    latest_rc = reg_changes.get(current["code"]) if current else None

    return render_template(
        "index.html", current=current, usage_period=period, top=top, winners=winners,
        balance=balance[:6], balance_total=len(balance), latest_rc=latest_rc,
        usage_is_fallback=bool(period and current and period["regulation"] != current["code"]),
    )


@app.route("/regulaciones")
def regulaciones():
    conn = get_db()
    regs = _regulation_rows(conn)
    usage = _usage_for_regulations(conn, [r["code"] for r in regs])
    changes = _regulation_changes_by_reg(conn)
    for r in regs:
        r["usage"] = usage[r["code"]]
        r["changes"] = changes.get(r["code"])
    return render_template("regulaciones.html", regs=regs, current_code=regs[-1]["code"] if regs else None)


@app.route("/robots.txt")
def robots_txt():
    lines = ["User-agent: *", "Disallow: /mis-equipos", "Disallow: /sets-input", "Disallow: /database",
             "Disallow: /login", "Disallow: /api/", "Disallow: /calculadora/",
             f"Sitemap: {request.url_root}sitemap.xml", ""]
    return app.response_class("\n".join(lines), mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap_xml():
    conn = get_db()
    paths = ["/", "/pokedex", "/moves-list", "/objetos", "/equipos", "/velocidad", "/matchups",
             "/history", "/regulaciones", "/calculadora"]
    for table, prefix in (("pokemon", "pokemon"), ("moves", "move"), ("abilities", "ability"),
                          ("types", "type")):
        sql = f"SELECT name FROM {table} m"
        if table == "moves":
            sql += " WHERE " + _LEARNABLE_MOVE_SQL
        paths += [f"/{prefix}/{r['name']}" for r in conn.execute(sql + " ORDER BY name")]
    paths += [f"/equipos/{r['id']}" for r in conn.execute("SELECT id FROM teams ORDER BY id")]
    base = request.url_root.rstrip("/")
    body = "".join(f"<url><loc>{base}{p}</loc></url>\n" for p in paths)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + body + "</urlset>\n")
    return app.response_class(xml, mimetype="application/xml")


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404, title=tr("Page not found"),
                           message=tr("That page does not exist (or the Pokémon fled).")), 404


@app.errorhandler(500)
def server_error(_e):
    return render_template("error.html", code=500, title=tr("Something went wrong"),
                           message=tr("The server hit an unexpected error. Try again in a moment.")), 500


@app.route("/buscar")
def buscar():
    q = request.args.get("q", "").strip()
    categoria = request.args.get("categoria", "pokemon")
    if categoria not in CATEGORIES:
        categoria = "pokemon"
    table, endpoint = CATEGORIES[categoria]

    if categoria == "item":
        return redirect(url_for("objetos", q=q) if q else url_for("objetos"))

    conn = get_db()

    if categoria == "move":
        # Solo movimientos aprendibles (ver _LEARNABLE_MOVE_SQL).
        if not q:
            rows = conn.execute(
                f"SELECT name FROM moves m WHERE {_LEARNABLE_MOVE_SQL} ORDER BY name"
            ).fetchall()
            return render_template(
                "buscar_resultados.html", q="", categoria=categoria,
                matches=rows, endpoint=endpoint,
            )
        nq = q.lower().replace(" ", "-")
        row = conn.execute("SELECT name FROM moves WHERE name = ?", (nq,)).fetchone()
        if row is None and gamenames.resolve("moves", q):  # nombre en español exacto
            row = conn.execute("SELECT name FROM moves WHERE name = ?", (gamenames.resolve("moves", q),)).fetchone()
        if row:
            return redirect(url_for(endpoint, name=row["name"]))
        rows = conn.execute(
            f"SELECT name FROM moves m WHERE name LIKE ? AND {_LEARNABLE_MOVE_SQL} ORDER BY name LIMIT 25",
            (f"%{nq}%",),
        ).fetchall()
        if not rows:  # parcial en español, sin tildes
            es_slugs = gamenames.search("moves", q)
            if es_slugs:
                rows = conn.execute(
                    f"SELECT name FROM moves m WHERE name IN ({','.join('?' * len(es_slugs))}) "
                    f"AND {_LEARNABLE_MOVE_SQL} ORDER BY name", es_slugs).fetchall()
        if len(rows) == 1:
            return redirect(url_for(endpoint, name=rows[0]["name"]))
        return render_template(
            "buscar_resultados.html", q=q, categoria=categoria,
            matches=rows, endpoint=endpoint,
        )

    if not q:
        matches = conn.execute(f"SELECT name FROM {table} ORDER BY name").fetchall()
        return render_template(
            "buscar_resultados.html", q="", categoria=categoria, matches=matches, endpoint=endpoint
        )

    row, matches = _find_one(conn, table, q)
    if row:
        return redirect(url_for(endpoint, name=row["name"]))

    return render_template(
        "buscar_resultados.html", q=q, categoria=categoria, matches=matches, endpoint=endpoint
    )


@app.route("/aleatorio")
def aleatorio():
    conn = get_db()
    row = conn.execute("SELECT name FROM pokemon ORDER BY RANDOM() LIMIT 1").fetchone()
    return redirect(url_for("pokemon_detail", name=row["name"]))


def _smogon_regulations(conn):
    """Regulaciones con estadísticas de ladder (más reciente primero)."""
    return [r[0] for r in conn.execute(
        """SELECT DISTINCT regulation FROM smogon_formats
           WHERE regulation IS NOT NULL ORDER BY regulation DESC""")]


def _trend_chart(points, width=320, height=84, pad=8):
    """Puntos de `smogon_stats.usage_trend` -> geometría para un SVG en línea
    (la plantilla solo pinta): {polyline, dots, ymax, first, last}."""
    if not points:
        return None
    ymax = max(p["usage_pct"] for p in points) or 1.0
    n = len(points)
    dots = []
    for i, p in enumerate(points):
        x = pad + (width - 2 * pad) * (i / (n - 1) if n > 1 else 0.5)
        y = height - pad - (height - 2 * pad) * (p["usage_pct"] / ymax)
        dots.append({"x": round(x, 1), "y": round(y, 1), "month": p["month"],
                     "regulation": p["regulation"], "pct": p["usage_pct"], "rank": p["rank"]})
    return {"width": width, "height": height, "dots": dots, "ymax": round(ymax, 1),
            "polyline": " ".join(f"{d['x']},{d['y']}" for d in dots),
            "first": points[0]["month"], "last": points[-1]["month"]}


def _smogon_panel(conn, pokemon_id, wanted_regulation=None):
    """Panel "Ladder stats (Smogon)" de un pokémon: la regulación pedida (o la
    más reciente con datos de este pokémon), la lista de regulaciones
    disponibles y la tendencia de uso. None si no hay datos de Smogon."""
    available, chosen = [], None
    for reg in _smogon_regulations(conn):
        info = smogon_stats.pokemon_stats(conn, pokemon_id, reg)
        if info:
            available.append(reg)
            if chosen is None or reg == wanted_regulation:
                chosen = info
    if not chosen:
        return None
    return {
        "stats": chosen,
        "regulation": chosen["period"]["regulation"],
        "regulations": available,
        "trend": _trend_chart(smogon_stats.usage_trend(conn, pokemon_id)),
    }


def _tournament_teammates(conn, pokemon_id, limit=8):
    """Compañeros más frecuentes en nuestros equipos de torneo: para cada otro
    pokémon, en cuántos equipos de `teams` coincide con este y qué % de los
    equipos de este pokémon es. Devuelve (lista, total_equipos)."""
    total = conn.execute(
        "SELECT COUNT(DISTINCT team_id) FROM competitive_sets WHERE pokemon_id = ? AND team_id IS NOT NULL",
        (pokemon_id,)).fetchone()[0]
    if not total:
        return [], 0
    rows = conn.execute(
        """SELECT p.name, p.sprite_url, COUNT(DISTINCT a.team_id) AS teams
           FROM competitive_sets a
           JOIN competitive_sets b ON b.team_id = a.team_id AND b.pokemon_id != a.pokemon_id
           JOIN pokemon p ON p.id = b.pokemon_id
           WHERE a.pokemon_id = ? AND a.team_id IS NOT NULL
           GROUP BY b.pokemon_id ORDER BY teams DESC, p.name LIMIT ?""",
        (pokemon_id, limit)).fetchall()
    return [{"name": r["name"], "sprite_url": r["sprite_url"], "teams": r["teams"],
             "pct": round(100 * r["teams"] / total, 1)} for r in rows], total


# Sets que se pintan de entrada en /pokemon/<name> (ya vienen ordenados por
# uso); el resto con ?sets=all. Los más usados tienen 100+ sets y la página
# pasaba de 250 KB de HTML con ~400 tarjetas.
POKEMON_SETS_INITIAL = 12


@app.route("/pokemon/<name>")
def pokemon_detail(name):
    conn = get_db()
    pokemon, matches = _find_one(conn, "pokemon", name)
    if pokemon is None:
        return render_template(
            "buscar_resultados.html", q=name, categoria="pokemon", matches=matches, endpoint="pokemon_detail"
        )

    species = conn.execute(
        "SELECT * FROM pokemon_species WHERE id = ?", (pokemon["species_id"],)
    ).fetchone()

    types = conn.execute(
        """SELECT t.name FROM pokemon_types pt JOIN types t ON t.id = pt.type_id
           WHERE pt.pokemon_id = ? ORDER BY pt.slot""",
        (pokemon["id"],),
    ).fetchall()

    abilities = conn.execute(
        """SELECT a.name, a.short_effect, a.flavor_es, pa.is_hidden FROM pokemon_abilities pa
           JOIN abilities a ON a.id = pa.ability_id
           WHERE pa.pokemon_id = ? ORDER BY pa.slot""",
        (pokemon["id"],),
    ).fetchall()

    move_rows = conn.execute(
        """SELECT m.id, m.name, t.name AS type_name, m.power, m.accuracy, m.pp, m.priority,
                  m.short_effect, m.effect, m.flavor_es, pm.learn_method, pm.level_learned_at
           FROM pokemon_moves pm
           JOIN moves m ON m.id = pm.move_id
           LEFT JOIN types t ON t.id = m.type_id
           WHERE pm.pokemon_id = ?
           ORDER BY m.name""",
        (pokemon["id"],),
    ).fetchall()

    moves_by_id = {}
    move_order = []
    for r in move_rows:
        if r["id"] not in moves_by_id:
            moves_by_id[r["id"]] = {
                "id": r["id"],
                "name": r["name"],
                "type_name": r["type_name"],
                "power": r["power"],
                "accuracy": r["accuracy"],
                "pp": r["pp"],
                "priority": r["priority"],
                "description": r["short_effect"] or r["effect"] or "",
                "flavor_es": r["flavor_es"],
                "method_pairs": [],
            }
            move_order.append(r["id"])
        moves_by_id[r["id"]]["method_pairs"].append((r["learn_method"], r["level_learned_at"]))

    changes_by_move = _load_move_changes(conn, move_order)
    moves = []
    for move_id in move_order:
        info = moves_by_id[move_id]
        info["changes"] = changes_by_move.get(move_id, [])
        method_pairs = sorted(
            info.pop("method_pairs"),
            key=lambda pair: (0, pair[1] or 0) if pair[0] == "level-up" else (1, pair[0]),
        )
        info["methods"] = [_format_method(method, level) for method, level in method_pairs]
        moves.append(info)

    evolves_from = None
    evolves_to = []
    if species:
        if species["evolves_from_species_id"]:
            evolves_from = conn.execute(
                "SELECT name FROM pokemon_species WHERE id = ?", (species["evolves_from_species_id"],)
            ).fetchone()
        evolves_to = conn.execute(
            "SELECT name FROM pokemon_species WHERE evolves_from_species_id = ? ORDER BY id",
            (species["id"],),
        ).fetchall()

    stats = []
    for key, label in STAT_LABELS:
        value = pokemon[key]
        pct = min(100, round(value / STAT_MAX * 100, 1))
        stats.append((tr(label), value, pct, _stat_color(pct)))

    competitive_sets = _load_competitive_sets(conn, pokemon["id"])
    tournament_teammates, tournament_team_total = _tournament_teammates(conn, pokemon["id"])
    move_usage = {u["move"]: u["pct"] for u in _move_usage_for_pokemon(conn, pokemon["id"])}

    # Sort moves: competitive usage desc first, then alphabetically
    moves.sort(key=lambda m: (-move_usage.get(m["name"].lower().replace(" ", "-"), 0), m["name"]))
    for m in moves:
        m["usage_pct"] = move_usage.get(m["name"].lower().replace(" ", "-"), 0.0)

    return render_template(
        "pokemon.html",
        pokemon=pokemon,
        species=species,
        types=types,
        abilities=abilities,
        moves=moves,
        evolves_from=evolves_from,
        evolves_to=evolves_to,
        competitive_sets=(competitive_sets if request.args.get("sets") == "all"
                          else competitive_sets[:POKEMON_SETS_INITIAL]),
        sets_total=len(competitive_sets),
        stats=stats,
        smogon=_smogon_panel(conn, pokemon["id"], request.args.get("reg", "").strip().upper() or None),
        tournament_teammates=tournament_teammates,
        tournament_team_total=tournament_team_total,
    )


_FINDER_MAX_POKEMON = 4
_FINDER_PER_PAGE = 24


def _finder_pokemon_args(args):
    """Pokémon pedidos en el buscador: `p` repetido (`?p=a&p=b`) o separado
    por comas (enlaces antiguos), como slugs y sin duplicados."""
    raw = []
    for value in args.getlist("p"):
        raw.extend(value.split(","))
    slugs = []
    for item in raw:
        slug = gamenames.resolve("pokemon", item) or re.sub(r"\s+", "-", item.strip().lower())
        if slug and slug not in slugs:
            slugs.append(slug)
    return slugs[:_FINDER_MAX_POKEMON]


def _like_escape(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _search_team_ids(conn, *, team_ids=None, pokemon=(), reg="", place="", tournament="",
                     player="", src="", sort=""):
    """ids de equipos que cumplen todos los filtros, en el orden de la lista.

    Todo el filtrado se hace en SQL: `competitive_sets` para "contiene X"
    (una forma Mega cuenta como su especie) y las funciones team_reg /
    team_best / team_player (ver team_index.py) para regulación, puesto y
    jugador, que no son columnas de la tabla.
    """
    team_index.register_sql_functions(conn)
    where, params = ["EXISTS (SELECT 1 FROM competitive_sets c0 WHERE c0.team_id = t.id)"], []
    if team_ids is not None:
        if not team_ids:
            return []
        where.append(f"t.id IN ({','.join('?' * len(team_ids))})")
        params += list(team_ids)
    for slug in pokemon:
        where.append(
            """EXISTS (SELECT 1 FROM competitive_sets cs JOIN pokemon p ON p.id = cs.pokemon_id
                      WHERE cs.team_id = t.id AND (p.name = ? OR p.name LIKE ? ESCAPE '\\'))""")
        params += [slug, _like_escape(slug) + "-mega%"]
    if reg:
        where.append("team_reg(t.id) = ?")
        params.append(reg)
    if place in team_index.PLACE_FILTERS:
        where.append("team_best(t.id) <= ?")
        params.append(team_index.PLACE_FILTERS[place])
    if tournament:
        where.append("t.tournament = ?")
        params.append(tournament)
    if player:
        where.append("team_player(t.id) LIKE ? ESCAPE '\\'")
        params.append("%" + _like_escape(team_index.player_key(player)) + "%")
    if src == "metavgc":
        where.append("t.source_url LIKE '%metavgc%'")
    elif src == "victoryroad":
        where.append("t.source_url LIKE '%victoryroad%'")
    elif src == "Community":
        where.append("t.source_url NOT LIKE '%metavgc%' AND t.source_url NOT LIKE '%victoryroad%'")
    if sort == "place":
        order = "team_best(t.id) IS NULL, team_best(t.id), t.id"
    else:
        order = ("CASE WHEN t.source_url LIKE '%metavgc%' THEN 0 "
                 "WHEN t.source_url LIKE '%victoryroad%' THEN 1 ELSE 2 END, t.id")
    sql = f"SELECT t.id FROM teams t WHERE {' AND '.join(where)} ORDER BY {order}"
    return [r[0] for r in conn.execute(sql, params)]


def _decorate_teams(conn, team_ids):
    """Equipos completos (sprites) en el orden de `team_ids`, con jugador,
    regulación y puesto derivados (team_index)."""
    index = team_index.build_index(conn)
    by_id = {t["id"]: t for t in _load_teams(conn, team_ids=team_ids)}
    out = []
    for tid in team_ids:
        t = by_id.get(tid)
        if t is None:
            continue
        info = index.get(tid) or {}
        t["player"] = info.get("player")
        t["regulation"] = info.get("regulation") or t["regulation"]
        out.append(t)
    return out


@app.route("/equipos")
def teams_list():
    conn = get_db()
    args = request.args

    # Filter by specific team IDs (used from pokemon detail pages)
    ids_param = args.get("ids", "").strip()
    team_ids = None
    if ids_param:
        team_ids = [int(part) for part in ids_param.split(",") if part.strip().isdigit()]

    pokemon_filter = _finder_pokemon_args(args)
    reg_filter = args.get("reg", "").strip()        # 'M-A'..'M-D' or ''
    place_filter = args.get("place", "").strip()    # winner / top4 / top8 or ''
    tournament_filter = args.get("tournament", "").strip()
    player_filter = args.get("player", "").strip()
    src_filter = args.get("src", "").strip()        # 'metavgc', 'victoryroad', 'Community' or ''
    sort = args.get("sort", "").strip()
    search = args.get("q", "").strip()              # texto libre en el título (enlaces antiguos)

    ids = _search_team_ids(
        conn, team_ids=team_ids, pokemon=pokemon_filter, reg=reg_filter, place=place_filter,
        tournament=tournament_filter, player=player_filter, src=src_filter, sort=sort)
    if search:
        needle = search.lower()
        titles = {r["id"]: _clean_team_title(r["title"]).lower()
                  for r in conn.execute("SELECT id, title FROM teams")}
        ids = [i for i in ids if needle in titles.get(i, "")]

    total_teams = len(ids)
    total_pages = max(1, math.ceil(total_teams / _FINDER_PER_PAGE))
    page = args.get("page", 1, type=int) or 1
    page = min(max(page, 1), total_pages)
    teams = _decorate_teams(conn, ids[(page - 1) * _FINDER_PER_PAGE: page * _FINDER_PER_PAGE])

    community_count = conn.execute(
        "SELECT COUNT(*) FROM teams WHERE source_url NOT LIKE '%metavgc%' AND source_url NOT LIKE '%victoryroad%'"
    ).fetchone()[0]
    regulations = [r["code"] for r in conn.execute("SELECT code FROM regulations ORDER BY order_index")]
    tournaments = conn.execute(
        """SELECT tournament, COUNT(*) AS n FROM teams WHERE tournament IS NOT NULL AND tournament != ''
           GROUP BY tournament ORDER BY n DESC, tournament""").fetchall()

    return render_template(
        "teams.html",
        community_count=community_count,
        teams=teams,
        total_teams=total_teams,
        page=page,
        total_pages=total_pages,
        filtered=bool(ids_param),
        pokemon_filter=pokemon_filter,
        max_pokemon=_FINDER_MAX_POKEMON,
        reg_filter=reg_filter,
        place_filter=place_filter,
        tournament_filter=tournament_filter,
        player_filter=player_filter,
        src_filter=src_filter,
        sort=sort,
        search=search,
        regulations=regulations,
        tournaments=tournaments,
    )


@app.route("/equipos/<int:team_id>")
def team_detail(team_id):
    conn = get_db()
    team_row = conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
    if team_row is None:
        abort(404)

    rows = conn.execute(
        "SELECT * FROM competitive_sets WHERE team_id = ? ORDER BY id", (team_id,)
    ).fetchall()

    members = []
    analysis_members = []
    export_fields = []
    for row in rows:
        pokemon = conn.execute("SELECT * FROM pokemon WHERE id = ?", (row["pokemon_id"],)).fetchone()
        built = _build_set(row, mega_ability=_mega_ability_name(conn, row["pokemon_id"]))
        _attach_export(built, pokemon["name"], row)
        members.append({"pokemon": pokemon, "set": built})
        export_fields.append({"species": pokemon["name"], **_set_export_fields(row)})
        nature_opts = _as_options(json.loads(row["nature"]))
        nature = nature_opts[0].lower() if nature_opts else "hardy"
        pe_evs = json.loads(row["evs"])
        if isinstance(pe_evs, list):
            pe_evs = pe_evs[0] if pe_evs else {}
        ability_opts = _as_options(json.loads(row["ability"]))
        item_opts = _as_options(json.loads(row["item"]))
        move_slots = json.loads(row["moves"])
        moves = [_as_options(slot)[0] for slot in move_slots if _as_options(slot)]
        analysis_members.append({
            "pokemon":  pokemon,
            "nature":   nature,
            "level":    50,
            "evs":      _normalize_spread({k: v * PE_TO_EV for k, v in pe_evs.items()}, 0),
            "ivs":      _normalize_spread({}, 31),
            "ability":  ability_opts[0] if ability_opts else "",
            "item":     item_opts[0] if item_opts else "",
            "moves":    moves,
        })

    team = {
        "title": team_row["title"],
        "format_label": tr(VGC_FORMAT_LABELS.get(team_row["format"], team_row["format"])),
        "source_url": team_row["source_url"],
        "paste_url": team_row["paste_url"],
        "team_code": team_row["team_code"],
        "paste": showdown_paste.format_team(export_fields),
    }
    trick_room = request.args.get("trick_room") == "1"
    speed_rows = _team_speed_order(conn, analysis_members, trick_room=trick_room)
    coverage = _team_coverage(conn, analysis_members)
    strategy = _analyze_team_strategy(conn, analysis_members)
    team_meta = team_index.build_index(conn).get(team_id) or {}
    return render_template(
        "team.html", team=team, members=members,
        trick_room=trick_room, speed_rows=speed_rows, coverage=coverage,
        strategy=strategy, team_id=team_id,
        player=team_meta.get("player"), regulation=team_meta.get("regulation"),
    )


@app.route("/jugadores")
def players_list():
    """Ranking de jugadores por mejor puesto y número de top finishes."""
    conn = get_db()
    index = team_index.build_index(conn)
    players = {}
    for info in index.values():
        if not info["player"]:
            continue
        key = team_index.player_key(info["player"])
        p = players.setdefault(key, {"name": info["player"], "teams": 0, "best": None,
                                     "wins": 0, "top4": 0, "top8": 0, "regs": set()})
        p["teams"] += 1
        if info["regulation"]:
            p["regs"].add(info["regulation"])
        best = info["best"]
        if best is not None:
            p["best"] = best if p["best"] is None else min(p["best"], best)
            p["wins"] += best == 1
            p["top4"] += best <= 4
            p["top8"] += best <= 8
    q = team_index.player_key(request.args.get("q", ""))
    rows = [p for k, p in players.items() if not q or q in k]
    rows.sort(key=lambda p: (p["best"] is None, p["best"] or 0, -p["top8"], -p["top4"],
                             -p["teams"], p["name"].casefold()))
    per_page = 50
    total = len(rows)
    pages = max(1, math.ceil(total / per_page))
    page = min(max(request.args.get("page", 1, type=int) or 1, 1), pages)
    for p in rows:
        p["regs"] = sorted(p["regs"])
    return render_template("players.html", players=rows[(page - 1) * per_page: page * per_page],
                           offset=(page - 1) * per_page, total=total, page=page, total_pages=pages,
                           q=request.args.get("q", "").strip())


@app.route("/jugador/<path:name>")
def player(name):
    """Equipos de un jugador con puestos y regulaciones, y sus pokémon más usados."""
    conn = get_db()
    index = team_index.build_index(conn)
    key = team_index.player_key(name)
    ids = sorted(i for i, info in index.items() if key and team_index.player_key(info["player"]) == key)
    if not ids:
        abort(404)
    display = index[ids[0]]["player"]
    teams = _decorate_teams(conn, ids)
    for t in teams:
        t["best"] = (index.get(t["id"]) or {}).get("best")
    teams.sort(key=lambda t: (t["best"] is None, t["best"] or 0, t["id"]))
    placed = [t["best"] for t in teams if t["best"] is not None]
    ph = ",".join("?" * len(ids))
    top_pokemon = conn.execute(
        f"""SELECT p.name, p.sprite_url, COUNT(DISTINCT cs.team_id) AS n
            FROM competitive_sets cs JOIN pokemon p ON p.id = cs.pokemon_id
            WHERE cs.team_id IN ({ph}) GROUP BY p.id ORDER BY n DESC, p.name LIMIT 12""", ids).fetchall()
    summary = {
        "teams": len(teams),
        "best": min(placed) if placed else None,
        "top4": sum(b <= 4 for b in placed),
        "top8": sum(b <= 8 for b in placed),
        "regs": sorted({t["regulation"] for t in teams if t["regulation"]}),
    }
    return render_template("player.html", player_name=display, teams=teams,
                           top_pokemon=top_pokemon, summary=summary)


@app.route("/move/<name>")
def move_detail(name):
    conn = get_db()
    move, matches = _find_one(conn, "moves", name)
    if move is None:
        return render_template(
            "buscar_resultados.html", q=name, categoria="move", matches=matches, endpoint="move_detail"
        )

    type_row = conn.execute("SELECT name FROM types WHERE id = ?", (move["type_id"],)).fetchone()

    learners = conn.execute(
        """SELECT DISTINCT p.id, p.name, p.sprite_url FROM pokemon_moves pm
           JOIN pokemon p ON p.id = pm.pokemon_id
           WHERE pm.move_id = ? ORDER BY p.name""",
        (move["id"],),
    ).fetchall()

    return render_template(
        "move.html",
        move=move,
        type_name=type_row["name"] if type_row else None,
        learners=learners,
        changes=_load_move_changes(conn, [move["id"]]).get(move["id"], []),
    )


@app.route("/ability/<name>")
def ability_detail(name):
    conn = get_db()
    ability, matches = _find_one(conn, "abilities", name)
    if ability is None:
        return render_template(
            "buscar_resultados.html", q=name, categoria="ability", matches=matches, endpoint="ability_detail"
        )

    pokemons = conn.execute(
        """SELECT p.name, pa.is_hidden FROM pokemon_abilities pa
           JOIN pokemon p ON p.id = pa.pokemon_id
           WHERE pa.ability_id = ? ORDER BY p.id""",
        (ability["id"],),
    ).fetchall()

    return render_template("ability.html", ability=ability, pokemons=pokemons)


@app.route("/type/<name>")
def type_detail(name):
    conn = get_db()
    type_row, matches = _find_one(conn, "types", name)
    if type_row is None:
        return render_template(
            "buscar_resultados.html", q=name, categoria="tipo", matches=matches, endpoint="type_detail"
        )

    attacking = {}
    for label, mult in [("x2", 2.0), ("x0.5", 0.5), ("x0", 0.0)]:
        attacking[label] = conn.execute(
            """SELECT t.name FROM type_effectiveness te JOIN types t ON t.id = te.defending_type_id
               WHERE te.attacking_type_id = ? AND te.multiplier = ?""",
            (type_row["id"], mult),
        ).fetchall()

    defending = {}
    for label, mult in [("x2", 2.0), ("x0.5", 0.5), ("x0", 0.0)]:
        defending[label] = conn.execute(
            """SELECT t.name FROM type_effectiveness te JOIN types t ON t.id = te.attacking_type_id
               WHERE te.defending_type_id = ? AND te.multiplier = ?""",
            (type_row["id"], mult),
        ).fetchall()

    pokemons = conn.execute(
        """SELECT DISTINCT p.id, p.name FROM pokemon_types pt JOIN pokemon p ON p.id = pt.pokemon_id
           WHERE pt.type_id = ? ORDER BY p.id""",
        (type_row["id"],),
    ).fetchall()

    return render_template(
        "type.html", type=type_row, attacking=attacking, defending=defending, pokemons=pokemons
    )


@app.route("/search")
def search():
    conn = get_db()
    types = conn.execute("SELECT name FROM types ORDER BY name").fetchall()
    generations = conn.execute(
        "SELECT DISTINCT generation FROM pokemon_species ORDER BY generation"
    ).fetchall()

    has_filters = bool(request.args)
    results = []
    if has_filters:
        conditions = []
        params = []
        joins = ""

        type_name = request.args.get("type", "").strip()
        if type_name:
            joins += " JOIN pokemon_types pt ON pt.pokemon_id = p.id JOIN types t ON t.id = pt.type_id"
            conditions.append("t.name = ?")
            params.append(type_name.lower())

        for field, column in SEARCH_FILTERS:
            value = request.args.get(field, "").strip()
            if value:
                conditions.append(f"{column} >= ?")
                params.append(int(value))

        legendary = request.args.get("legendary") == "1"
        mythical = request.args.get("mythical") == "1"
        generation = request.args.get("generation", "").strip()

        species_join = ""
        if legendary or mythical or generation:
            species_join = " JOIN pokemon_species s ON s.id = p.species_id"
            if legendary:
                conditions.append("s.is_legendary = 1")
            if mythical:
                conditions.append("s.is_mythical = 1")
            if generation:
                conditions.append("s.generation = ?")
                params.append(generation.lower())

        limit = request.args.get("limit", "50").strip()
        limit = int(limit) if limit.isdigit() else 50

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT DISTINCT p.id, p.name, p.hp, p.attack, p.defense, p.special_attack, p.special_defense, p.speed
            FROM pokemon p{joins}{species_join}
            {where_clause}
            ORDER BY p.id
            LIMIT ?
        """
        params.append(limit)
        results = conn.execute(query, params).fetchall()

    return render_template(
        "search.html", types=types, generations=generations, args=request.args, results=results, has_filters=has_filters
    )


@app.route("/calculadora")
def calculadora():
    conn = get_db()
    natures = sorted(damage_calc.NATURES.keys())

    # Load my teams with full member sets for the attacker selector
    # Equipos y cálculos guardados son privados: anónimos no los ven.
    logged = auth.is_logged_in()
    teams_rows = conn.execute("SELECT id, name FROM my_teams ORDER BY name").fetchall() if logged else []
    my_teams = []
    for t in teams_rows:
        members = conn.execute(
            """SELECT p.name, p.sprite_url, tm.ability, tm.nature, tm.level, tm.evs, tm.moves, tm.item
               FROM my_team_members tm
               JOIN pokemon p ON p.id = tm.pokemon_id
               WHERE tm.team_id = ? ORDER BY tm.slot""",
            (t["id"],),
        ).fetchall()
        my_teams.append({
            "id": t["id"],
            "name": t["name"],
            "members": [
                {
                    "name": m["name"],
                    "sprite_url": m["sprite_url"],
                    "ability": m["ability"] or "",
                    "nature": m["nature"] or "hardy",
                    "level": m["level"],
                    "evs": json.loads(m["evs"]) if m["evs"] else {},
                    "moves": json.loads(m["moves"]) if m["moves"] else [],
                    "item": _normalize_item(m["item"] or ""),
                }
                for m in members
            ],
        })

    saved_rows = conn.execute(
        "SELECT * FROM saved_calculations ORDER BY created_at DESC"
    ).fetchall() if logged else []
    saved_calcs = [
        {
            "id": r["id"],
            "atk_name": r["atk_name"],
            "def_name": r["def_name"],
            "results": json.loads(r["results"]),
            "notes": r["notes"],
            "created_at": r["created_at"],
        }
        for r in saved_rows
    ]

    return render_template(
        "calculadora.html",
        natures=natures,
        max_pe=MAX_PE,
        max_pe_total=MAX_PE_TOTAL,
        # {naturaleza: [stat que sube, stat que baja]} en claves cortas
        # (atk/def/spa/spd/spe), de damage_calc.NATURES: para los botones ▲▼.
        nature_effects={n: [_NATURE_STAT_SHORT.get(up), _NATURE_STAT_SHORT.get(down)]
                        for n, (up, down) in damage_calc.NATURES.items()},
        weathers=WEATHER_LABELS,
        stat_spread_labels=STAT_SPREAD_LABELS,
        args=request.args,
        my_teams=my_teams,
        saved_calcs=saved_calcs,
    )


@app.route("/calculadora/save", methods=["POST"])
@login_required
def calculadora_save():
    conn = get_db()
    data = request.get_json(force=True) or {}
    atk_name = (data.get("atk_name") or "").strip()
    def_name = (data.get("def_name") or "").strip()
    if not atk_name or not def_name:
        return jsonify({"ok": False}), 400
    results = json.dumps(data.get("results", {}))
    new_id = conn.execute(
        "INSERT INTO saved_calculations (atk_name, def_name, results) VALUES (?, ?, ?)",
        (atk_name, def_name, results),
    ).lastrowid
    conn.commit()
    return jsonify({"ok": True, "id": new_id})


@app.route("/calculadora/delete/<int:calc_id>", methods=["POST"])
@login_required
def calculadora_delete(calc_id):
    conn = get_db()
    conn.execute("DELETE FROM saved_calculations WHERE id = ?", (calc_id,))
    conn.commit()
    return jsonify({"ok": True})


@app.route("/calculadora/note/<int:calc_id>", methods=["POST"])
@login_required
def calculadora_note(calc_id):
    conn = get_db()
    notes = (request.get_json(force=True) or {}).get("notes", "")
    conn.execute("UPDATE saved_calculations SET notes = ? WHERE id = ?", (notes, calc_id))
    conn.commit()
    return jsonify({"ok": True})


@app.route("/calculadora/calc")
def calculadora_calc():
    """API JSON: calcula stats y daño de los 4 movimientos de ambos lados."""
    conn = get_db()
    args = request.args

    def resolve_poke(name):
        if not name:
            return None
        p, _ = _find_one(conn, "pokemon", name.strip())
        return p

    def resolve_move(name):
        if not name:
            return None
        m, _ = _find_one(conn, "moves", name.strip())
        return m

    def poke_info(p, evs, nature, level, cur_weather="", side_tailwind=False, item=""):
        if p is None:
            return None
        ivs = _normalize_spread(None, 31)
        stats = damage_calc.calc_all_stats(p, evs, ivs, nature, level)
        types = _pokemon_types(conn, p["id"])
        # Stat display multipliers (weather, tailwind, items)
        stat_boost: dict = {}
        w = (cur_weather or "").lower()
        if w == "sand" and "rock" in types:
            stat_boost["spd"] = 1.5
        if w == "snow" and "ice" in types:
            stat_boost["def"] = 1.5
        if side_tailwind:
            stat_boost["spe"] = 2.0
        for stat, mult in _ITEM_STAT_MULT.get(item, {}).items():
            if not _item_fits_species(item, p["name"]):
                continue
            stat_boost[stat] = stat_boost.get(stat, 1.0) * mult
        return {
            "name": p["name"],
            "sprite": p["sprite_url"],
            "types": types,
            "stats": {k: int(v) for k, v in stats.items()},
            "weather_boost": stat_boost,
        }

    atk_level   = _int_arg(args, "atk_level",  50, 1, 100)
    def_level   = _int_arg(args, "def_level",  50, 1, 100)
    atk_evs     = _pe_spread_to_evs(_parse_spread(args, "atk_pe", 0, MAX_PE))
    def_evs     = _pe_spread_to_evs(_parse_spread(args, "def_pe", 0, MAX_PE))
    atk_nature  = args.get("atk_nature", "hardy").lower()
    def_nature  = args.get("def_nature", "hardy").lower()
    atk_stages  = {k: _int_arg(args, f"atk_stage_{k}", 0, -6, 6) for k, _ in STAT_SPREAD_LABELS}
    def_stages  = {k: _int_arg(args, f"def_stage_{k}", 0, -6, 6) for k, _ in STAT_SPREAD_LABELS}
    weather          = args.get("weather", "").lower()
    terrain          = args.get("terrain", "").lower()
    spread           = args.get("spread")           == "1"
    crit             = args.get("crit")             == "1"
    burn_atk         = args.get("burn_atk")         == "1"
    burn_def         = args.get("burn_def")         == "1"
    atk_tailwind     = args.get("atk_tailwind")     == "1"
    def_tailwind     = args.get("def_tailwind")     == "1"
    atk_helping_hand = args.get("atk_helping_hand") == "1"
    def_helping_hand = args.get("def_helping_hand") == "1"
    atk_reflect      = args.get("atk_reflect")      == "1"
    def_reflect      = args.get("def_reflect")      == "1"
    atk_light_screen = args.get("atk_light_screen") == "1"
    def_light_screen = args.get("def_light_screen") == "1"
    atk_aurora_veil  = args.get("atk_aurora_veil")  == "1"
    def_aurora_veil  = args.get("def_aurora_veil")  == "1"
    atk_friend_guard = args.get("atk_friend_guard") == "1"
    def_friend_guard = args.get("def_friend_guard") == "1"
    atk_ability      = _normalize_ability(args.get("atk_ability", ""))
    def_ability      = _normalize_ability(args.get("def_ability", ""))
    atk_item         = _normalize_item(args.get("atk_item", ""))
    def_item         = _normalize_item(args.get("def_item", ""))
    # Ayudas de aliados por lado, Intimidación recibida y vida actual (%)
    ally = {k: {s: args.get(f"{s}_{k}") == "1" for s in ("atk", "def")}
            for k in ("battery", "power_spot", "steely_spirit", "flower_gift", "intimidated")}
    ruins = {f"ruin_{k}": args.get(f"ruin_{k}") == "1" for k in ("sword", "beads", "tablets", "vessel")}
    atk_hp_pct = _int_arg(args, "atk_hp_pct", 100, 1, 100)
    def_hp_pct = _int_arg(args, "def_hp_pct", 100, 1, 100)

    atk_info = poke_info(resolve_poke(args.get("atk", "")), atk_evs, atk_nature, atk_level, weather, atk_tailwind, atk_item)
    def_info = poke_info(resolve_poke(args.get("def", "")), def_evs, def_nature, def_level, weather, def_tailwind, def_item)

    def move_result(move_name, a_info, a_level, a_stages, a_burn, d_info, d_stages, a_ability, d_ability, conds, a_item="", d_item="",
                    hits=None, a_intimidated=False, d_hp_pct=100):
        move = resolve_move(move_name)
        if move is None:
            return None
        if move["damage_class"] == "status" or not _calc_power(move):
            return {"name": move["name"], "skip": True}
        is_phys = move["damage_class"] == "physical"
        d_max_hp = d_info["stats"]["hp"]
        d_cur_hp = max(1, min(d_max_hp, round(d_max_hp * d_hp_pct / 100)))
        dfn = {"name": d_info["name"], "types": d_info["types"], "stats": d_info["stats"],
               "stages": d_stages, "ability": d_ability, "item": d_item, "cur_hp": d_cur_hp}
        calc = _calc_move_damage(
            conn, move,
            {"name": a_info["name"], "types": a_info["types"], "stats": a_info["stats"],
             "stages": a_stages, "level": a_level, "ability": a_ability, "item": a_item,
             "burned": a_burn, "intimidated": a_intimidated},
            dfn,
            {"weather": weather, "terrain": terrain, "spread": spread, "crit": crit,
             "hits": hits, **ruins, **conds},
        )
        move_type = calc["move_type"]
        type_eff = calc["type_eff"]
        if calc["immune"]:
            hp = d_info["stats"]["hp"]
            return {
                "name": move["name"], "label": gamenames.label("move", move["name"]),
                "type": move_type, "damage_class": move["damage_class"],
                "stab": False, "type_eff": 0.0,
                "pct_min": 0, "pct_max": 0, "dmg_min": 0, "dmg_max": 0,
                "hp": hp, "ko_label": None, "skip": False, "immune": True,
            }
        stab = 1.5 if calc["stab"] else 1.0
        rolls     = calc["rolls"]
        dmg_min, dmg_max = min(rolls), max(rolls)
        hp        = d_info["stats"]["hp"]
        pct_min   = round(dmg_min / hp * 100, 1) if hp else 0
        pct_max   = round(dmg_max / hp * 100, 1) if hp else 0
        ko = _ko_info(calc, dfn, terrain)
        ko_n, ko_label = ko["n"], ko["text"] or None
        mh = calc["multihit"]
        return {
            "hits": calc["hits"],
            "multihit": mh,
            "hit_dmg": [[min(r), max(r)] for r in calc["hit_rolls"]] if len(calc["hit_rolls"]) > 1 else None,
            "ko_chance": ko["chance"],
            "cur_hp": d_cur_hp,
            "crit": bool(calc["will_crit"]),
            "name": move["name"],
            "label": gamenames.label("move", move["name"]),
            "type": move_type,
            "damage_class": move["damage_class"],
            "stab": stab > 1,
            "type_eff": type_eff,
            "pct_min": pct_min,
            "pct_max": pct_max,
            "dmg_min": dmg_min,
            "dmg_max": dmg_max,
            "hp": hp,
            "ko_label": ko_label,
            "ko_n": ko_n,
            "skip": False,
            "immune": False,
        }

    def side_moves(prefix, a_info, a_level, a_stages, a_burn, d_info, d_stages, a_ab, d_ab, conds, a_it, d_it, max_moves=4):
        if a_info is None or d_info is None:
            return [None] * max_moves
        d_hp_pct = def_hp_pct if prefix == "atk" else atk_hp_pct
        results = []
        for i in range(1, max_moves + 1):
            mv = args.get(f"{prefix}_move{i}", "").strip()
            if not mv and i > 4:
                break  # skip trailing empty slots beyond the base 4
            results.append(
                move_result(mv, a_info, a_level, a_stages, a_burn, d_info, d_stages, a_ab, d_ab, conds, a_it, d_it,
                            hits=_int_arg(args, f"{prefix}_hits{i}", 0, 0, 10),
                            a_intimidated=ally["intimidated"][prefix], d_hp_pct=d_hp_pct)
            )
        return results

    # Conditions per direction:
    # atk→def: attacker has helping hand / allies; defender has screens/friend guard
    atk_conds = dict(helping_hand=atk_helping_hand, reflect=def_reflect,
                     light_screen=def_light_screen, aurora_veil=def_aurora_veil,
                     friend_guard=def_friend_guard,
                     battery=ally["battery"]["atk"], power_spot=ally["power_spot"]["atk"],
                     steely_spirit=ally["steely_spirit"]["atk"],
                     flower_gift_atk=ally["flower_gift"]["atk"], flower_gift_def=ally["flower_gift"]["def"])
    # def→atk: defender has helping hand / allies; attacker has screens/friend guard
    def_conds = dict(helping_hand=def_helping_hand, reflect=atk_reflect,
                     light_screen=atk_light_screen, aurora_veil=atk_aurora_veil,
                     friend_guard=atk_friend_guard,
                     battery=ally["battery"]["def"], power_spot=ally["power_spot"]["def"],
                     steely_spirit=ally["steely_spirit"]["def"],
                     flower_gift_atk=ally["flower_gift"]["def"], flower_gift_def=ally["flower_gift"]["atk"])

    return jsonify({
        "atk":       atk_info,
        "def":       def_info,
        "atk_moves": side_moves("atk", atk_info, atk_level, atk_stages, burn_atk, def_info, def_stages, atk_ability, def_ability, atk_conds, atk_item, def_item, max_moves=4),
        "def_moves": side_moves("def", def_info, def_level, def_stages, burn_def, atk_info, atk_stages, def_ability, atk_ability, def_conds, def_item, atk_item, max_moves=10),
    })


@app.route("/calculadora/parse_paste")
def calculadora_parse_paste():
    """Interpreta un paste de Showdown (`?text=`, el primer Pokémon) para
    rellenar un panel de la calculadora. Es GET (no modifica nada) para que
    funcione sin iniciar sesión: los POST exigen login. Los EVs (>32 en algún
    valor) se convierten a puntos de estadística; si todo es <= 32 se toman
    ya como puntos."""
    conn = get_db()
    text = request.args.get("text", "")[:4000]
    members = _parse_pokepaste(text) if text.strip() else []
    if not members:
        return jsonify({"ok": False, "error": tr("No Pokémon found in the pasted text.")}), 400
    m = members[0]
    row = _find_pokemon_for_paste(conn, m["name"])
    if row is None:
        return jsonify({"ok": False, "error": tr("Pokémon «%(name)s» not found.", name=m["name"])}), 404
    return jsonify({
        "ok": True,
        "pokemon": row["name"],
        "item": m["item"],
        "ability": m["ability"],
        "nature": m["nature"] if m["nature"] in damage_calc.NATURES else "hardy",
        "level": m["level"],
        "pe": _to_pe(m["evs"]),
        "moves": m["moves"],
    })


@app.route("/api/names/<categoria>")
def api_names(categoria):
    """Lista de nombres (orden alfabético) para autocompletar buscadores."""
    if categoria not in CATEGORIES:
        abort(404)
    conn = get_db()
    if categoria == "item":
        rows = conn.execute("SELECT display_name, name FROM items").fetchall()
        out = [{"value": _item_label(r), "label": gamenames.label("item", r["name"], _item_label(r))} for r in rows]
        return jsonify(sorted(out, key=lambda e: e["label"].lower()))
    table, _ = CATEGORIES[categoria]
    rows = conn.execute(f"SELECT name FROM {table} ORDER BY name").fetchall()
    if categoria == "move":
        rows = conn.execute(
            f"SELECT name FROM moves m WHERE {_LEARNABLE_MOVE_SQL} ORDER BY name"
        ).fetchall()
    # `value` es el slug inglés (lo que entienden las URL y el servidor); `label`
    # el nombre en el idioma activo. Si coinciden (inglés) el JS no los distingue.
    out = [{"value": row["name"], "label": gamenames.label(categoria, row["name"])
            if current_lang_is_es() else row["name"]} for row in rows]
    if current_lang_is_es():
        out.sort(key=lambda e: e["label"].lower())
    return jsonify(out)


@app.route("/api/sprite/<name>")
def api_sprite(name):
    conn = get_db()
    row, _ = _find_one(conn, "pokemon", name)
    if row is None:
        abort(404)
    return jsonify({"sprite_url": row["sprite_url"]})


@app.route("/database")
@login_required
def database():
    return render_template("database.html")


def _fill_missing_spreads(conn, pokemon_id, options):
    """Sets publicados sin PE (p.ej. los legendarios nuevos de M-D en metavgc:
    ni el paste ni la web traen el reparto). Si Smogon tiene repartos de ese
    pokémon se usa el más común (misma naturaleza si puede) y se avisa en la
    etiqueta; si no, se marca `no_spread` para que la calculadora no ponga los
    PE a 0 como si fueran reales. No se inventa ningún reparto."""
    for opt in options:
        if any((opt.get("evs") or {}).values()):
            continue
        sp = smogon_stats.fallback_spread(conn, pokemon_id, opt.get("nature"))
        if sp:
            opt["evs"] = sp["sp"]
            opt["spread_source"] = "smogon"
            opt["label"] += " · " + tr("PE from Smogon (%(nature)s %(pct)s%%)",
                                       nature=_nature_label(sp["nature"]), pct=round(sp["pct"]))
        else:
            opt["no_spread"] = True
            opt["label"] += " · " + tr("no PE published")
    return options


@app.route("/calculadora/sets")
def calculadora_sets():
    conn = get_db()
    name = request.args.get("pokemon", "").strip()
    pokemon, _ = _find_one(conn, "pokemon", name)
    if pokemon is None:
        return jsonify([])
    return jsonify(_fill_missing_spreads(conn, pokemon["id"], _set_options_for_pokemon(conn, pokemon["id"])))


@app.route("/calculadora/move_usage")
def calculadora_move_usage():
    conn = get_db()
    name = request.args.get("pokemon", "").strip()
    pokemon, _ = _find_one(conn, "pokemon", name)
    if pokemon is None:
        return jsonify([])
    return jsonify(_move_usage_for_pokemon(conn, pokemon["id"]))


@app.route("/calculadora/triplets")
def calculadora_triplets():
    conn = get_db()
    name = request.args.get("pokemon", "").strip()
    pokemon, _ = _find_one(conn, "pokemon", name)
    if pokemon is None:
        return jsonify([])
    return jsonify(_fill_missing_spreads(conn, pokemon["id"], _triplet_usage_for_pokemon(conn, pokemon["id"])))


@app.route("/calculadora/field_usage")
def calculadora_field_usage():
    conn = get_db()
    name = request.args.get("pokemon", "").strip()
    pokemon, _ = _find_one(conn, "pokemon", name)
    if pokemon is None:
        return jsonify({"ability": [], "nature": [], "item": []})
    return jsonify(_field_usage_for_pokemon(conn, pokemon["id"]))


@app.route("/calculadora/abilities")
def calculadora_abilities():
    """Devuelve la lista de habilidades de un pokémon en formato display (Título)."""
    conn = get_db()
    name = request.args.get("pokemon", "").strip()
    pokemon, _ = _find_one(conn, "pokemon", name)
    if pokemon is None:
        return jsonify([])
    rows = conn.execute(
        """SELECT a.name FROM pokemon_abilities pa
           JOIN abilities a ON a.id = pa.ability_id
           WHERE pa.pokemon_id = ?
           ORDER BY pa.slot""",
        (pokemon["id"],),
    ).fetchall()
    # slug → display: "thick-fat" → "Thick Fat"
    abilities = [r["name"].replace("-", " ").title() for r in rows]
    return jsonify(abilities)


@app.route("/sets-input", methods=["GET", "POST"])
@login_required
def sets_input():
    conn = get_db()
    errors = []
    success = None
    prefill_name = ""
    prefill_paste = ""

    if request.method == "POST":
        prefill_name = request.form.get("name", "").strip()
        prefill_paste = request.form.get("paste", "").strip()

        if not prefill_name:
            errors.append(tr("Give the set a name."))
        if not prefill_paste:
            errors.append(tr("The paste is empty."))

        if not errors:
            parsed = _parse_pokepaste(prefill_paste)
            if not parsed:
                errors.append(tr("No Pokémon were recognised. Check that the format is correct (Showdown / Pokepaste)."))
            else:
                saved = 0
                not_found = []
                for pm in parsed:
                    pokemon = _find_pokemon_for_paste(conn, pm["name"])
                    if pokemon is None:
                        not_found.append(pm["name"])
                        continue
                    conn.execute(
                        """INSERT INTO user_sets
                           (pokemon_id, set_name, ability, item, nature, evs, ivs, moves)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            pokemon["id"],
                            prefill_name,
                            json.dumps(pm["ability"] or ""),
                            json.dumps(pm["item"] or ""),
                            json.dumps((pm["nature"] or "hardy").lower()),
                            json.dumps(pm["evs"] or {}),
                            json.dumps(pm["ivs"] or {}),
                            json.dumps(pm["moves"] or []),
                        ),
                    )
                    saved += 1
                conn.commit()
                success = {"saved": saved, "not_found": not_found, "name": prefill_name}
                prefill_name = ""
                prefill_paste = ""

    rows = conn.execute(
        """SELECT cs.set_name, p.name AS poke_name, p.sprite_url, cs.item
           FROM user_sets cs
           JOIN pokemon p ON p.id = cs.pokemon_id
           ORDER BY cs.set_name, p.name""",
    ).fetchall()
    groups: dict = {}
    for r in rows:
        key = r["set_name"]
        if key not in groups:
            groups[key] = []
        item_raw = json.loads(r["item"] or '""')
        item_str = item_raw if isinstance(item_raw, str) else (item_raw[0] if item_raw else "")
        groups[key].append({"name": r["poke_name"], "sprite": r["sprite_url"], "item": item_str})

    return render_template(
        "sets_input.html",
        errors=errors,
        success=success,
        groups=groups,
        prefill_name=prefill_name,
        prefill_paste=prefill_paste,
    )


@app.route("/sets-input/delete", methods=["POST"])
@login_required
def sets_input_delete():
    name = request.form.get("name", "").strip()
    if name:
        conn = get_db()
        conn.execute("DELETE FROM user_sets WHERE set_name = ?", (name,))
        conn.commit()
    return redirect(url_for("sets_input"))


@app.route("/velocidad")
def velocidad():
    conn = get_db()
    natures = sorted(damage_calc.NATURES.keys())
    rows = _run_speed_comparator(conn, request.args) if request.args else []
    # Velocidades reales del meta: repartos más usados (Smogon) por regulación
    # con datos; el JS de la plantilla aplica Scarf / Tailwind / Trick Room.
    tiers = {}
    for r in conn.execute(
            """SELECT DISTINCT regulation FROM smogon_formats
               WHERE best_of = 1 AND cutoff = ? AND regulation IS NOT NULL
               ORDER BY regulation""", (smogon_stats.DEFAULT_CUTOFF,)):
        period = smogon_stats._detail_period(conn, r["regulation"], 1)
        if not period:
            continue
        tiers[r["regulation"]] = {
            "month": period["month"],
            "rows": [{**{k: v for k, v in t.items() if k in (
                "name", "usage_pct", "spread", "spread_pct", "nature", "speed_sp", "speed", "base_speed")},
                "label": gamenames.label("pokemon", t["name"])}
                for t in smogon_stats.speed_tiers(conn, r["regulation"], top_pokemon=24)],
        }
    return render_template(
        "velocidad.html", natures=natures, args=request.args, rows=rows, slots=range(1, 7),
        tiers=tiers, tier_default=max(tiers) if tiers else None,
    )


@app.route("/matchups")
def matchups():
    conn = get_db()
    result, errors = _run_matchup_checker(conn, request.args)
    return render_template(
        "matchups.html", args=request.args, result=result, errors=errors, slots=range(1, 7)
    )


@app.route("/mis-equipos")
@login_required
def mis_equipos():
    conn = get_db()
    row = conn.execute("SELECT value FROM global_notes WHERE key = 'general'").fetchone()
    notes = row["value"] if row else ""
    return render_template(
        "mis_equipos.html",
        teams=_load_my_teams(conn),
        tournament_teams=_load_teams(conn),
        notes=notes,
    )


@app.route("/mis-equipos/notas", methods=["POST"])
@login_required
def mis_equipos_notas():
    conn = get_db()
    notes = request.form.get("notes", "")
    conn.execute(
        "INSERT INTO global_notes (key, value) VALUES ('general', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (notes,),
    )
    conn.commit()
    return redirect(url_for("mis_equipos"))


@app.route("/mis-equipos/nuevo", methods=["GET", "POST"])
@login_required
def mi_equipo_nuevo():
    conn = get_db()
    errors = []
    if request.method == "POST":
        name, members, errors = _parse_team_form(conn, request.form)
        if not errors:
            team_id = conn.execute("INSERT INTO my_teams (name) VALUES (?)", (name,)).lastrowid
            _save_team_members(conn, team_id, members)
            return redirect(url_for("mi_equipo_detail", team_id=team_id))
        prefill = _team_form_prefill(form=request.form)
    else:
        prefill = _team_form_prefill()

    return render_template(
        "mi_equipo_form.html",
        team=None,
        prefill=prefill,
        errors=errors,
        natures=sorted(damage_calc.NATURES.keys()),
        stat_spread_labels=STAT_SPREAD_LABELS,
        slots=range(1, 7),
    )


@app.route("/mis-equipos/importar", methods=["GET", "POST"])
@login_required
def mi_equipo_importar():
    conn = get_db()
    errors = []
    prefill_name = ""
    prefill_paste = ""

    if request.method == "POST":
        prefill_name = request.form.get("name", "").strip()
        prefill_paste = request.form.get("paste", "").strip()

        if not prefill_name:
            errors.append(tr("Team name is required."))
        if not prefill_paste:
            errors.append(tr("The paste is empty."))

        if not errors:
            parsed = _parse_pokepaste(prefill_paste)
            if not parsed:
                errors.append(tr("No Pokémon were recognised in the paste. Check the format."))
            else:
                members = []
                for slot, pm in enumerate(parsed[:6], 1):
                    pokemon, matches = _find_one(conn, "pokemon", pm["name"])
                    if pokemon is None:
                        candidates = ", ".join(r["name"] for r in matches[:5])
                        hint = tr(" Did you mean: %(candidates)s?", candidates=candidates) if candidates else ""
                        errors.append(tr("«%(name)s» not found in the database.%(hint)s", name=pm["name"], hint=hint))
                    else:
                        members.append({
                            "slot": slot,
                            "pokemon_id": pokemon["id"],
                            "item": pm["item"],
                            "ability": pm["ability"],
                            "nature": pm["nature"] if pm["nature"] in damage_calc.NATURES else "hardy",
                            "level": pm["level"],
                            # El paste trae EVs (0-252); my_team_members guarda Puntos de Esfuerzo.
                            "evs": {k: _ev_to_pe(v) for k, v in pm["evs"].items() if _ev_to_pe(v)},
                            "ivs": pm["ivs"],
                            "moves": pm["moves"],
                        })

                if not errors and members:
                    team_id = conn.execute(
                        "INSERT INTO my_teams (name) VALUES (?)", (prefill_name,)
                    ).lastrowid
                    _save_team_members(conn, team_id, members)
                    return redirect(url_for("mi_equipo_detail", team_id=team_id))
                elif not members:
                    errors.append(tr("The paste contains no valid Pokémon."))

    return render_template(
        "mi_equipo_importar.html",
        errors=errors,
        prefill_name=prefill_name,
        prefill_paste=prefill_paste,
    )


def _load_lead_decisions(conn, team_id):
    import json as _json
    rows = conn.execute(
        "SELECT * FROM lead_decisions WHERE team_id = ? ORDER BY created_at DESC",
        (team_id,),
    ).fetchall()

    # Pre-fetch all rival sprite URLs in one query
    all_rival_names = set()
    parsed_rows = []
    for row in rows:
        try:
            names = _json.loads(row["rival_names"])
        except Exception:
            names = []
        parsed_rows.append((row, names))
        all_rival_names.update(names)

    sprite_map = {}
    if all_rival_names:
        # Normalize old form-specific slugs to their DB canonical slug
        normalized = {n: _POKEPASTE_FORM_DEFAULTS.get(n, n) for n in all_rival_names}
        lookup_names = set(normalized.values())
        placeholders = ",".join("?" * len(lookup_names))
        sprite_rows = conn.execute(
            f"SELECT name, sprite_url FROM pokemon WHERE name IN ({placeholders})",
            list(lookup_names),
        ).fetchall()
        db_sprites = {r["name"]: r["sprite_url"] for r in sprite_rows}
        # Map original name → sprite_url via normalization
        sprite_map = {n: db_sprites.get(normalized[n]) for n in all_rival_names}

    decisions = []
    for row, rival_names in parsed_rows:
        rivals = [{"name": n, "sprite_url": sprite_map.get(n)} for n in rival_names]
        decisions.append({
            "id": row["id"],
            "rivals": rivals,
            "lead_a": row["lead_a"],
            "lead_b": row["lead_b"],
            "notes": row["notes"] if "notes" in row.keys() else "",
            "created_at": row["created_at"],
        })
    return decisions


@app.route("/mis-equipos/<int:team_id>")
@login_required
def mi_equipo_detail(team_id):
    conn = get_db()
    team = _load_my_team(conn, team_id)
    if team is None:
        abort(404)
    trick_room = request.args.get("trick_room") == "1"
    rival_names = [request.args.get(f"rival{i}", "") for i in range(1, 7)]
    lead_analysis, rival_pokemon = (
        _analyze_leads(conn, team["members"], rival_names)
        if team["members"] and any(rival_names)
        else ([], [])
    )
    lead_decisions = _load_lead_decisions(conn, team_id)
    return render_template(
        "mi_equipo_detail.html",
        team=team,
        speed_rows=_team_speed_order(conn, team["members"], trick_room),
        coverage=_team_coverage(conn, team["members"]),
        strategy=_analyze_team_strategy(conn, team["members"]),
        trick_room=trick_room,
        rival_names=rival_names,
        rival_pokemon=rival_pokemon,
        lead_analysis=lead_analysis,
        lead_decisions=lead_decisions,
    )


# ── Matriz de amenazas ──────────────────────────────────────────────────────
# Simplificaciones (también explicadas en la página): sin clima/terreno ni
# pantallas, sin Intimidate/boosts, vida llena, ambos Pokémon de nivel 50;
# los movimientos de varios objetivos usan el modificador x0.75 de dobles
# (se asume que golpean a dos rivales); movimientos multigolpe y de potencia
# variable cuentan un solo golpe/se saltan; sin prioridad en el desempate de
# velocidad.
_THREAT_COUNT = 20
_ZERO_STAGES = {key: 0 for key in damage_calc.STAT_COLUMNS}


def _tm_speed(stats, item):
    """Velocidad efectiva (Choice Scarf incluido)."""
    mult = _ITEM_STAT_MULT.get(item, {}).get("spe", 1.0)
    return int(stats["spe"] * mult)


def _tm_best_hit(conn, atk, dfn, moves):
    """Mejor movimiento de `atk` contra `dfn` (el de mayor daño máximo).
    Devuelve dict con move, pct_max/pct_min, ko_n/ko_pct/ko_label/ko_turns,
    o None si ningún movimiento hace daño (todos inmunes o sin ataques)."""
    best = None
    field = {"spread": True}
    for move in moves:
        calc = _calc_move_damage(conn, move, atk, dfn, field)
        if calc["immune"]:
            continue
        top = max(calc["rolls"])
        if best is None or top > best["top"]:
            best = {"top": top, "bottom": min(calc["rolls"]), "rolls": calc["rolls"], "move": move,
                    "spread": _is_spread_move(move)}
    if best is None:
        return None
    hp = dfn["stats"]["hp"]
    n, pct = damage_calc.nhko_prob(best["rolls"], hp)
    if n is None:
        label, turns = tr("6+ hits"), 7
    else:
        suffix = "OHKO" if n == 1 else f"{n}HKO"
        label = suffix if pct >= 100.0 else tr("%(pct)s%% %(ko)s", pct=f"{pct:g}", ko=suffix)
        turns = n if pct >= 50.0 else n + 1  # "más probable que no" cuenta como el siguiente
    return {
        "move": best["move"]["name"].replace("-", " ").title(),
        "spread": best["spread"],
        "pct_max": round(best["top"] / hp * 100, 1),
        "pct_min": round(best["bottom"] / hp * 100, 1),
        "ko_label": label, "ko_n": n, "ko_turns": turns,
    }


def _build_threat_matrix(conn, members, n_threats=_THREAT_COUNT):
    """Calcula la matriz miembros x amenazas. Devuelve dict con `period`,
    `threats`, `rows` (uno por miembro, con `cells`) y `summary`; o None si no
    hay datos de Smogon con detalle."""
    period = smogon_stats._detail_period(conn, None, 1)
    if not period:
        return None
    top = smogon_stats.top_usage(conn, regulation=period["regulation"], limit=n_threats * 2,
                              month=period["month"])
    move_cache, type_cache = {}, {}

    def get_move(name):
        key = name.strip().lower().replace(" ", "-")
        if key not in move_cache:
            move_cache[key] = conn.execute("SELECT * FROM moves WHERE name = ?", (key,)).fetchone()
        return move_cache[key]

    def get_types(pid):
        if pid not in type_cache:
            type_cache[pid] = _pokemon_types(conn, pid)
        return type_cache[pid]

    def attacks(move_names):
        found = []
        for name in move_names:
            move = get_move(name)
            if move is not None and move["damage_class"] != "status" and _calc_power(move):
                found.append(move)
        return found

    threats = []
    for entry in top:
        st = smogon_stats.pokemon_stats(conn, entry["pokemon_id"], period["regulation"])
        row = conn.execute("SELECT * FROM pokemon WHERE id = ?", (entry["pokemon_id"],)).fetchone()
        if st is None or row is None:
            continue
        if st["spreads"]:
            sp = st["spreads"][0]
            nature, pe = sp["nature"], sp["sp"]
        else:
            nature, pe = "hardy", {k: 0 for k in damage_calc.STAT_COLUMNS}
        pstats = damage_calc.calc_all_stats(
            row, {k: v * PE_TO_EV for k, v in pe.items()}, _normalize_spread(None, 31), nature, 50)
        ability = _normalize_ability(st["abilities"][0]["name"]) if st["abilities"] else ""
        item = _normalize_item(st["items"][0]["name"]) if st["items"] else ""
        move_objs = []
        for m in st["moves"]:
            for mv in attacks([m["name"]]):
                move_objs.append(mv)
            if len(move_objs) == 4:
                break
        threats.append({
            "name": row["name"], "sprite": row["sprite_url"], "usage_pct": entry["usage_pct"],
            "spread": st["spreads"][0]["name"] if st["spreads"] else "", "ability": ability,
            "item": item, "moves": move_objs, "move_labels": [m["name"].replace("-", " ").title() for m in move_objs],
            "mon": {"name": row["name"], "types": get_types(row["id"]), "stats": pstats,
                    "stages": dict(_ZERO_STAGES), "level": 50, "ability": ability, "item": item},
            "speed": _tm_speed(pstats, item),
        })
        if len(threats) == n_threats:
            break

    rows = []
    for member in members:
        pokemon = member["pokemon"]
        evs = {k: v * PE_TO_EV for k, v in member["evs"].items()}
        mstats = damage_calc.calc_all_stats(pokemon, evs, member["ivs"], member["nature"], member["level"])
        ability = _normalize_ability(member["ability"])
        item = _normalize_item(member["item"])
        mon = {"name": pokemon["name"], "types": get_types(pokemon["id"]), "stats": mstats,
               "stages": dict(_ZERO_STAGES), "level": member["level"], "ability": ability, "item": item}
        my_moves = attacks(member["moves"])
        my_speed = _tm_speed(mstats, item)
        cells = []
        for threat in threats:
            out = _tm_best_hit(conn, mon, threat["mon"], my_moves)
            back = _tm_best_hit(conn, threat["mon"], mon, threat["moves"])
            ours, theirs = (out["ko_turns"] if out else 99), (back["ko_turns"] if back else 99)
            faster = my_speed > threat["speed"]
            tie = my_speed == threat["speed"]
            if ours < theirs:
                verdict = "win"
            elif ours > theirs:
                verdict = "lose"
            elif tie:
                verdict = "even"
            else:
                verdict = "win" if faster else "lose"
            cells.append({
                "out": out, "back": back, "verdict": verdict,
                "faster": faster, "tie": tie, "speed_us": my_speed, "speed_them": threat["speed"],
                # Viento Cola (nuestro lado) y Trick Room, solo como nota
                "tailwind_faster": my_speed * 2 > threat["speed"],
                "trick_room_faster": my_speed < threat["speed"],
            })
        rows.append({"member": member, "speed": my_speed, "cells": cells, "no_attacks": not my_moves})

    summary = []
    for i, threat in enumerate(threats):
        verdicts = [r["cells"][i]["verdict"] for r in rows]
        wins, losses = verdicts.count("win"), verdicts.count("lose")
        scary = sum(1 for r in rows if (r["cells"][i]["back"] or {}).get("ko_turns", 99) == 1)
        status = None
        if rows and wins == 0:
            status = "unanswered"
        elif rows and wins == 1 and losses >= len(rows) - 2:
            status = "weak"
        summary.append({"threat": threat, "wins": wins, "losses": losses, "ohko_us": scary, "status": status})
    return {"period": period, "threats": threats, "rows": rows,
            "summary": summary, "problems": [s for s in summary if s["status"]]}


@app.route("/mis-equipos/<int:team_id>/amenazas")
@login_required
def mi_equipo_amenazas(team_id):
    """Matriz de amenazas: cada miembro del equipo guardado frente a los 20
    Pokémon más usados de la regulación más reciente con datos de Smogon."""
    conn = get_db()
    team = _load_my_team(conn, team_id)
    if team is None:
        abort(404)
    matrix = _build_threat_matrix(conn, team["members"]) if team["members"] else None
    return render_template("mi_equipo_amenazas.html", team=team, matrix=matrix)


@app.route("/mis-equipos/<int:team_id>/editar", methods=["GET", "POST"])
@login_required
def mi_equipo_editar(team_id):
    conn = get_db()
    team = _load_my_team(conn, team_id)
    if team is None:
        abort(404)

    errors = []
    if request.method == "POST":
        name, members, errors = _parse_team_form(conn, request.form)
        if not errors:
            conn.execute("UPDATE my_teams SET name = ? WHERE id = ?", (name, team_id))
            _save_team_members(conn, team_id, members)
            return redirect(url_for("mi_equipo_detail", team_id=team_id))
        prefill = _team_form_prefill(form=request.form)
    else:
        prefill = _team_form_prefill(team=team)

    return render_template(
        "mi_equipo_form.html",
        team=team,
        prefill=prefill,
        errors=errors,
        natures=sorted(damage_calc.NATURES.keys()),
        stat_spread_labels=STAT_SPREAD_LABELS,
        slots=range(1, 7),
    )


@app.route("/mis-equipos/<int:team_id>/eliminar", methods=["POST"])
@login_required
def mi_equipo_eliminar(team_id):
    conn = get_db()
    conn.execute("DELETE FROM my_team_members WHERE team_id = ?", (team_id,))
    conn.execute("DELETE FROM my_teams WHERE id = ?", (team_id,))
    conn.commit()
    return redirect(url_for("mis_equipos"))


@app.route("/mis-equipos/<int:team_id>/notas", methods=["POST"])
@login_required
def mi_equipo_notas(team_id):
    conn = get_db()
    if conn.execute("SELECT id FROM my_teams WHERE id = ?", (team_id,)).fetchone() is None:
        abort(404)
    notes = request.form.get("notes", "")
    conn.execute("UPDATE my_teams SET notes = ? WHERE id = ?", (notes, team_id))
    conn.commit()
    return redirect(url_for("mi_equipo_detail", team_id=team_id))


@app.route("/mis-equipos/<int:team_id>/lead-notes", methods=["POST"])
@login_required
def mi_equipo_lead_notes(team_id):
    conn = get_db()
    if conn.execute("SELECT id FROM my_teams WHERE id = ?", (team_id,)).fetchone() is None:
        abort(404)
    lead_notes = request.form.get("lead_notes", "")
    conn.execute("UPDATE my_teams SET lead_notes = ? WHERE id = ?", (lead_notes, team_id))
    conn.commit()
    rival_args = {f"rival{i}": request.form.get(f"rival{i}", "") for i in range(1, 7)}
    return redirect(url_for("mi_equipo_detail", team_id=team_id, **{k: v for k, v in rival_args.items() if v}))


@app.route("/mis-equipos/<int:team_id>/lead-save", methods=["POST"])
@login_required
def mi_equipo_lead_save(team_id):
    import json as _json
    conn = get_db()
    if conn.execute("SELECT id FROM my_teams WHERE id = ?", (team_id,)).fetchone() is None:
        abort(404)
    rival_names = [request.form.get(f"rival{i}", "").strip() for i in range(1, 7)]
    lead_a = request.form.get("lead_a", "").strip()
    lead_b = request.form.get("lead_b", "").strip()
    if lead_a and lead_b:
        conn.execute(
            "INSERT INTO lead_decisions (team_id, rival_names, lead_a, lead_b) VALUES (?, ?, ?, ?)",
            (team_id, _json.dumps([r for r in rival_names if r]), lead_a, lead_b),
        )
        conn.commit()
    return redirect(url_for("mi_equipo_detail", team_id=team_id))


@app.route("/mis-equipos/<int:team_id>/lead-delete/<int:decision_id>", methods=["POST"])
@login_required
def mi_equipo_lead_delete(team_id, decision_id):
    conn = get_db()
    conn.execute("DELETE FROM lead_decisions WHERE id = ? AND team_id = ?", (decision_id, team_id))
    conn.commit()
    return redirect(url_for("mi_equipo_detail", team_id=team_id))


@app.route("/mis-equipos/<int:team_id>/lead-edit/<int:decision_id>", methods=["POST"])
@login_required
def mi_equipo_lead_edit(team_id, decision_id):
    conn = get_db()
    if conn.execute("SELECT id FROM lead_decisions WHERE id = ? AND team_id = ?", (decision_id, team_id)).fetchone() is None:
        abort(404)
    lead_a = request.form.get("lead_a", "").strip()
    lead_b = request.form.get("lead_b", "").strip()
    if lead_a and lead_b:
        conn.execute("UPDATE lead_decisions SET lead_a = ?, lead_b = ? WHERE id = ?", (lead_a, lead_b, decision_id))
        conn.commit()
    return redirect(url_for("mi_equipo_detail", team_id=team_id))


@app.route("/mis-equipos/<int:team_id>/lead-note/<int:decision_id>", methods=["POST"])
@login_required
def mi_equipo_lead_note(team_id, decision_id):
    conn = get_db()
    if conn.execute("SELECT id FROM lead_decisions WHERE id = ? AND team_id = ?", (decision_id, team_id)).fetchone() is None:
        abort(404)
    notes = request.form.get("notes", "")
    conn.execute("UPDATE lead_decisions SET notes = ? WHERE id = ?", (notes, decision_id))
    conn.commit()
    return redirect(url_for("mi_equipo_detail", team_id=team_id))


@app.route("/objetos")
def objetos():
    conn = get_db()
    q = request.args.get("q", "").strip()
    page = max(1, _int_arg(request.args, "page", 1, 1, 9999))
    per_page = 60

    where_parts, params = [], []
    if q:
        where_parts.append("(name LIKE ? OR display_name LIKE ? OR display_name_es LIKE ?)")
        params += [f"%{q}%", f"%{q}%", f"%{q}%"]

    where = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    total = conn.execute(f"SELECT COUNT(*) FROM items {where}", params).fetchone()[0]
    offset = (page - 1) * per_page
    rows = conn.execute(
        f"SELECT * FROM items {where} "
        f"ORDER BY COALESCE({'display_name_es' if current_lang_is_es() else 'NULL'}, display_name, name) LIMIT ? OFFSET ?",
        params + [per_page, offset],
    ).fetchall()

    return render_template(
        "objetos.html",
        items=rows,
        q=q,
        page=page,
        total_pages=max(1, -(-total // per_page)),
        total=total,
    )


POKEDEX_PAGE_SIZE = 48
_POKEDEX_STATS = ("hp", "atk", "def", "spa", "spd", "spe")
_POKEDEX_STAT_COLS = {"hp": "hp", "atk": "attack", "def": "defense", "spa": "special_attack",
                      "spd": "special_defense", "spe": "speed"}


def _page_numbers(page, pages, window=2):
    """Páginas a mostrar en la paginación: 1, ventana alrededor de la actual y
    la última; None marca un hueco ('...')."""
    wanted = sorted({1, pages} | set(range(max(1, page - window), min(pages, page + window) + 1)))
    out, prev = [], 0
    for n in wanted:
        if n - prev > 1:
            out.append(None)
        out.append(n)
        prev = n
    return out


def _clean_args(args, drop=("page",)):
    """Argumentos de la URL no vacíos (sin `page`), para reconstruir enlaces."""
    return {k: v for k, v in args.items() if v and k not in drop}


@app.route("/pokedex")
def pokedex():
    """Pokédex con filtros y orden en el servidor (la lista completa pesaba
    ~580 KB): nombre, tipo, resistencia, movimientos que aprende, stats
    mínimas; 48 por página."""
    conn = get_db()
    args = request.args

    # "champions" (metavgc.com) y "replica" (Victory Road) son equipos de
    # torneo reales con team_id; "championsvgc2026" son estadísticas de uso
    # agregadas sin equipo asociado, así que no cuentan aquí.
    total_teams = conn.execute(
        "SELECT COUNT(DISTINCT team_id) FROM competitive_sets WHERE format IN ('champions', 'replica')"
    ).fetchone()[0] or 1

    usage_map = {
        r["pokemon_id"]: round(r["cnt"] * 100.0 / total_teams, 1)
        for r in conn.execute(
            """SELECT pokemon_id, COUNT(DISTINCT team_id) AS cnt
               FROM competitive_sets WHERE format IN ('champions', 'replica') GROUP BY pokemon_id"""
        ).fetchall()
    }

    rows = conn.execute(
        """SELECT p.id, p.name, p.sprite_url,
                  p.hp, p.attack, p.defense, p.special_attack, p.special_defense, p.speed,
                  GROUP_CONCAT(t.name, '/') AS types
           FROM pokemon p
           LEFT JOIN pokemon_types pt ON pt.pokemon_id = p.id
           LEFT JOIN types t ON t.id = pt.type_id
           GROUP BY p.id
           ORDER BY p.id"""
    ).fetchall()

    all_types = [r["name"] for r in conn.execute("SELECT name FROM types WHERE name != 'stellar' ORDER BY name")]

    # Filtros
    q = args.get("q", "").strip().lower().replace(" ", "-")
    type_f = args.get("type", "")
    resist_f = args.get("resist", "")
    move_slugs = [args.get(f"m{i}", "").strip().lower().replace(" ", "-") for i in range(1, 5)]
    move_slugs = [m for m in move_slugs if m]
    min_stats = {k: _int_arg(args, f"min_{k}", 0, 0, 255) for k in _POKEDEX_STATS}

    learn_ids = None
    for slug in move_slugs:
        ids = {r["pokemon_id"] for r in conn.execute(
            "SELECT pm.pokemon_id FROM pokemon_moves pm JOIN moves m ON m.id = pm.move_id WHERE m.name = ?",
            (slug,))}
        learn_ids = ids if learn_ids is None else learn_ids & ids

    eff = {}
    if resist_f:
        for r in conn.execute(
            """SELECT a.name AS atk, d.name AS dfn, te.multiplier FROM type_effectiveness te
               JOIN types a ON a.id = te.attacking_type_id JOIN types d ON d.id = te.defending_type_id
               WHERE a.name = ?""", (resist_f,)):
            eff[r["dfn"]] = r["multiplier"]

    pokemon = []
    for r in rows:
        types = r["types"].split("/") if r["types"] else []
        if q and q not in r["name"]:
            continue
        if type_f and type_f not in types:
            continue
        if resist_f:
            mult = 1.0
            for t in types:
                mult *= eff.get(t, 1.0)
            if mult >= 1:
                continue
        if learn_ids is not None and r["id"] not in learn_ids:
            continue
        if any(v and (r[_POKEDEX_STAT_COLS[k]] or 0) < v for k, v in min_stats.items()):
            continue
        d = dict(r)
        d["usage_pct"] = usage_map.get(r["id"], 0.0)
        d["bst"] = sum((r[c] or 0) for c in _POKEDEX_STAT_COLS.values())
        pokemon.append(d)

    sort = args.get("sort", "usage")
    sort_keys = {
        "name": lambda p: p["name"], "id": lambda p: p["id"], "bst": lambda p: -p["bst"],
        "usage": lambda p: (-p["usage_pct"], p["name"]),
        **{k: (lambda c: lambda p: -(p[c] or 0))(c) for k, c in _POKEDEX_STAT_COLS.items()},
    }
    if sort not in sort_keys:
        sort = "usage"
    pokemon.sort(key=sort_keys[sort])

    total = len(pokemon)
    pages = max(1, -(-total // POKEDEX_PAGE_SIZE))
    page = _int_arg(args, "page", 1, 1, pages)
    start = (page - 1) * POKEDEX_PAGE_SIZE

    return render_template(
        "pokedex.html",
        pokemon=pokemon[start:start + POKEDEX_PAGE_SIZE],
        total=total, page=page, pages=pages, page_numbers=_page_numbers(page, pages),
        all_types=all_types, qargs=_clean_args(args), sort=sort, q=args.get("q", ""),
        type_f=type_f, resist_f=resist_f, min_stats=min_stats,
        move_values=[args.get(f"m{i}", "") for i in range(1, 5)],
    )


def _mega_display_to_slug(name):
    """'Mega Salamence' -> 'salamence-mega'; 'Mega Absol Z' -> 'absol-mega-z'."""
    words = name.replace("Mega ", "", 1).split()
    if words and words[-1] in ("X", "Y", "Z"):
        suffix = words.pop().lower()
        return "-".join(w.lower() for w in words) + f"-mega-{suffix}"
    return "-".join(w.lower() for w in words) + "-mega"


_CHART_COLORS = ["#e53935", "#1e88e5", "#43a047", "#fb8c00", "#8e24aa",
                 "#00acc1", "#6d4c41", "#d81b60", "#7cb342", "#5c6bc0"]


def _usage_trend_chart(conn, per_reg=5, max_series=10):
    """Datos para el gráfico SVG de uso mes a mes (Smogon, ladder bo1 >=1760)
    de los pokémon más usados de cada regulación. Devuelve None sin datos.
    El eje X son los periodos (mes, regulación): un mes con cambio de
    regulación ocupa dos posiciones. Las coordenadas ya vienen calculadas."""
    periods = [dict(r) for r in conn.execute(
        """SELECT month, regulation FROM smogon_formats
           WHERE best_of = 1 AND cutoff = ? AND regulation IS NOT NULL
           ORDER BY month, regulation""", (smogon_stats.DEFAULT_CUTOFF,))]
    if not periods:
        return None
    regs = sorted({p_["regulation"] for p_ in periods})
    chosen, seen = [], set()
    for code in regs:
        for row in smogon_stats.top_usage(conn, code, limit=per_reg):
            if row["pokemon_id"] not in seen and len(chosen) < max_series:
                seen.add(row["pokemon_id"])
                chosen.append(row)
    W, H, ml, mr, mt, mb = 900, 380, 44, 16, 20, 64
    n = len(periods)
    xs = [ml + (W - ml - mr) * (i / (n - 1) if n > 1 else 0.5) for i in range(n)]
    index = {(p_["month"], p_["regulation"]): i for i, p_ in enumerate(periods)}
    trends = {row["pokemon_id"]: smogon_stats.usage_trend(conn, row["pokemon_id"]) for row in chosen}
    top_val = max((t["usage_pct"] for tr in trends.values() for t in tr), default=10)
    ymax = max(10, -(-int(top_val) // 10) * 10)

    def ypos(v):
        return mt + (H - mt - mb) * (1 - v / ymax)

    series = []
    for i, row in enumerate(chosen):
        pts = {index[(t["month"], t["regulation"])]: t for t in trends[row["pokemon_id"]]
               if (t["month"], t["regulation"]) in index}
        segments, cur = [], []
        for k in range(n):
            if k in pts:
                cur.append(k)
            elif cur:
                segments.append(cur)
                cur = []
        if cur:
            segments.append(cur)
        series.append({
            "name": row["name"], "color": _CHART_COLORS[i % len(_CHART_COLORS)],
            "lines": [" ".join(f"{xs[k]:.1f},{ypos(pts[k]['usage_pct']):.1f}" for k in seg)
                      for seg in segments],
            "dots": [{"x": round(xs[k], 1), "y": round(ypos(t["usage_pct"]), 1),
                      "tip": f"{row['name'].replace('-', ' ').title()} - {periods[k]['month']} "
                             f"({periods[k]['regulation']}): {t['usage_pct']:.1f}%"}
                     for k, t in sorted(pts.items())],
        })
    # Bandas por regulación y marcas de transición entre ellas.
    bands = []
    for code in regs:
        idx = [i for i, p_ in enumerate(periods) if p_["regulation"] == code]
        bands.append({"code": code, "x1": round(xs[idx[0]], 1), "x2": round(xs[idx[-1]], 1)})
    boundaries = []
    for a_, b_ in zip(bands, bands[1:]):
        boundaries.append(round((a_["x2"] + b_["x1"]) / 2, 1))
    return {
        "width": W, "height": H, "left": ml, "right": W - mr, "top": mt, "bottom": H - mb,
        "xticks": [{"x": round(xs[i], 1), "label": p_["month"], "reg": p_["regulation"]}
                   for i, p_ in enumerate(periods)],
        "yticks": [{"y": round(ypos(v), 1), "label": f"{v}%"} for v in range(0, ymax + 1, max(5, ymax // 5))],
        "series": series, "bands": bands, "boundaries": boundaries,
    }


@app.route("/history")
def history():
    conn = get_db()

    winner_ids = [
        r["id"] for r in conn.execute(
            "SELECT id FROM teams WHERE placement IN ('1st', 'Champion') ORDER BY id"
        ).fetchall()
    ]
    winners = _load_teams(conn, team_ids=winner_ids)
    winners.sort(key=lambda t: (t["tournament"] or "", t["placement"] != "Champion", t["id"]))

    regulations = []
    for r in conn.execute("SELECT * FROM regulations ORDER BY order_index DESC").fetchall():
        megas = []
        for display_name in json.loads(r["new_megas"]):
            slug = _mega_display_to_slug(display_name)
            exists = conn.execute("SELECT 1 FROM pokemon WHERE name = ?", (slug,)).fetchone()
            megas.append({"name": gamenames.label("pokemon", slug, display_name) if exists else display_name,
                          "slug": slug if exists else None})
        regulations.append({
            "code": r["code"],
            "date_start": r["date_start"],
            "date_end": r["date_end"],
            "description": r["description"],
            "pokemon_additions_count": r["pokemon_additions_count"],
            "new_megas": megas,
            "new_items": json.loads(r["new_items"]),
            "tournaments": json.loads(r["tournaments"]),
        })

    # Cambios de movimientos en Champions: los de solo-PP (el mod recorta a 20
    # el PP de casi todo) van aparte para no tapar los buffs/nerfs de verdad.
    balance_changes, pp_only_changes = [], []
    for rows in _load_move_changes(conn).values():
        if all(c["field"] == "pp" for c in rows):
            pp_only_changes.extend(rows)
        else:
            balance_changes.extend(rows)
    balance_changes.sort(key=lambda c: (c["move"], c["field"]))
    pp_only_changes.sort(key=lambda c: c["move"])

    return render_template(
        "history.html", winners=winners, regulations=regulations,
        balance_changes=balance_changes, pp_only_changes=pp_only_changes,
        balance_move_count=len({c["move"] for c in balance_changes}),
        trend_chart=_usage_trend_chart(conn),
        reg_changes=_load_regulation_changes(conn),
    )


MOVES_PAGE_SIZE = 100


@app.route("/moves-list")
def moves_list():
    """Lista de movimientos paginada en el servidor (300 KB en una sola
    página): filtro por nombre, 100 por página."""
    conn = get_db()
    q = request.args.get("q", "").strip().lower().replace(" ", "-")
    sql = """SELECT m.id, m.name, t.name AS type_name, m.damage_class,
                    m.power, m.accuracy, m.pp, m.priority,
                    m.short_effect, m.effect, m.flavor_es,
                    EXISTS(SELECT 1 FROM move_changes mc WHERE mc.move_id = m.id) AS changed
             FROM moves m
             LEFT JOIN types t ON t.id = m.type_id
             WHERE """ + _LEARNABLE_MOVE_SQL
    params = []
    if q:
        sql += " AND m.name LIKE ?"
        params.append(f"%{q}%")
    rows = conn.execute(sql + " ORDER BY m.name", params).fetchall()
    total = len(rows)
    pages = max(1, -(-total // MOVES_PAGE_SIZE))
    page = _int_arg(request.args, "page", 1, 1, pages)
    start = (page - 1) * MOVES_PAGE_SIZE
    return render_template(
        "moves_list.html", moves=rows[start:start + MOVES_PAGE_SIZE], total=total, page=page,
        pages=pages, page_numbers=_page_numbers(page, pages), q=request.args.get("q", ""),
        qargs=_clean_args(request.args),
    )


def main():
    app.run(debug=True, host="0.0.0.0")


if __name__ == "__main__":
    main()
