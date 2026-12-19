"""Fixtures compartidas: cliente Flask y conexión sobre la pokedex.db real."""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB_PATH = ROOT / "pokedex.db"


def pytest_collection_modifyitems(config, items):
    if not DB_PATH.exists():
        skip = pytest.mark.skip(
            reason=f"Falta {DB_PATH.name}: genérala con `python scripts/update_all.py` "
                   "o cópiala a la raíz del proyecto antes de lanzar los tests."
        )
        for item in items:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _spanish_enabled(monkeypatch):
    """El español está apagado en la web (i18n.ENABLED) pero la traducción se
    mantiene: los tests la siguen probando con los dos idiomas activos."""
    from src import i18n
    monkeypatch.setattr(i18n, "ENABLED", i18n.SUPPORTED)


@pytest.fixture(scope="session")
def client():
    from src.web import app
    app.config["TESTING"] = True
    return app.test_client()


@pytest.fixture(scope="session")
def conn():
    c = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    yield c
    c.close()
