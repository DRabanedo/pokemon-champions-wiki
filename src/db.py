"""Conexión y esquema de la base de datos SQLite del proyecto."""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "pokedex.db"

# Las tablas del usuario (my_teams, my_team_members, global_notes,
# lead_decisions, saved_calculations, user_sets) NO van aquí: viven en user.db
# (ver src/user_db.py). pokedex.db es 100% regenerable y se sobrescribe al
# desplegar, así que nada del usuario puede depender de ella.
SCHEMA = """
CREATE TABLE IF NOT EXISTS types (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS type_effectiveness (
    attacking_type_id INTEGER NOT NULL,
    defending_type_id INTEGER NOT NULL,
    multiplier REAL NOT NULL,
    PRIMARY KEY (attacking_type_id, defending_type_id)
);

CREATE TABLE IF NOT EXISTS abilities (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    effect TEXT,
    short_effect TEXT,
    generation TEXT
);

-- Naturalezas (PokeAPI): solo sirven para el nombre en español (name_es).
CREATE TABLE IF NOT EXISTS natures (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    name_es TEXT
);

CREATE TABLE IF NOT EXISTS moves (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    type_id INTEGER,
    power INTEGER,
    pp INTEGER,
    accuracy INTEGER,
    priority INTEGER,
    damage_class TEXT,
    effect TEXT,
    short_effect TEXT,
    generation TEXT,
    target TEXT,
    flags TEXT,
    secondaries TEXT,
    multihit TEXT,
    will_crit INTEGER
);

-- Especies legales en Pokémon Champions según Showdown (id de Showdown, p.ej.
-- "charizardmegax"). prune_roster.py conserva cualquier pokémon que esté aquí,
-- así el roster sigue solo a las regulaciones nuevas sin tocar listas a mano.
CREATE TABLE IF NOT EXISTS champions_pokemon (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

-- Objetos legales en Pokémon Champions según Showdown (id de Showdown, sin
-- guiones). prune_items.py conserva cualquier objeto que esté aquí.
CREATE TABLE IF NOT EXISTS champions_items (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

-- Cambios de movimientos de Pokémon Champions respecto a Gen 9 base (fuente:
-- Pokémon Showdown, ver populate_showdown.py). Se reconstruye en cada refresco.
CREATE TABLE IF NOT EXISTS move_changes (
    move_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    base_value TEXT,
    champions_value TEXT,
    PRIMARY KEY (move_id, field)
);

-- Cambios entre la regulación anterior y la actual según Showdown (mods
-- distintos, ver populate_showdown.py). Se reconstruye en cada refresco.
--   kind='move'     subject=movimiento (slug)  field=campo   before/after=valor
--   kind='item'     subject=objeto (slug)      field='legal' before/after=legal|illegal
--   kind='learnset' subject=pokémon (slug)     field=added|removed  after/before=movimientos (slugs, coma)
CREATE TABLE IF NOT EXISTS regulation_changes (
    kind TEXT NOT NULL,
    subject TEXT NOT NULL,
    field TEXT NOT NULL,
    before TEXT,
    after TEXT,
    from_reg TEXT NOT NULL,
    to_reg TEXT NOT NULL,
    PRIMARY KEY (kind, subject, field, from_reg, to_reg)
);

CREATE TABLE IF NOT EXISTS pokemon_species (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    generation TEXT,
    capture_rate INTEGER,
    base_happiness INTEGER,
    is_legendary INTEGER,
    is_mythical INTEGER,
    evolves_from_species_id INTEGER,
    flavor_text TEXT,
    color TEXT,
    habitat TEXT
);

CREATE TABLE IF NOT EXISTS pokemon (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    species_id INTEGER,
    height INTEGER,
    weight INTEGER,
    base_experience INTEGER,
    hp INTEGER,
    attack INTEGER,
    defense INTEGER,
    special_attack INTEGER,
    special_defense INTEGER,
    speed INTEGER,
    sprite_url TEXT,
    is_default INTEGER,
    nfe INTEGER
);

CREATE TABLE IF NOT EXISTS pokemon_types (
    pokemon_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    slot INTEGER,
    PRIMARY KEY (pokemon_id, type_id)
);

CREATE TABLE IF NOT EXISTS pokemon_abilities (
    pokemon_id INTEGER NOT NULL,
    ability_id INTEGER NOT NULL,
    is_hidden INTEGER,
    slot INTEGER,
    PRIMARY KEY (pokemon_id, ability_id)
);

CREATE TABLE IF NOT EXISTS pokemon_moves (
    pokemon_id INTEGER NOT NULL,
    move_id INTEGER NOT NULL,
    learn_method TEXT NOT NULL,
    level_learned_at INTEGER,
    PRIMARY KEY (pokemon_id, move_id, learn_method)
);

CREATE TABLE IF NOT EXISTS competitive_sets (
    id INTEGER PRIMARY KEY,
    pokemon_id INTEGER NOT NULL,
    format TEXT NOT NULL,
    set_name TEXT NOT NULL,
    ability TEXT,
    item TEXT,
    nature TEXT,
    teratypes TEXT,
    evs TEXT,
    ivs TEXT,
    moves TEXT
);

CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY,
    format TEXT NOT NULL,
    title TEXT NOT NULL,
    source_url TEXT,
    paste_url TEXT
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    display_name TEXT,
    display_name_es TEXT,
    sprite_url TEXT,
    category TEXT,
    short_effect TEXT,
    effect TEXT
);

CREATE INDEX IF NOT EXISTS idx_items_category ON items (category);

-- Pares clave/valor del pipeline (p.ej. last_update = fecha ISO del último
-- scripts/update_all.py completo). La web la muestra en el pie de página.
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS regulations (
    code TEXT PRIMARY KEY,
    order_index INTEGER NOT NULL,
    date_start TEXT,
    date_end TEXT,
    description TEXT,
    pokemon_additions_count INTEGER,
    new_megas TEXT NOT NULL DEFAULT '[]',
    new_items TEXT NOT NULL DEFAULT '[]',
    tournaments TEXT NOT NULL DEFAULT '[]',
    source_url TEXT
);

-- Estadísticas mensuales de uso de Smogon (populate_smogon.py). Se reconstruyen
-- enteras en cada ejecución. Porcentajes ya normalizados (0-100).
CREATE TABLE IF NOT EXISTS smogon_formats (
    format TEXT NOT NULL,          -- p.ej. gen9championsvgc2026regmc
    month TEXT NOT NULL,           -- 'YYYY-MM'
    cutoff INTEGER NOT NULL,       -- 0 = todos los jugadores, 1760 = ladder alto
    regulation TEXT,               -- 'M-A'..'M-D' (regulations.code) o NULL
    best_of INTEGER NOT NULL,      -- 1 o 3 (formatos ...bo3)
    battles INTEGER,
    pokemon_count INTEGER,
    PRIMARY KEY (format, month, cutoff)
);

CREATE TABLE IF NOT EXISTS smogon_usage (
    format TEXT NOT NULL,
    month TEXT NOT NULL,
    cutoff INTEGER NOT NULL,
    regulation TEXT,
    best_of INTEGER NOT NULL,
    pokemon_id INTEGER NOT NULL,
    usage_pct REAL NOT NULL,       -- % de equipos que lo llevan
    raw_count INTEGER,
    rank INTEGER,
    PRIMARY KEY (format, month, cutoff, pokemon_id)
);

CREATE TABLE IF NOT EXISTS smogon_details (
    format TEXT NOT NULL,
    month TEXT NOT NULL,
    cutoff INTEGER NOT NULL,
    pokemon_id INTEGER NOT NULL,
    kind TEXT NOT NULL,            -- ability/item/spread/move/teammate/counter/tera
    name TEXT NOT NULL,            -- slug propio (o id de Smogon si no resolvió); spread: 'Naturaleza:hp/atk/def/spa/spd/spe'
    ref_id INTEGER,                -- teammate/counter: pokemon.id del otro pokémon
    pct REAL NOT NULL,             -- % entre los equipos que llevan a pokemon_id
    extra1 REAL,                   -- counter: puntuación de emparejamiento de Smogon
    extra2 REAL                    -- counter: % KO/cambio de Smogon
);

CREATE INDEX IF NOT EXISTS idx_smogon_usage_period ON smogon_usage (regulation, month, best_of, cutoff);
CREATE INDEX IF NOT EXISTS idx_smogon_usage_pokemon ON smogon_usage (pokemon_id);
CREATE INDEX IF NOT EXISTS idx_smogon_details_lookup ON smogon_details (pokemon_id, format, month, kind);

CREATE INDEX IF NOT EXISTS idx_pokemon_types_type ON pokemon_types (type_id);
CREATE INDEX IF NOT EXISTS idx_pokemon_abilities_ability ON pokemon_abilities (ability_id);
CREATE INDEX IF NOT EXISTS idx_pokemon_moves_move ON pokemon_moves (move_id);
CREATE INDEX IF NOT EXISTS idx_competitive_sets_pokemon ON competitive_sets (pokemon_id);
"""


def get_connection(path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def data_fingerprint(path) -> str:
    """Huella (sha256) del CONTENIDO de una pokedex.db, sin la tabla `meta`
    (fecha de la última actualización): dos ejecuciones del pipeline con los
    mismos datos de origen dan la misma huella aunque el archivo cambie.
    scheduled_update.py la usa para no volver a subir la BD si nada cambió."""
    import hashlib
    h = hashlib.sha256()
    conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT IN ('meta', 'sqlite_sequence') ORDER BY name")]
        # `teams.id` y `competitive_sets.id` son autonuméricos: cambian en cada
        # reconstrucción con los mismos datos. Se ignoran, y `team_id` se
        # sustituye por el contenido del equipo al que apunta. (El resto de
        # ids enteros son los de PokeAPI, estables.)
        team_key = {}
        if "teams" in tables:
            for r in conn.execute("SELECT * FROM teams"):
                team_key[r["id"]] = repr(tuple(r[k] for k in r.keys() if k != "id"))
        for table in tables:
            h.update(f"|table:{table}|".encode())
            rows = []
            for r in conn.execute(f'SELECT * FROM "{table}"'):
                if table in ("teams", "competitive_sets"):
                    rows.append(repr(tuple(team_key.get(r[k]) if k == "team_id" else r[k]
                                           for k in r.keys() if k != "id")))
                else:
                    rows.append(repr(tuple(r)))
            for row in sorted(rows):
                h.update(row.encode("utf-8", "replace"))
    finally:
        conn.close()
    return h.hexdigest()


def get_meta(conn: sqlite3.Connection, key: str, default=None):
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    except sqlite3.OperationalError:  # BD antigua sin tabla meta
        return default
    return row[0] if row else default


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)

    # Migración: las bases de datos creadas antes de la tabla `teams` no
    # tienen la columna `team_id` en `competitive_sets`.
    cols = [row["name"] for row in conn.execute("PRAGMA table_info(competitive_sets)")]
    if "team_id" not in cols:
        conn.execute("ALTER TABLE competitive_sets ADD COLUMN team_id INTEGER")

    # Migración: objetivo del movimiento (all-opponents, selected-pokemon...),
    # usado por la calculadora para saber si un movimiento es "spread".
    move_cols = [row["name"] for row in conn.execute("PRAGMA table_info(moves)")]
    if "target" not in move_cols:
        conn.execute("ALTER TABLE moves ADD COLUMN target TEXT")
    # Migración: flags de mecánica de Showdown (contact, sound, punch...) como
    # lista JSON; la calculadora los consulta en vez de listas escritas a mano.
    if "flags" not in move_cols:
        conn.execute("ALTER TABLE moves ADD COLUMN flags TEXT")
    # Migración: efectos secundarios de Showdown (lista JSON o NULL); la
    # calculadora los usa para Sheer Force.
    if "secondaries" not in move_cols:
        conn.execute("ALTER TABLE moves ADD COLUMN secondaries TEXT")
    # Migración: golpes múltiples de Showdown (JSON {"min","max","acc"} o NULL)
    # y "siempre crítico" (Surging Strikes...), para la calculadora de daño.
    if "multihit" not in move_cols:
        conn.execute("ALTER TABLE moves ADD COLUMN multihit TEXT")
    if "will_crit" not in move_cols:
        conn.execute("ALTER TABLE moves ADD COLUMN will_crit INTEGER")
    # Migración: "not fully evolved" de Showdown (1 = aún puede evolucionar),
    # para Eviolite en la calculadora.
    poke_cols = [row["name"] for row in conn.execute("PRAGMA table_info(pokemon)")]
    if "nfe" not in poke_cols:
        conn.execute("ALTER TABLE pokemon ADD COLUMN nfe INTEGER")

    # Migración: nombres (y descripciones) en español, de PokeAPI `names[]` /
    # `flavor_text_entries[]` con language "es". Los rellena populate.py (y
    # populate_items.py para objetos); la web cae al nombre inglés si es NULL.
    for table, columns in (
        ("types", ("name_es",)),
        ("abilities", ("name_es", "flavor_es")),
        ("moves", ("name_es", "flavor_es")),
        ("pokemon_species", ("name_es", "flavor_es")),
        ("pokemon", ("name_es",)),
        ("items", ("flavor_es",)),
    ):
        have = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for col in columns:
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_competitive_sets_team ON competitive_sets (team_id)")

    # Migración: código de réplica (para importar el equipo directamente en
    # el juego), poblado por populate_replicas.py
    team_cols = [row["name"] for row in conn.execute("PRAGMA table_info(teams)")]
    if "team_code" not in team_cols:
        conn.execute("ALTER TABLE teams ADD COLUMN team_code TEXT")

    # Migración: resultado y torneo como columnas propias (no se pueden sacar
    # del título con fiabilidad: el título mete la fecha en medio y un string
    # como "November 1st" rompe cualquier regex que busque "1st" de puesto).
    if "placement" not in team_cols:
        conn.execute("ALTER TABLE teams ADD COLUMN placement TEXT")
    if "tournament" not in team_cols:
        conn.execute("ALTER TABLE teams ADD COLUMN tournament TEXT")

    conn.commit()
