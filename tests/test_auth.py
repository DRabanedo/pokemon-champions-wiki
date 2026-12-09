"""Login, CSRF, límite de intentos, IP real y cambio de contraseña.

Cada test usa un auth.json temporal (variable AUTH_FILE), nunca el real de
instance/, y un cliente nuevo (cookies propias)."""
import json
import re

import pytest
from werkzeug.security import generate_password_hash

PASSWORD = "correct-horse-battery"


@pytest.fixture
def auth_file(tmp_path, monkeypatch):
    path = tmp_path / "auth.json"
    path.write_text(json.dumps({"password_hash": generate_password_hash(PASSWORD),
                                "secret_key": "x" * 64}), encoding="utf-8")
    monkeypatch.setenv("AUTH_FILE", str(path))
    monkeypatch.delenv("APP_PASSWORD_HASH", raising=False)
    from src import auth
    auth._failures.clear()
    yield path
    auth._failures.clear()


@pytest.fixture
def new_client():
    from src.web import app
    app.config["TESTING"] = True
    return app.test_client


def _csrf(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([0-9a-f]+)"', html).group(1)


def _login(client, password=PASSWORD, **kw):
    return client.post("/login", data={"password": password, "csrf_token": _csrf(client)}, **kw)


def test_login_wrong_then_right(auth_file, new_client):
    c = new_client()
    assert _login(c, "nope").status_code == 401
    assert c.get("/mis-equipos").status_code == 302
    assert _login(c).status_code == 302
    assert c.get("/mis-equipos").status_code == 200


def test_private_pages_need_login(auth_file, new_client):
    c = new_client()
    for path in ("/mis-equipos", "/sets-input", "/database", "/cuenta/contrasena"):
        resp = c.get(path)
        assert resp.status_code == 302 and "/login" in resp.headers["Location"], path


def test_post_without_login_is_rejected(auth_file, new_client):
    c = new_client()
    resp = c.post("/mis-equipos/notas", data={"notes": "x"})
    assert resp.status_code == 303 and "/login" in resp.headers["Location"]


def test_post_without_csrf_is_rejected(auth_file, new_client):
    c = new_client()
    _login(c)
    assert c.post("/mis-equipos/notas", data={"notes": "x"}).status_code == 400
    assert c.post("/mis-equipos/notas", data={"notes": "x", "csrf_token": "0" * 64}).status_code == 400


def test_lockout_after_repeated_failures(auth_file, new_client):
    from src import auth
    c = new_client()
    for _ in range(auth.MAX_FAILURES - 1):
        assert _login(c, "nope").status_code == 401
    assert _login(c, "nope").status_code == 429
    # Bloqueado: ni la contraseña correcta entra.
    assert _login(c).status_code == 429


def test_lockout_is_per_real_ip(auth_file, new_client):
    """Detrás del proxy (peer privado) cuenta X-Real-IP: bloquear a un visitante
    no bloquea a otro."""
    from src import auth
    c = new_client()
    for _ in range(auth.MAX_FAILURES):
        _login(c, "nope", headers={"X-Real-IP": "203.0.113.7"})
    assert _login(c, "nope", headers={"X-Real-IP": "203.0.113.7"}).status_code == 429
    assert _login(c, headers={"X-Real-IP": "198.51.100.9"}).status_code == 302


def test_client_ip_trusts_headers_only_from_private_peer(new_client):
    from src import auth
    from src.web import app
    with app.test_request_context("/", headers={"X-Real-IP": "203.0.113.7"},
                                  environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        assert auth.client_ip() == "203.0.113.7"
    with app.test_request_context("/", headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.8"},
                                  environ_base={"REMOTE_ADDR": "10.0.0.5"}):
        assert auth.client_ip() == "203.0.113.8"
    with app.test_request_context("/", headers={"X-Real-IP": "203.0.113.7"},
                                  environ_base={"REMOTE_ADDR": "8.8.8.8"}):
        assert auth.client_ip() == "8.8.8.8"
    with app.test_request_context("/", headers={"X-Real-IP": "not-an-ip"},
                                  environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        assert auth.client_ip() == "127.0.0.1"


@pytest.mark.parametrize("target", ["https://evil.example/", "//evil.example/", "/\\evil.example"])
def test_login_next_offsite_is_ignored(auth_file, new_client, target):
    c = new_client()
    resp = c.post("/login", data={"password": PASSWORD, "csrf_token": _csrf(c), "next": target})
    assert resp.status_code == 302
    assert resp.headers["Location"] in ("/", "http://localhost/")


def test_change_password(auth_file, new_client):
    c, other = new_client(), new_client()
    _login(c)
    _login(other)
    assert other.get("/mis-equipos").status_code == 200

    def change(current, new, confirm):
        return c.post("/cuenta/contrasena", data={
            "csrf_token": _csrf(c, "/cuenta/contrasena"), "current_password": current,
            "new_password": new, "confirm_password": confirm})

    assert change("wrong", "brand-new-pass", "brand-new-pass").status_code == 400
    assert change(PASSWORD, "short", "short").status_code == 400
    assert change(PASSWORD, "brand-new-pass", "different-pass").status_code == 400
    resp = change(PASSWORD, "brand-new-pass", "brand-new-pass")
    assert resp.status_code == 200

    # La sesión que cambió la contraseña sigue; la otra queda cerrada.
    assert c.get("/mis-equipos").status_code == 200
    assert other.get("/mis-equipos").status_code == 302
    # La vieja ya no entra, la nueva sí; la clave de sesión se conserva.
    fresh = new_client()
    assert _login(fresh).status_code == 401
    assert _login(fresh, "brand-new-pass").status_code == 302
    assert json.loads(auth_file.read_text(encoding="utf-8"))["secret_key"] == "x" * 64


def test_change_password_disabled_when_env_managed(auth_file, new_client, monkeypatch):
    c = new_client()
    _login(c)
    monkeypatch.setenv("APP_PASSWORD_HASH", json.loads(auth_file.read_text())["password_hash"])
    before = auth_file.read_text()
    resp = c.post("/cuenta/contrasena", data={
        "csrf_token": _csrf(c, "/cuenta/contrasena"), "current_password": PASSWORD,
        "new_password": "brand-new-pass", "confirm_password": "brand-new-pass"})
    assert resp.status_code == 200
    assert "APP_PASSWORD_HASH" in resp.get_data(as_text=True)
    assert auth_file.read_text() == before
