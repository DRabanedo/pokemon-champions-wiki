"""ETL: descarga todos los objetos de PokeAPI y los inserta en pokedex.db."""

import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from tqdm import tqdm

from . import api_client, db
from .api_client import BASE_URL


def _name_for_lang(names, lang):
    for entry in names:
        if entry["language"]["name"] == lang:
            return entry["name"]
    return None


def _spanish_flavor(entries):
    """Último texto descriptivo en español (PokeAPI: en objetos el campo es
    `text`, no `flavor_text`), o None."""
    found = None
    for entry in entries or []:
        if entry["language"]["name"] == "es":
            text = (entry.get("text") or entry.get("flavor_text") or "")
            found = " ".join(text.split()) or found
    return found


def _english_effect(entries):
    for e in entries:
        if e["language"]["name"] == "en":
            return e.get("effect"), e.get("short_effect")
    return None, None


def fetch_all(urls, workers=8):
    results, failed = [], []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        future_to_url = {ex.submit(api_client.get_json, u): u for u in urls}
        for future in tqdm(as_completed(future_to_url), total=len(urls), desc="Objetos"):
            url = future_to_url[future]
            try:
                results.append(future.result())
            except Exception as exc:
                failed.append((url, exc))
    if failed:
        print(f"\n[!] {len(failed)} objetos no descargados:")
        for url, exc in failed[:5]:
            print(f"    {url}: {exc}")
    return results, failed


def populate_items(conn, workers=8):
    print("Descargando lista de objetos...")
    # En fresco: es la única forma de detectar objetos nuevos en una recarga.
    # limit alto a propósito: PokeAPI ya pasa de 2000 objetos (incluye las
    # megapiedras exclusivas de Champions), un límite justo los trunca en
    # silencio sin avisar.
    list_data = api_client.get_json(f"{BASE_URL}/item?limit=5000", use_cache=False)
    urls = [r["url"] for r in list_data["results"]]
    print(f"  {len(urls)} objetos encontrados")

    details, failed = fetch_all(urls, workers)

    rows = []
    for d in details:
        effect, short_effect = _english_effect(d.get("effect_entries", []))
        rows.append((
            d["id"],
            d["name"],
            _name_for_lang(d.get("names", []), "en") or d["name"].replace("-", " ").title(),
            _name_for_lang(d.get("names", []), "es"),
            d.get("sprites", {}).get("default"),
            d.get("category", {}).get("name"),
            short_effect,
            effect,
            _spanish_flavor(d.get("flavor_text_entries")),
        ))

    conn.executemany(
        """INSERT OR REPLACE INTO items
           (id, name, display_name, display_name_es, sprite_url, category, short_effect, effect, flavor_es)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.commit()
    print(f"  {len(rows)} objetos guardados ({len(failed)} fallidos)")
    return len(failed)


def main():
    conn = db.get_connection()
    db.create_schema(conn)
    populate_items(conn)
    conn.close()


if __name__ == "__main__":
    main()
