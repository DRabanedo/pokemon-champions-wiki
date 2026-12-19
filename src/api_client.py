"""Cliente HTTP para PokeAPI con caché en disco.

Cada respuesta JSON se guarda en cache/ la primera vez que se descarga,
de forma que volver a ejecutar el ETL no repite las peticiones de red.
"""

import json
import time
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://pokeapi.co/api/v2"

CACHE_DIR = Path(__file__).resolve().parent.parent / "cache"

_session = requests.Session()
_session.headers.update({"User-Agent": "proyecto-pokemon-wiki/1.0 (educational project)"})

# PokeAPI ocasionalmente responde 502/503/504 bajo carga; reintenta con backoff
# exponencial a nivel de conexión antes de que get_json() lo vea como un fallo.
_retry_strategy = Retry(
    total=3,
    backoff_factor=0.5,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"],
)
_adapter = HTTPAdapter(max_retries=_retry_strategy)
_session.mount("https://", _adapter)
_session.mount("http://", _adapter)


def _cache_path(url: str, ext: str = "json") -> Path:
    rel = url
    if rel.startswith(BASE_URL):
        rel = rel[len(BASE_URL):]
    rel = rel.strip("/")
    safe = rel.replace("/", "_").replace("?", "__").replace("&", "_").replace("=", "-").replace(":", "")
    if not safe:
        safe = "root"
    return CACHE_DIR / f"{safe}.{ext}"


def get_json(url: str, use_cache: bool = True, retries: int = 2) -> dict:
    cache_file = _cache_path(url)
    if use_cache and cache_file.exists():
        with open(cache_file, "r", encoding="utf-8") as f:
            return json.load(f)

    last_error = None
    for attempt in range(retries):
        try:
            response = _session.get(url, timeout=15)
            response.raise_for_status()
            data = response.json()
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f)
            return data
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            time.sleep(0.5 * (attempt + 1))

    raise RuntimeError(f"No se pudo descargar {url} tras {retries} intentos") from last_error


def get_text(url: str, use_cache: bool = True, retries: int = 2) -> str:
    cache_file = _cache_path(url, ext="txt")
    if use_cache and cache_file.exists():
        return cache_file.read_text(encoding="utf-8", newline="")

    last_error = None
    for attempt in range(retries):
        try:
            response = _session.get(url, timeout=15)
            response.raise_for_status()
            # Sin charset en Content-Type, requests asume ISO-8859-1 y estropea
            # lo que no es ASCII (pokepast.es: "King’s Rock" -> "Kingâ\x80\x99s
            # Rock"). Todas las fuentes sirven UTF-8.
            if "charset" not in response.headers.get("Content-Type", "").lower():
                response.encoding = "utf-8"
            text = response.text
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            # newline="" evita la traducción de saltos de línea de Windows:
            # sin esto, un \r\n en `text` se escribe como \r\r\n y al releerlo
            # con saltos de línea universales se convierte en \n\n (cada línea
            # duplicada), lo que rompe el parseo de pastes de Showdown.
            cache_file.write_text(text, encoding="utf-8", newline="")
            return text
        except requests.RequestException as exc:
            last_error = exc
            time.sleep(0.5 * (attempt + 1))

    raise RuntimeError(f"No se pudo descargar {url} tras {retries} intentos") from last_error


def id_from_url(url: str) -> int:
    return int(url.rstrip("/").rsplit("/", 1)[-1])
