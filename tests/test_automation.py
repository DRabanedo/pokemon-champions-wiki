"""Piezas de la actualización automática (scripts/scheduled_update.py):
descubrimiento de fuentes, commit de Showdown, huella de datos y aviso."""
import json
import sqlite3
from datetime import datetime, timedelta

import pytest

from src import db, populate_showdown
from src.populate_replicas import discover_pages


def test_victory_road_new_replica_pages_are_discovered():
    html = ('<a href="https://victoryroad.pro/champions-replica/">now</a>'
            '<a href="https://victoryroad.pro/champions-replica-m-c/">M-C</a>'
            '<a href="/champions-replica-m-d/">M-D</a>'
            '<a href="https://victoryroad.pro/champions-regulations/">regs</a>'
            '<a href="https://victoryroad.pro/champions-replica-m-c/">dup</a>')
    assert discover_pages(html) == ["/champions-replica/", "/champions-replica-m-c/", "/champions-replica-m-d/"]


def test_showdown_commit_env_then_pin_then_default(monkeypatch, tmp_path):
    pin = tmp_path / "showdown_sha.txt"
    monkeypatch.setattr(populate_showdown, "PIN_FILE", pin)
    monkeypatch.delenv("SHOWDOWN_SHA", raising=False)
    assert populate_showdown.current_sha() == populate_showdown.DEFAULT_SHOWDOWN_SHA
    pin.write_text("a" * 40)
    assert populate_showdown.current_sha() == "a" * 40
    monkeypatch.setenv("SHOWDOWN_SHA", "b" * 40)
    assert populate_showdown.current_sha() == "b" * 40
    # Nada que no sea un SHA completo (ni rutas ni texto raro en la URL de descarga).
    monkeypatch.setenv("SHOWDOWN_SHA", "../../evil")
    pin.write_text("master")
    assert populate_showdown.current_sha() == populate_showdown.DEFAULT_SHOWDOWN_SHA


def _make_db(path, rows, last_update):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE teams (id INTEGER PRIMARY KEY, title TEXT)")
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.executemany("INSERT INTO teams VALUES (?, ?)", rows)
    conn.execute("INSERT INTO meta VALUES ('last_update', ?)", (last_update,))
    conn.commit()
    conn.close()


def test_data_fingerprint_ignores_meta_and_row_order(tmp_path):
    a, b, c = tmp_path / "a.db", tmp_path / "b.db", tmp_path / "c.db"
    _make_db(a, [(1, "x"), (2, "y")], "2026-12-01")
    _make_db(b, [(2, "y"), (1, "x")], "2026-12-19")      # otro orden y otra fecha
    _make_db(c, [(1, "x"), (2, "y"), (3, "z")], "2026-12-01")  # un equipo nuevo
    assert db.data_fingerprint(a) == db.data_fingerprint(b)
    assert db.data_fingerprint(a) != db.data_fingerprint(c)


@pytest.fixture
def status_file(monkeypatch, tmp_path):
    from src import web
    path = tmp_path / "update_status.json"
    monkeypatch.setattr(web, "UPDATE_STATUS_FILE", path)
    return path


def _write_status(path, **kw):
    now = datetime.now()
    data = {"time": now.isoformat(timespec="seconds"), "ok": True, "stage": None, "detail": "",
            "deployed": "data", "changes": {"teams:champions": [63, 67]}, "log": "update-x.log",
            "last_ok": now.isoformat(timespec="seconds"), "showdown": {"sha": "c" * 40}}
    data.update(kw)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_update_status_warns_only_when_something_is_wrong(status_file):
    from src.web import update_status
    assert update_status() is None
    _write_status(status_file)
    assert update_status()["warn"] is False
    _write_status(status_file, ok=False, stage="update", last_ok=(datetime.now() - timedelta(days=1)).isoformat())
    assert update_status()["warn"] is True
    old = (datetime.now() - timedelta(days=5)).isoformat(timespec="seconds")
    _write_status(status_file, last_ok=old)
    st = update_status()
    assert st["stale"] and st["warn"] and st["days_since_ok"] == 5
    _write_status(status_file, showdown={"sha": "c" * 40, "candidate": "d" * 40, "candidate_ok": False})
    assert update_status()["showdown_rejected"] and update_status()["warn"]


def test_update_status_hidden_from_visitors(status_file):
    from src.web import app
    _write_status(status_file, ok=False, stage="update")
    html = app.test_client().get("/").get_data(as_text=True)
    assert "automatic update" not in html.lower()


def test_update_status_banner_and_card_for_admin(status_file, monkeypatch, tmp_path):
    import re
    from werkzeug.security import generate_password_hash
    from src import auth
    from src.web import app
    auth_path = tmp_path / "auth.json"
    auth_path.write_text(json.dumps({"password_hash": generate_password_hash("pw-for-tests"),
                                     "secret_key": "y" * 64}), encoding="utf-8")
    monkeypatch.setenv("AUTH_FILE", str(auth_path))
    monkeypatch.delenv("APP_PASSWORD_HASH", raising=False)
    auth._failures.clear()
    c = app.test_client()
    token = re.search(r'name="csrf_token" value="([0-9a-f]+)"', c.get("/login").get_data(as_text=True)).group(1)
    c.post("/login", data={"password": "pw-for-tests", "csrf_token": token})
    _write_status(status_file, ok=False, stage="update", detail="boom")
    assert "The last automatic update failed" in c.get("/").get_data(as_text=True)
    card = c.get("/database").get_data(as_text=True)
    assert 'id="update-status"' in card and "boom" in card and "teams:champions" in card


def test_data_fingerprint_ignores_renumbered_team_ids(tmp_path):
    """El pipeline reconstruye `teams`/`competitive_sets` en cada ejecución y
    sus ids autonuméricos cambian: eso no es un cambio de datos (si no, se
    re-desplegaría a diario sin motivo). Cambiar a qué equipo apunta un set, sí."""
    def build(path, team_ids, set_team):
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE teams (id INTEGER PRIMARY KEY, title TEXT)")
        conn.execute("CREATE TABLE competitive_sets (id INTEGER PRIMARY KEY, pokemon_id INT, team_id INT)")
        conn.executemany("INSERT INTO teams VALUES (?, ?)", [(team_ids[0], "A"), (team_ids[1], "B")])
        conn.execute("INSERT INTO competitive_sets VALUES (?, 445, ?)", (team_ids[0] * 10, set_team))
        conn.commit()
        conn.close()
    a, b, c = tmp_path / "a.db", tmp_path / "b.db", tmp_path / "c.db"
    build(a, (1, 2), 1)          # set de Garchomp en el equipo "A"
    build(b, (901, 902), 901)    # mismo contenido, ids renumerados
    build(c, (1, 2), 2)          # el set pasa al equipo "B": cambio real
    assert db.data_fingerprint(a) == db.data_fingerprint(b)
    assert db.data_fingerprint(a) != db.data_fingerprint(c)
