"""Punto de entrada para publicar la web en un servidor (p. ej. PythonAnywhere).

Si existe la variable de entorno APP_PASSWORD, la web pide usuario y
contraseña (el usuario puede ser cualquiera; solo se comprueba la contraseña).
En local, `python -m src.web` sigue funcionando igual que siempre, sin contraseña.
"""

import hmac
import os

from flask import Response, request

from src.web import app

PASSWORD = os.environ.get("APP_PASSWORD", "")


@app.before_request
def _require_password():
    if not PASSWORD:
        return None
    auth = request.authorization
    if auth and hmac.compare_digest((auth.password or "").encode(), PASSWORD.encode()):
        return None
    return Response(
        "Hace falta la contraseña para ver esta web.",
        401,
        {"WWW-Authenticate": 'Basic realm="Pokedex", charset="UTF-8"'},
    )


application = app
