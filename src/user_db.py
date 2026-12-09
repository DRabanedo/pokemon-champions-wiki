"""Datos del usuario (equipos, notas, cálculos, sets manuales) en `user.db`.

Viven en un SQLite aparte de `pokedex.db` porque ésta se regenera por completo
con `scripts/update_all.py` y se sobrescribe en cada despliegue. `user.db` NO
lo toca ningún script de la pipeline ni `deploy.py` (salvo la primera vez).

La web adjunta `user.db` a la conexión de `pokedex.db` (ATTACH ... AS userdata),
así que las consultas siguen usando los nombres de tabla sin calificar. Por
eso estas tablas NO deben existir también en `pokedex.db`: una copia vacía allí
ganaría la resolución de nombres (primero `main`) y taparía los datos reales.
"""

import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ATTACH_NAME = "userdata"

USER_SCHEMA = """
CREATE TABLE IF NOT EXISTS my_teams (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    notes TEXT NOT NULL DEFAULT '',
    lead_notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS my_team_members (
    id INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL,
    slot INTEGER NOT NULL,
    pokemon_id INTEGER NOT NULL,
    item TEXT,
    ability TEXT,
    nature TEXT NOT NULL DEFAULT 'hardy',
    level INTEGER NOT NULL DEFAULT 50,
    evs TEXT NOT NULL DEFAULT '{}',
    ivs TEXT NOT NULL DEFAULT '{}',
    moves TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS global_notes (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS lead_decisions (
    id INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL,
    rival_names TEXT NOT NULL,
    lead_a TEXT NOT NULL,
    lead_b TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS saved_calculations (
    id INTEGER PRIMARY KEY,
    atk_name TEXT NOT NULL,
    def_name TEXT NOT NULL,
    results TEXT NOT NULL DEFAULT '{}',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Sets guardados a mano en /sets-input (antes: competitive_sets con
-- format='user'). Mismas columnas que competitive_sets; la web los une a los
-- sets de pokedex.db al leer (ver _sets_for_pokemon en web.py).
CREATE TABLE IF NOT EXISTS user_sets (
    id INTEGER PRIMARY KEY,
    pokemon_id INTEGER NOT NULL,
    set_name TEXT NOT NULL,
    ability TEXT,
    item TEXT,
    nature TEXT,
    teratypes TEXT NOT NULL DEFAULT '[]',
    evs TEXT,
    ivs TEXT,
    moves TEXT
);

CREATE INDEX IF NOT EXISTS idx_my_team_members_team ON my_team_members (team_id);
CREATE INDEX IF NOT EXISTS idx_lead_decisions_team ON lead_decisions (team_id);
CREATE INDEX IF NOT EXISTS idx_user_sets_pokemon ON user_sets (pokemon_id);
"""

# Tablas que migran desde pokedex.db: (nombre, columna clave).
_LEGACY_TABLES = (
    ("my_teams", "id"),
    ("my_team_members", "id"),
    ("global_notes", "key"),
    ("lead_decisions", "id"),
    ("saved_calculations", "id"),
)


def user_db_path() -> Path:
    return Path(os.environ.get("USER_DB_PATH") or ROOT / "user.db")


def get_connection(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or user_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def attach(conn: sqlite3.Connection) -> None:
    """Adjunta user.db a una conexión de pokedex.db."""
    conn.execute(f"ATTACH DATABASE ? AS {ATTACH_NAME}", (str(user_db_path()),))


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(USER_SCHEMA)
    conn.commit()


def _tables(conn, schema):
    return {r[0] for r in conn.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='table'")}


def _columns(conn, schema, table):
    return [r[1] for r in conn.execute(f"PRAGMA {schema}.table_info({table})")]


def migrate_from_pokedex(pokedex_path: Path, user_path: Path | None = None) -> dict:
    """Mueve las filas de usuario que haya en pokedex.db a user.db (idempotente).

    Copia con INSERT OR IGNORE, comprueba que cada fila origen ya está en
    destino y solo entonces borra las tablas de pokedex.db (y los sets
    `format='user'` de competitive_sets). Si no queda nada que migrar, no hace
    nada. Devuelve {tabla: filas_copiadas} (vacío si no había nada).
    """
    user_path = user_path or user_db_path()
    if not Path(pokedex_path).exists():
        return {}
    conn = sqlite3.connect(user_path)
    try:
        conn.executescript(USER_SCHEMA)
        conn.execute("ATTACH DATABASE ? AS old", (str(pokedex_path),))
        old = _tables(conn, "old")
        report = {}

        def copy(src_table, dst_table, key, where="1", extra_cols=None):
            src_cols = set(_columns(conn, "old", src_table))
            cols = [c for c in _columns(conn, "main", dst_table) if c in src_cols]
            col_list = ", ".join(cols)
            before = conn.total_changes
            conn.execute(
                f"INSERT OR IGNORE INTO main.{dst_table} ({col_list}) "
                f"SELECT {col_list} FROM old.{src_table} WHERE {where}"
            )
            report[dst_table] = conn.total_changes - before
            missing = conn.execute(
                f"SELECT COUNT(*) FROM old.{src_table} WHERE {where} AND {key} NOT IN "
                f"(SELECT {key} FROM main.{dst_table})"
            ).fetchone()[0]
            return missing == 0

        for table, key in _LEGACY_TABLES:
            if table not in old:
                continue
            if copy(table, table, key):
                conn.execute(f"DROP TABLE old.{table}")
            else:
                print(f"[user.db] AVISO: no se pudo migrar {table} entero; se deja en pokedex.db")

        if "competitive_sets" in old:
            has_user = conn.execute(
                "SELECT COUNT(*) FROM old.competitive_sets WHERE format = 'user'"
            ).fetchone()[0]
            if has_user:
                if copy("competitive_sets", "user_sets", "id", where="format = 'user'"):
                    conn.execute("DELETE FROM old.competitive_sets WHERE format = 'user'")
                else:
                    print("[user.db] AVISO: no se pudieron migrar los sets manuales; se dejan en pokedex.db")

        conn.commit()
        conn.execute("DETACH DATABASE old")
        return {k: v for k, v in report.items() if v}
    finally:
        conn.close()


def _legacy_present(pokedex_path: Path) -> bool:
    try:
        conn = sqlite3.connect(f"file:{pokedex_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return False
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if any(t in names for t, _ in _LEGACY_TABLES):
            return True
        if "competitive_sets" in names:
            return conn.execute("SELECT 1 FROM competitive_sets WHERE format = 'user' LIMIT 1").fetchone() is not None
        return False
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _repair_raw_evs(conn) -> int:
    """`my_team_members.evs` guarda Puntos de Esfuerzo (0-32, 1 PE = 8 EV),
    pero el importador de pastes guardaba antes EVs crudos (hasta 252). Convierte
    las filas con algún valor > 32. Idempotente."""
    import json
    fixed = 0
    for row_id, evs in conn.execute("SELECT id, evs FROM my_team_members").fetchall():
        try:
            spread = json.loads(evs or "{}")
        except ValueError:
            continue
        if isinstance(spread, dict) and any(isinstance(v, (int, float)) and v > 32 for v in spread.values()):
            pe = {k: min(32, round(v / 8)) for k, v in spread.items()
                  if isinstance(v, (int, float)) and round(v / 8)}
            conn.execute("UPDATE my_team_members SET evs = ? WHERE id = ?", (json.dumps(pe), row_id))
            fixed += 1
    if fixed:
        conn.commit()
    return fixed


def ensure(pokedex_path: Path) -> None:
    """Crea user.db si falta y migra datos legados de pokedex.db si los hay."""
    conn = get_connection()
    try:
        create_schema(conn)
        fixed = _repair_raw_evs(conn)
        if fixed:
            print(f"[user.db] {fixed} miembros de equipo pasados de EVs a Puntos de Esfuerzo")
    finally:
        conn.close()
    if _legacy_present(pokedex_path):
        report = migrate_from_pokedex(pokedex_path)
        if report:
            print(f"[user.db] Migrado desde pokedex.db: {report}")
