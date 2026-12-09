"""Punto de entrada para publicar la web en un servidor (p. ej. PythonAnywhere).

La web es de lectura pública; editar (Mis equipos, notas, cálculos guardados,
sets manuales) requiere iniciar sesión en /login. La contraseña y la clave de
sesión van en instance/auth.json (se crea con scripts/set_password.py y lo
sube scripts/deploy.py) o en APP_PASSWORD_HASH / APP_SECRET_KEY. Ver src/auth.py.
En local, `python -m src.web` funciona igual.
"""

from src.web import app

application = app
