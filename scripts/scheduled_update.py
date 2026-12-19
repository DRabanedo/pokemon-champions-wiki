#!/usr/bin/env python3
"""Actualización desatendida (la lanza a diario la tarea programada de Windows,
ver scripts/install_scheduled_task.ps1): datos -> comprobación -> tests ->
despliegue -> comprobación de la web publicada -> aviso de estado.

Pensado para que NADA dependa de tocar algo a mano:
  - Copia pokedex.db antes de empezar y la restaura si algo falla (nunca deja
    una base de datos a medias, ni en local ni publicada).
  - Pokémon Showdown se actualiza solo: como mucho una vez cada
    SHOWDOWN_CHECK_DAYS prueba el último commit de master; si con él pasan la
    comprobación de salud y los tests, queda fijado (instance/showdown_sha.txt).
    Si no, se descarta, se repite la actualización con el commit anterior (los
    torneos nuevos se publican igual) y el aviso de estado lo cuenta.
  - Solo despliega si cambió algo: la BD si cambió su contenido (huella de
    db.data_fingerprint), el código si hay commits nuevos desde el último
    despliegue.
  - Después comprueba que la web publicada responde (detecta también que el
    plan gratuito de PythonAnywhere la haya desactivado por no renovarla).
  - Escribe instance/update_status.json y lo sube al servidor: la web lo
    muestra a quien haya iniciado sesión (aviso arriba si algo falló y
    detalle en /database).

Pasos de cada intento (se aborta en el primero que falle):
  1. scripts/update_all.py (completo salvo --quick). Falla si el código de
     salida != 0 o la salida no contiene "Todo OK".
  2. pytest -q

Todo se registra en logs/update-YYYYmmdd-HHMM.log (se conservan los 30 últimos).
Código de salida != 0 si algo falla.

Uso:
  python scripts/scheduled_update.py                 # lo que hace la tarea programada
  python scripts/scheduled_update.py --no-deploy     # actualizar y probar, sin publicar
  python scripts/scheduled_update.py --quick         # --skip-full-pokemon (no recomendado)
  python scripts/scheduled_update.py --no-showdown-check   # no probar Showdown nuevo
"""

import argparse
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src import db  # noqa: E402
from src.populate_showdown import DEFAULT_SHOWDOWN_SHA, PIN_FILE, current_sha  # noqa: E402

LOG_DIR = ROOT / "logs"
KEEP_LOGS = 30
OK_MARKER = "Todo OK"
DB_PATH = ROOT / "pokedex.db"
BACKUP_PATH = ROOT / "backups" / "pokedex.before-update.db"
INSTANCE = ROOT / "instance"
STATUS_FILE = INSTANCE / "update_status.json"
FINGERPRINT_FILE = INSTANCE / "deployed_fingerprint.txt"
DEPLOY_STATE = ROOT / ".deploy_last_commit"   # lo escribe scripts/deploy.py
SHOWDOWN_CHECK_DAYS = 7
SHOWDOWN_REPO = "https://github.com/smogon/pokemon-showdown.git"
SHOWDOWN_LATEST_URL = "https://api.github.com/repos/smogon/pokemon-showdown/commits/master"
SITE_TITLE_MARK = "Pokémon Champions"
# La tarea programada usa pythonw.exe (sin ventana): que los subprocesos
# (update_all, pytest, npm, git...) tampoco abran una consola.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


# ---------------------------------------------------------------- utilidades

class Log:
    def __init__(self, path):
        self.f = open(path, "w", encoding="utf-8")

    def __call__(self, text=""):
        line = f"[{datetime.now():%H:%M:%S}] {text}" if text else ""
        self.f.write(line + "\n")
        self.f.flush()
        print(line, flush=True)

    def raw(self, text):
        self.f.write(text)

    def close(self):
        self.f.close()


def run_step(log, title, cmd, must_contain=None, env_extra=None):
    """Ejecuta `cmd`, copia su salida al log y devuelve True si fue bien."""
    log(f"===== {title} =====")
    log.raw(f"$ {' '.join(map(str, cmd))}\n")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", **(env_extra or {})}
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env=env, **NO_WINDOW)
    found = must_contain is None
    for line in proc.stdout:
        log.raw(line)
        if must_contain and must_contain in line:
            found = True
    code = proc.wait()
    if code != 0:
        log(f"FALLO: {title} terminó con código {code}.")
        return False
    if not found:
        log(f"FALLO: {title} no imprimió '{must_contain}' (avisos en la comprobación de salud: "
            "probablemente una fuente cambió de estructura; ver el log).")
        return False
    log(f"{title}: OK")
    return True


def data_counts(path):
    """Resumen comparable antes/después (equipos y sets por fuente, roster...)."""
    if not Path(path).exists():
        return {}
    conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    out = {}
    try:
        for fmt, n in conn.execute("SELECT format, COUNT(*) FROM teams GROUP BY format"):
            out[f"teams:{fmt}"] = n
        for fmt, n in conn.execute("SELECT format, COUNT(*) FROM competitive_sets GROUP BY format"):
            out[f"sets:{fmt}"] = n
        out["pokemon"] = conn.execute("SELECT COUNT(*) FROM pokemon").fetchone()[0]
        out["items"] = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        out["smogon_months"] = conn.execute(
            "SELECT COUNT(DISTINCT format || month) FROM smogon_usage").fetchone()[0]
        out["regulations"] = conn.execute("SELECT COUNT(*) FROM regulations").fetchone()[0]
    except sqlite3.Error:
        pass
    finally:
        conn.close()
    return out


def describe_changes(before, after):
    """{clave: [antes, después]} solo de lo que cambió."""
    return {k: [before.get(k, 0), after.get(k, 0)] for k in sorted(set(before) | set(after))
            if before.get(k, 0) != after.get(k, 0)}


def latest_showdown_sha(log):
    """Último commit de master. Primero `git ls-remote` (protocolo git, sin el
    límite de 60 peticiones/hora de la API anónima de GitHub, que devuelve 429
    con IPs compartidas); la API solo como respaldo."""
    try:
        out = subprocess.run(["git", "ls-remote", SHOWDOWN_REPO, "refs/heads/master"],
                             capture_output=True, text=True, timeout=60, **NO_WINDOW).stdout
        sha = (out.split() or [""])[0].lower()
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        r = requests.get(SHOWDOWN_LATEST_URL, headers={"Accept": "application/vnd.github.sha"}, timeout=20)
        r.raise_for_status()
        sha = r.text.strip().lower()
        return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None
    except requests.RequestException as exc:
        log(f"No se pudo consultar el último commit de Showdown ({exc}); se usa el fijado.")
        return None


def showdown_check_due():
    if not PIN_FILE.exists():
        return True
    return time.time() - PIN_FILE.stat().st_mtime > SHOWDOWN_CHECK_DAYS * 86400


def cleanup_showdown_builds(keep, log):
    """Borra compilaciones viejas de Showdown (cientos de MB cada una)."""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "pokemon-champions-wiki" / "showdown"
    if not base.exists():
        return
    keep = {k[:12] for k in keep if k}
    for d in base.iterdir():
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
            log(f"Compilación vieja de Showdown borrada: {d.name}")


def load_deploy_module():
    spec = importlib.util.spec_from_file_location("deploy", ROOT / "scripts" / "deploy.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git_head():
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                          text=True, **NO_WINDOW).stdout.strip()


def site_url():
    try:
        user, _base, _headers = load_deploy_module()._config()
        return f"https://{user}.pythonanywhere.com"
    except BaseException:  # noqa: BLE001 — sin token (sys.exit) no hay web que comprobar
        return None


def check_site(url, log):
    """La web publicada responde con nuestra portada (no la página de 'web
    desactivada' de PythonAnywhere). Devuelve (ok, detalle)."""
    problems = []
    for path in ("/", "/equipos", "/calculadora"):
        try:
            r = requests.get(url + path, timeout=30)
        except requests.RequestException as exc:
            problems.append(f"{path}: {exc.__class__.__name__}")
            continue
        if r.status_code != 200 or SITE_TITLE_MARK not in r.text:
            problems.append(f"{path}: HTTP {r.status_code}")
    if problems:
        log("FALLO: la web publicada no responde bien: " + "; ".join(problems))
        return False, "; ".join(problems)
    log(f"Web publicada OK ({url}).")
    return True, ""


def upload_status(log):
    try:
        dep = load_deploy_module()
        user, base, headers = dep._config()
        files_url = f"{base}/files/path/home/{user}/{dep.REMOTE_DIR}/instance/update_status.json"
        with open(STATUS_FILE, "rb") as f:
            r = dep._request("POST", files_url, headers, files={"content": ("update_status.json", f)})
        if r.status_code not in (200, 201):
            log(f"Aviso: no se pudo subir el estado al servidor ({r.status_code}).")
    except BaseException as exc:  # noqa: BLE001 — el aviso nunca debe tumbar la actualización
        log(f"Aviso: no se pudo subir el estado al servidor ({exc}).")


# --------------------------------------------------------------------- main

def attempt(log, args, py, showdown_sha):
    """Un intento completo de actualizar + probar. True si todo fue bien."""
    cmd = [py, str(ROOT / "scripts" / "update_all.py")]
    if args.quick:
        cmd.append("--skip-full-pokemon")
    return (run_step(log, "update_all", cmd, must_contain=OK_MARKER,
                     env_extra={"SHOWDOWN_SHA": showdown_sha})
            and run_step(log, "pytest", [py, "-m", "pytest", "-q", "-p", "no:cacheprovider"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-deploy", action="store_true", help="no desplegar al final")
    parser.add_argument("--quick", action="store_true", help="--skip-full-pokemon (más rápido, no recoge formas nuevas)")
    parser.add_argument("--no-showdown-check", action="store_true", help="no probar el último Showdown")
    args = parser.parse_args()

    LOG_DIR.mkdir(exist_ok=True)
    INSTANCE.mkdir(exist_ok=True)
    BACKUP_PATH.parent.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"update-{datetime.now():%Y%m%d-%H%M}.log"
    log = Log(log_path)
    py = sys.executable
    try:
        previous = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    status = {"time": datetime.now().isoformat(timespec="seconds"), "ok": False, "stage": None,
              "detail": "", "deployed": "none", "changes": {}, "log": log_path.name,
              "last_ok": previous.get("last_ok"), "showdown": {}}

    pinned = current_sha()
    log(f"Actualización automática ({'rápida' if args.quick else 'completa'}); Showdown fijado {pinned[:10]}")
    before = data_counts(DB_PATH)
    if DB_PATH.exists():
        shutil.copy2(DB_PATH, BACKUP_PATH)

    def restore():
        if BACKUP_PATH.exists():
            shutil.copy2(BACKUP_PATH, DB_PATH)
            log("pokedex.db restaurada a la copia de antes de la actualización.")

    # 1) Datos: primero con el Showdown más reciente (si toca), si no con el fijado.
    ok = False
    used_sha = pinned
    candidate = None
    if not args.no_showdown_check and showdown_check_due():
        candidate = latest_showdown_sha(log)
        if candidate == pinned:
            PIN_FILE.write_text(pinned, encoding="utf-8")  # sigue al día: comprobado hoy
            candidate = None
    if candidate:
        log(f"Probando Showdown nuevo {candidate[:10]} (fijado: {pinned[:10]})")
        ok = attempt(log, args, py, candidate)
        status["showdown"] = {"candidate": candidate, "candidate_ok": ok, "previous": pinned}
        if ok:
            PIN_FILE.write_text(candidate, encoding="utf-8")
            used_sha = candidate
            log(f"Showdown actualizado a {candidate[:10]}.")
        else:
            log("El Showdown nuevo no pasó las comprobaciones: se repite con el fijado.")
            restore()
    if not ok:
        ok = attempt(log, args, py, pinned)
        used_sha = pinned
    status["showdown"]["sha"] = used_sha

    if not ok:
        restore()
        status["stage"] = "update"
        status["detail"] = "Data update or tests failed; nothing was published. See the log."
        return finish(log, status, args)

    status["changes"] = describe_changes(before, data_counts(DB_PATH))
    cleanup_showdown_builds({used_sha, pinned, DEFAULT_SHOWDOWN_SHA}, log)

    # 2) Despliegue solo de lo que cambió.
    if not args.no_deploy:
        fingerprint = db.data_fingerprint(DB_PATH)
        data_changed = (not FINGERPRINT_FILE.exists()
                        or FINGERPRINT_FILE.read_text(encoding="utf-8").strip() != fingerprint)
        code_changed = (not DEPLOY_STATE.exists()
                        or DEPLOY_STATE.read_text(encoding="utf-8").strip() != git_head())
        if data_changed or code_changed:
            cmd = [py, str(ROOT / "scripts" / "deploy.py")] + ([] if data_changed else ["--no-db"])
            if not run_step(log, "deploy", cmd):
                status["stage"] = "deploy"
                status["detail"] = "Upload to PythonAnywhere failed. See the log."
                return finish(log, status, args)
            if data_changed:
                FINGERPRINT_FILE.write_text(fingerprint, encoding="utf-8")
            status["deployed"] = "data" if data_changed else "code"
        else:
            log("Sin cambios de datos ni de código: no hace falta desplegar.")

        # 3) La web publicada responde (también sin desplegar: detecta caducidad).
        url = site_url()
        if url:
            site_ok, detail = check_site(url, log)
            if not site_ok:
                status["stage"] = "site"
                status["detail"] = (f"The published site is not responding ({detail}). On the free "
                                    "plan, renew it on PythonAnywhere: Web tab, 'Run until 3 months from today'.")
                return finish(log, status, args)

    status["ok"] = True
    status["last_ok"] = status["time"]
    return finish(log, status, args)


def finish(log, status, args):
    STATUS_FILE.write_text(json.dumps(status, indent=1, ensure_ascii=False), encoding="utf-8")
    if not args.no_deploy:
        upload_status(log)
    if status["changes"]:
        log("Cambios: " + ", ".join(f"{k} {a}->{b}" for k, (a, b) in status["changes"].items()))
    log("RESULTADO: OK" if status["ok"] else f"RESULTADO: FALLO en '{status['stage']}' — {status['detail']}")
    log.close()
    for old in sorted(LOG_DIR.glob("update-*.log"))[:-KEEP_LOGS]:
        old.unlink(missing_ok=True)
    return 0 if status["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
