#!/usr/bin/env python3
"""Actualización semanal desatendida: datos -> comprobación -> tests -> despliegue.

Pasos (se aborta en el primero que falle, sin desplegar):
  1. scripts/update_all.py (con --skip-full-pokemon salvo que se pase --full).
     Falla si el código de salida != 0 o la salida no contiene "Todo OK".
  2. pytest -q
  3. scripts/deploy.py (sube pokedex.db y recarga la web; el código sube lo
     último commiteado, así que aquí lo que importa es la base de datos).

Todo se registra en logs/update-YYYYmmdd-HHMM.log (se conservan los 20 últimos).
Código de salida != 0 si algo falla.

Uso:
  python scripts/scheduled_update.py                # rápido (--skip-full-pokemon)
  python scripts/scheduled_update.py --full         # descarga completa de PokeAPI
  python scripts/scheduled_update.py --no-deploy    # solo actualizar y probar
"""

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
KEEP_LOGS = 20
OK_MARKER = "Todo OK"


def run_step(title, cmd, log, must_contain=None):
    """Ejecuta `cmd`, copia su salida al log y devuelve True si fue bien."""
    log.write(f"\n===== {title} =====\n$ {' '.join(map(str, cmd))}\n")
    log.flush()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env=env)
    found = must_contain is None
    for line in proc.stdout:
        log.write(line)
        if must_contain and must_contain in line:
            found = True
    code = proc.wait()
    log.write(f"----- {title}: código de salida {code}\n")
    log.flush()
    if code != 0:
        log.write(f"FALLO: {title} terminó con código {code}.\n")
        return False
    if not found:
        log.write(f"FALLO: {title} no imprimió '{must_contain}' (hay avisos en la comprobación de salud).\n")
        return False
    return True


def rotate_logs():
    logs = sorted(LOG_DIR.glob("update-*.log"))
    for old in logs[:-KEEP_LOGS]:
        old.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--full", action="store_true", help="descarga completa de PokeAPI (más lento)")
    parser.add_argument("--no-deploy", action="store_true", help="no desplegar al final")
    args = parser.parse_args()

    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"update-{datetime.now():%Y%m%d-%H%M}.log"
    py = sys.executable

    update_cmd = [py, str(ROOT / "scripts" / "update_all.py")]
    if not args.full:
        update_cmd.append("--skip-full-pokemon")

    ok = False
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"Actualización programada {datetime.now():%Y-%m-%d %H:%M:%S} "
                  f"({'completa' if args.full else 'rápida'})\n")
        ok = (
            run_step("1/3 update_all", update_cmd, log, must_contain=OK_MARKER)
            and run_step("2/3 pytest", [py, "-m", "pytest", "-q"], log)
            and (args.no_deploy
                 or run_step("3/3 deploy", [py, str(ROOT / "scripts" / "deploy.py")], log))
        )
        log.write("\n" + ("RESULTADO: OK\n" if ok else "RESULTADO: FALLO (no se ha desplegado)\n"))
    rotate_logs()
    print(f"{'OK' if ok else 'FALLO'} — log: {log_path}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
