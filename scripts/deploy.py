#!/usr/bin/env python3
"""Publica la web en PythonAnywhere desde este PC, sin tocar su consola.

Hace, por la API de PythonAnywhere:
  1. Sube los archivos de código que cambiaron desde el último despliegue
     (tal como están en el último commit, no los cambios sin commitear) y
     borra los que se eliminaron. La primera vez sube todos.
  2. Sube pokedex.db (no está en git: se genera con scripts/update_all.py).
  3. Sube instance/auth.json (contraseña y clave de sesión; ver
     scripts/set_password.py) solo si el servidor no tiene uno, porque la
     contraseña se puede cambiar desde la web; `--push-auth` fuerza a subir
     el local. Nunca se imprime.
  4. Recarga la web app.

Datos del usuario (user.db: equipos, notas, cálculos y sets manuales): lo que
creas en la web vive en el user.db del SERVIDOR, así que este script NO lo
sube (ni user.db-wal/-shm), salvo la primera vez, si en el servidor aún no
existe. Antes de cada despliegue descarga el user.db del servidor a
backups/user-YYYYmmdd-HHMM.db (en .gitignore) para no perder nunca nada.

Como sube el código directamente, en PythonAnywhere ya NO hay que hacer
`git pull`: su copia del repo queda desactualizada a nivel git, pero los
archivos son los del commit desplegado.

Requisitos (una sola vez):
  - Token de la API: PythonAnywhere → Account → API token → Create.
    Guárdalo en la variable de entorno PA_API_TOKEN o en un archivo
    `.pa_api_token` en la raíz del proyecto (está en .gitignore).
  - Opcional: PA_USERNAME (por defecto DRabanedo) y PA_HOST
    (www.pythonanywhere.com, o eu.pythonanywhere.com en cuentas europeas).

Uso:
  python scripts/update_all.py      # si quieres datos frescos primero
  python scripts/deploy.py          # código cambiado + pokedex.db + reload
  python scripts/deploy.py --no-db  # solo código
  python scripts/deploy.py --full   # resube todo el código
  python scripts/deploy.py --push-auth  # impone el instance/auth.json local
  python scripts/deploy.py --pull-user-db  # NO despliega: copia el user.db del
                                    # servidor sobre el local (tras guardar
                                    # backups de ambos) para trabajar en local
"""

import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / ".deploy_last_commit"
TOKEN_FILE = ROOT / ".pa_api_token"
REMOTE_DIR = "pokemon-champions-wiki"
BACKUP_DIR = ROOT / "backups"
AUTH_FILE = ROOT / "instance" / "auth.json"
# Nunca se suben como "código" aunque alguien los añadiera a git por error.
NEVER_UPLOAD = ("user.db", "user.db-wal", "user.db-shm", "user.db-journal", "instance/auth.json", "pokedex.db")


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def _config():
    token = os.environ.get("PA_API_TOKEN") or (
        TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""
    )
    if not token:
        sys.exit("Falta el token: define PA_API_TOKEN o crea .pa_api_token (ver cabecera de este script).")
    user = os.environ.get("PA_USERNAME", "DRabanedo")
    host = os.environ.get("PA_HOST", "www.pythonanywhere.com")
    return user, f"https://{host}/api/v0/user/{user}", {"Authorization": f"Token {token}"}


def _request(method, url, headers, **kwargs):
    """Petición con reintentos ante el límite de peticiones de la API (429)."""
    for _ in range(6):
        resp = requests.request(method, url, headers=headers, timeout=120, **kwargs)
        if resp.status_code != 429:
            return resp
        wait = int(resp.headers.get("Retry-After", 10))
        print(f"  Límite de la API alcanzado, esperando {wait}s...")
        time.sleep(wait)
    return resp


def _ensure_static_mapping(base, headers, domain, user):
    """Garantiza (idempotente) que PythonAnywhere sirva /static/ directamente
    desde src/static/ en vez de pasar por Flask."""
    url, path = "/static/", f"/home/{user}/{REMOTE_DIR}/src/static/"
    api = f"{base}/webapps/{domain}/static_files/"
    resp = _request("GET", api, headers)
    if resp.status_code != 200:
        print(f"Aviso: no se pudieron leer los archivos estáticos ({resp.status_code}); se omite.")
        return
    existing = next((m for m in resp.json() if m.get("url") == url), None)
    if existing and existing.get("path") == path:
        print("Estáticos: mapeo /static/ ya configurado.")
        return
    if existing:
        resp = _request("PATCH", f"{api}{existing['id']}/", headers, data={"url": url, "path": path})
    else:
        resp = _request("POST", api, headers, data={"url": url, "path": path})
    if resp.status_code not in (200, 201):
        print(f"Aviso: no se pudo configurar /static/: {resp.status_code} {resp.text[:200]}")
    else:
        print(f"Estáticos: /static/ -> {path}")


def _changed_files(full):
    """(archivos a subir, archivos a borrar) entre el último despliegue y HEAD."""
    last = STATE_FILE.read_text(encoding="utf-8").strip() if STATE_FILE.exists() else ""
    if full or not last:
        return _git("ls-files", "-z").decode("utf-8").split("\0")[:-1], []
    upload, delete = [], []
    out = _git("diff", "--name-status", "--no-renames", "-z", f"{last}..HEAD").decode("utf-8")
    parts = out.split("\0")[:-1]
    for status, path in zip(parts[0::2], parts[1::2]):
        (delete if status == "D" else upload).append(path)
    return upload, delete


def _backup_remote_user_db(files_url, headers):
    """Descarga el user.db del servidor a backups/. Devuelve (existe, ruta)."""
    resp = _request("GET", files_url + "user.db", headers)
    if resp.status_code == 404:
        return False, None
    if resp.status_code != 200:
        sys.exit(f"Error descargando user.db del servidor: {resp.status_code} {resp.text[:200]}")
    BACKUP_DIR.mkdir(exist_ok=True)
    dest = BACKUP_DIR / f"user-{datetime.now():%Y%m%d-%H%M}.db"
    dest.write_bytes(resp.content)
    print(f"Backup del user.db del servidor: {dest.relative_to(ROOT)} ({len(resp.content) / 1e3:.0f} KB)")
    return True, dest


def _pull_user_db(files_url, headers):
    exists, backup = _backup_remote_user_db(files_url, headers)
    if not exists:
        sys.exit("El servidor aún no tiene user.db; no hay nada que traer.")
    local = ROOT / "user.db"
    if local.exists():
        BACKUP_DIR.mkdir(exist_ok=True)
        keep = BACKUP_DIR / f"user-local-{datetime.now():%Y%m%d-%H%M}.db"
        shutil.copy2(local, keep)
        print(f"Backup del user.db local: {keep.relative_to(ROOT)}")
    for suffix in ("-wal", "-shm", "-journal"):
        (ROOT / f"user.db{suffix}").unlink(missing_ok=True)
    shutil.copy2(backup, local)
    print("user.db local reemplazado por el del servidor.")


def main():
    full = "--full" in sys.argv
    skip_db = "--no-db" in sys.argv
    user, base, headers = _config()
    files_url = f"{base}/files/path/home/{user}/{REMOTE_DIR}/"

    if "--pull-user-db" in sys.argv:
        _pull_user_db(files_url, headers)
        return

    # Antes de tocar nada: copia de seguridad de los datos creados en la web.
    remote_has_user_db, _ = _backup_remote_user_db(files_url, headers)

    if _git("status", "--porcelain", "--untracked-files=no").strip():
        print("Aviso: hay cambios sin commitear; se despliega el último commit, no esos cambios.")

    head = _git("rev-parse", "HEAD").decode().strip()
    upload, delete = _changed_files(full)
    upload = [p for p in upload if p not in NEVER_UPLOAD]
    delete = [p for p in delete if p not in NEVER_UPLOAD]
    print(f"Código: {len(upload)} archivo(s) a subir, {len(delete)} a borrar (commit {head[:7]}).")
    for path in upload:
        content = _git("show", f"HEAD:{path}")
        resp = _request("POST", files_url + path, headers, files={"content": (Path(path).name, content)})
        if resp.status_code not in (200, 201):
            sys.exit(f"Error subiendo {path}: {resp.status_code} {resp.text[:200]}")
    for path in delete:
        resp = _request("DELETE", files_url + path, headers)
        if resp.status_code not in (200, 204, 404):
            sys.exit(f"Error borrando {path}: {resp.status_code} {resp.text[:200]}")

    if not skip_db:
        db_path = ROOT / "pokedex.db"
        print(f"Subiendo pokedex.db ({db_path.stat().st_size / 1e6:.1f} MB)...")
        with open(db_path, "rb") as f:
            resp = _request("POST", files_url + "pokedex.db", headers, files={"content": ("pokedex.db", f)})
        if resp.status_code not in (200, 201):
            sys.exit(f"Error subiendo pokedex.db: {resp.status_code} {resp.text[:200]}")

    # La contraseña se puede cambiar desde la web (/cuenta/contrasena), así que
    # el auth.json del servidor manda: solo se sube si el servidor no tiene, o
    # con --push-auth (tras `scripts/set_password.py`, para imponer la local).
    remote_has_auth = _request("GET", files_url + "instance/auth.json", headers).status_code == 200
    if AUTH_FILE.exists() and (not remote_has_auth or "--push-auth" in sys.argv):
        print("Subiendo instance/auth.json...")
        with open(AUTH_FILE, "rb") as f:
            resp = _request("POST", files_url + "instance/auth.json", headers, files={"content": ("auth.json", f)})
        if resp.status_code not in (200, 201):
            sys.exit(f"Error subiendo instance/auth.json: {resp.status_code}")
    elif remote_has_auth:
        print("instance/auth.json: se mantiene el del servidor (usa --push-auth para subir el local).")
    else:
        print("Aviso: no hay instance/auth.json ni en local ni en el servidor (scripts/set_password.py).")

    user_db_path = ROOT / "user.db"
    if not remote_has_user_db:
        if user_db_path.exists():
            print("El servidor no tiene user.db: subiendo el local (solo ocurre esta vez)...")
            with open(user_db_path, "rb") as f:
                resp = _request("POST", files_url + "user.db", headers, files={"content": ("user.db", f)})
            if resp.status_code not in (200, 201):
                sys.exit(f"Error subiendo user.db: {resp.status_code} {resp.text[:200]}")
        else:
            print("El servidor no tiene user.db y no hay uno local; la web creará uno vacío.")

    resp = _request("GET", f"{base}/webapps/", headers)
    if resp.status_code != 200 or not resp.json():
        sys.exit(f"No se encontró la web app: {resp.status_code} {resp.text[:200]}")
    domain = resp.json()[0]["domain_name"]
    _ensure_static_mapping(base, headers, domain, user)
    resp = _request("POST", f"{base}/webapps/{domain}/reload/", headers)
    if resp.status_code != 200:
        sys.exit(f"Error recargando {domain}: {resp.status_code} {resp.text[:200]}")

    STATE_FILE.write_text(head, encoding="utf-8")
    print(f"Listo: https://{domain}")


if __name__ == "__main__":
    main()
