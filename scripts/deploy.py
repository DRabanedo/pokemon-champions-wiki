#!/usr/bin/env python3
"""Publica la web en PythonAnywhere desde este PC, sin tocar su consola.

Hace, por la API de PythonAnywhere:
  1. Sube los archivos de código que cambiaron desde el último despliegue
     (tal como están en el último commit, no los cambios sin commitear) y
     borra los que se eliminaron. La primera vez sube todos.
  2. Sube pokedex.db (no está en git: se genera con scripts/update_all.py).
  3. Recarga la web app.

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
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / ".deploy_last_commit"
TOKEN_FILE = ROOT / ".pa_api_token"
REMOTE_DIR = "pokemon-champions-wiki"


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


def main():
    full = "--full" in sys.argv
    skip_db = "--no-db" in sys.argv
    user, base, headers = _config()
    files_url = f"{base}/files/path/home/{user}/{REMOTE_DIR}/"

    if _git("status", "--porcelain", "--untracked-files=no").strip():
        print("Aviso: hay cambios sin commitear; se despliega el último commit, no esos cambios.")

    head = _git("rev-parse", "HEAD").decode().strip()
    upload, delete = _changed_files(full)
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

    resp = _request("GET", f"{base}/webapps/", headers)
    if resp.status_code != 200 or not resp.json():
        sys.exit(f"No se encontró la web app: {resp.status_code} {resp.text[:200]}")
    domain = resp.json()[0]["domain_name"]
    resp = _request("POST", f"{base}/webapps/{domain}/reload/", headers)
    if resp.status_code != 200:
        sys.exit(f"Error recargando {domain}: {resp.status_code} {resp.text[:200]}")

    STATE_FILE.write_text(head, encoding="utf-8")
    print(f"Listo: https://{domain}")


if __name__ == "__main__":
    main()
