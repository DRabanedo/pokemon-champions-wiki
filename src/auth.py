"""Inicio de sesión (una sola contraseña de administrador) y protección CSRF.

Configuración: `instance/auth.json` ({"password_hash": ..., "secret_key": ...},
se crea con `python scripts/set_password.py`) o las variables de entorno
APP_PASSWORD_HASH / APP_SECRET_KEY, que tienen prioridad sobre el archivo.
Sin configuración nadie puede entrar y la web queda de solo lectura.

Reglas de acceso (ver `before_request` más abajo):
  - Todo lo que no sea POST/PUT/PATCH/DELETE es público, salvo los prefijos de
    PRIVATE_PREFIXES (Mis equipos, sets manuales, Database), que exigen login
    también para verse.
  - TODA petición que modifica (POST...) exige login y token CSRF, aunque la
    vista olvide `@login_required`: así una ruta nueva no queda abierta por
    accidente.
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import threading
import time
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse

from flask import abort, jsonify, redirect, render_template, request, session, url_for
from flask.sessions import SecureCookieSessionInterface
from werkzeug.security import check_password_hash, generate_password_hash

from .i18n import translate as tr

log = logging.getLogger(__name__)

INSTANCE_DIR = Path(__file__).resolve().parent.parent / "instance"
AUTH_FILE = INSTANCE_DIR / "auth.json"

# Páginas que requieren login incluso para verlas (prefijo de la ruta).
PRIVATE_PREFIXES = ("/mis-equipos", "/sets-input", "/database", "/cuenta")
MIN_PASSWORD_LEN = 8
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

MAX_FAILURES = 5
LOCK_SECONDS = 5 * 60

_failures: dict[str, list] = {}  # ip -> [fallos, bloqueado_hasta]
_failures_lock = threading.Lock()


def auth_file_path() -> Path:
    return Path(os.environ.get("AUTH_FILE") or AUTH_FILE)


def load_config() -> dict:
    """{'password_hash': str|None, 'secret_key': str|None}; el entorno gana."""
    data = {}
    path = auth_file_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("No se pudo leer %s", path)
    return {
        "password_hash": os.environ.get("APP_PASSWORD_HASH") or data.get("password_hash"),
        "secret_key": os.environ.get("APP_SECRET_KEY") or data.get("secret_key"),
    }


def save_password(password: str) -> None:
    """Guarda el hash de `password` en el auth.json (conserva la clave de
    sesión). Escritura atómica: un fallo a medias no deja el archivo roto."""
    path = auth_file_path()
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    data["password_hash"] = generate_password_hash(password)
    data.setdefault("secret_key", load_config()["secret_key"] or secrets.token_hex(32))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# --- Sesión / CSRF ----------------------------------------------------------

def _password_version(password_hash: str | None) -> str:
    """Huella del hash vigente: va en la sesión al entrar, así cambiar la
    contraseña cierra las demás sesiones abiertas (otros navegadores)."""
    return hashlib.sha256((password_hash or "").encode()).hexdigest()[:16]


def is_logged_in() -> bool:
    if not session.get("admin"):
        return False
    current = load_config()["password_hash"]
    return bool(current) and hmac.compare_digest(session.get("pwv", ""), _password_version(current))


def _start_session() -> None:
    session.clear()  # nueva sesión: evita fijación de sesión
    session["admin"] = True
    session["pwv"] = _password_version(load_config()["password_hash"])
    session.permanent = True


def csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = session["_csrf"] = secrets.token_hex(32)
    return token


def _csrf_ok() -> bool:
    sent = request.headers.get("X-CSRFToken") or request.form.get("csrf_token") or ""
    expected = session.get("_csrf") or ""
    return bool(expected) and hmac.compare_digest(sent.encode(), expected.encode())


class _Session(SecureCookieSessionInterface):
    """Cookie `Secure` solo si la petición llegó por https (así sigue
    funcionando en local con http://localhost)."""

    def get_cookie_secure(self, app):
        return request.is_secure or request.headers.get("X-Forwarded-Proto", "") == "https"


# --- Decoradores ------------------------------------------------------------

def _wants_json() -> bool:
    return (
        request.is_json
        or "X-CSRFToken" in request.headers
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or request.accept_mimetypes.best == "application/json"
    )


def _deny():
    if _wants_json():
        return jsonify({"ok": False, "error": "login required"}), 401
    if request.method in SAFE_METHODS:
        return redirect(url_for("login", next=request.full_path.rstrip("?")))
    return redirect(url_for("login"), 303)


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_logged_in():
            return _deny()
        return view(*args, **kwargs)

    return wrapper


def _safe_next(target: str | None) -> str:
    """Solo rutas locales: '/algo' (nunca '//host', '/\\host' ni URLs absolutas)."""
    if not target or not target.startswith("/") or target.startswith(("//", "/\\")):
        return url_for("index")
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or any(c in target for c in "\r\n\t"):
        return url_for("index")
    return target


# --- Límite de intentos -----------------------------------------------------

def client_ip() -> str:
    """IP real del visitante. Detrás del proxy de PythonAnywhere `remote_addr`
    es la del proxy (red privada) y la real llega en X-Real-IP; solo se confía
    en esas cabeceras si quien conecta es una dirección privada/loopback (en
    local nadie más puede inyectarlas)."""
    peer = request.remote_addr or "?"
    try:
        trusted = ipaddress.ip_address(peer).is_private
    except ValueError:
        trusted = False
    if trusted:
        forwarded = request.headers.get("X-Real-IP") or (
            request.headers.get("X-Forwarded-For", "").split(",")[-1].strip())
        if forwarded:
            try:
                return str(ipaddress.ip_address(forwarded))
            except ValueError:
                pass
    return peer


def _locked_for(ip: str) -> int:
    with _failures_lock:
        entry = _failures.get(ip)
        if entry and entry[1] > time.time():
            return int(entry[1] - time.time()) + 1
    return 0


def _register_failure(ip: str) -> None:
    with _failures_lock:
        entry = _failures.setdefault(ip, [0, 0.0])
        if entry[1] and entry[1] <= time.time():
            entry[0], entry[1] = 0, 0.0
        entry[0] += 1
        if entry[0] >= MAX_FAILURES:
            entry[1] = time.time() + LOCK_SECONDS
            entry[0] = 0


def _clear_failures(ip: str) -> None:
    with _failures_lock:
        _failures.pop(ip, None)


# --- Integración con la app -------------------------------------------------

def init_app(app) -> None:
    config = load_config()
    if not config["password_hash"]:
        log.warning(
            "No hay contraseña configurada (instance/auth.json o APP_PASSWORD_HASH): "
            "nadie puede iniciar sesión y la web queda de solo lectura. "
            "Ejecuta `python scripts/set_password.py`."
        )
    app.secret_key = config["secret_key"] or secrets.token_hex(32)
    app.session_interface = _Session()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=30 * 24 * 3600,
    )
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.context_processor(lambda: {"logged_in": is_logged_in()})

    @app.before_request
    def _guard():
        if request.endpoint in (None, "static"):
            return None
        if request.method not in SAFE_METHODS:
            if request.endpoint != "login" and not is_logged_in():
                return _deny()
            if not _csrf_ok():
                if _wants_json():
                    return jsonify({"ok": False, "error": "invalid CSRF token"}), 400
                abort(400, tr("Missing or invalid CSRF token; reload the page and try again."))
        elif request.path.startswith(PRIVATE_PREFIXES) and not is_logged_in():
            return _deny()
        return None

    @app.after_request
    def _no_store_private(resp):
        if request.path.startswith(PRIVATE_PREFIXES) or request.path == "/login":
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/login", methods=["GET", "POST"])
    def login():
        next_url = _safe_next(request.values.get("next"))
        if is_logged_in():
            return redirect(next_url)
        configured = bool(load_config()["password_hash"])
        error = None
        if request.method == "POST":
            ip = client_ip()
            wait = _locked_for(ip)
            if wait:
                error = tr("Too many failed attempts. Wait %(minutes)s min.", minutes=wait // 60 + 1)
            elif configured and check_password_hash(
                load_config()["password_hash"], request.form.get("password", "")
            ):
                _clear_failures(ip)
                _start_session()
                return redirect(next_url)
            else:
                _register_failure(ip)
                error = tr("Wrong password.") if configured else tr("Login is not configured.")
        status = 429 if error and _locked_for(client_ip()) else (401 if error else 200)
        return render_template("login.html", error=error, next_url=next_url, configured=configured), status

    @app.route("/cuenta/contrasena", methods=["GET", "POST"])
    @login_required
    def change_password():
        error = None
        done = False
        env_managed = bool(os.environ.get("APP_PASSWORD_HASH"))
        if request.method == "POST" and not env_managed:
            ip = client_ip()
            new = request.form.get("new_password", "")
            wait = _locked_for(ip)
            if wait:
                error = tr("Too many failed attempts. Wait %(minutes)s min.", minutes=wait // 60 + 1)
            elif not check_password_hash(load_config()["password_hash"] or "",
                                         request.form.get("current_password", "")):
                _register_failure(ip)
                error = tr("The current password is wrong.")
            elif len(new) < MIN_PASSWORD_LEN:
                error = tr("The new password must be at least %(n)s characters long.", n=MIN_PASSWORD_LEN)
            elif new != request.form.get("confirm_password", ""):
                error = tr("The new passwords do not match.")
            else:
                _clear_failures(ip)
                save_password(new)
                _start_session()  # esta sesión sigue; las demás quedan cerradas
                done = True
        status = 400 if error else 200
        return render_template("account_password.html", error=error, done=done,
                               env_managed=env_managed, min_len=MIN_PASSWORD_LEN), status

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        if request.method == "POST":
            session.clear()
        return redirect(url_for("index"))
