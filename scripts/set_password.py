#!/usr/bin/env python3
"""Fija la contraseña de administrador de la web (instance/auth.json).

Pide la contraseña dos veces (sin mostrarla) y guarda su hash junto a la clave
secreta de las sesiones (se conserva la que ya hubiera; si no, se genera una).
instance/auth.json está en .gitignore; `scripts/deploy.py` lo sube al servidor.

Uso: python scripts/set_password.py
"""

import getpass
import json
import secrets
import sys
from pathlib import Path

from werkzeug.security import generate_password_hash

AUTH_FILE = Path(__file__).resolve().parent.parent / "instance" / "auth.json"


def main():
    password = getpass.getpass("Nueva contraseña: ")
    if len(password) < 8:
        sys.exit("La contraseña debe tener al menos 8 caracteres.")
    if getpass.getpass("Repítela: ") != password:
        sys.exit("No coinciden.")

    data = {}
    if AUTH_FILE.exists():
        try:
            data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data["password_hash"] = generate_password_hash(password)
    data.setdefault("secret_key", secrets.token_hex(32))

    AUTH_FILE.parent.mkdir(exist_ok=True)
    AUTH_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Guardado en {AUTH_FILE}. Para publicarlo: python scripts/deploy.py")


if __name__ == "__main__":
    main()
