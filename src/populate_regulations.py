"""ETL: descarga el resumen de cada regulación de Pokémon Champions
(fechas, Pokémon añadidos, nuevas Megaevoluciones, nuevos objetos, torneos
que la usaron) desde victoryroad.pro y lo guarda en pokedex.db.

No incluye ajustes de equilibrio ("nerfs"): esta página documenta qué se
añadió en cada regulación, no cambios de poder/daño sobre lo ya existente —
no se ha encontrado todavía una fuente para eso (ver README).
"""

import html as html_mod
import json
import re

from . import db
from .api_client import get_text

BASE_URL = "https://victoryroad.pro"
URL = f"{BASE_URL}/champions-regulations/"

SECTION_RE = re.compile(r"Regulation Set (M-[A-Z])")
LINK_RE = re.compile(r'<a[^>]*>([^<]+)</a>')
TOURNAMENT_KEYWORDS = (
    "championship", "league", "challenge", "cup", "regional",
    "classic", "open", "series", "invitational", "arena",
)


def _strip_tags(s):
    s = re.sub(r"<[^>]+>", " ", s)
    s = html_mod.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _tokenize_known_items(blob, known_items_by_len_desc):
    """Los objetos nuevos vienen como texto plano pegado sin separador
    ("Muscle Band Wise Glasses Expert Belt..."): se reconstruyen comparando
    contra los display_name ya guardados en `items` (longest-match-first)."""
    blob = blob.strip()
    result = []
    i = 0
    while i < len(blob):
        if blob[i] == " ":
            i += 1
            continue
        matched = None
        for name in known_items_by_len_desc:
            end = i + len(name)
            if blob.startswith(name, i) and (end == len(blob) or blob[end] == " "):
                matched = name
                break
        if matched:
            result.append(matched)
            i += len(matched)
        else:
            next_space = blob.find(" ", i)
            i = next_space + 1 if next_space != -1 else len(blob)
    return result


def _split_mega_names(blob):
    parts = re.split(r"(?=Mega )", blob)
    return [p.strip() for p in parts if p.strip()]


def _parse_sections(html_text, known_items_by_len_desc):
    headings = [(m.start(), m.group(1)) for m in re.finditer(r"<h[1-4][^>]*>\s*Regulation Set (M-[A-Z])", html_text)]
    regulations = []
    for i, (start, code) in enumerate(headings):
        end = headings[i + 1][0] if i + 1 < len(headings) else len(html_text)
        section_html = html_text[start:end]
        text = _strip_tags(section_html)

        date_m = re.search(r"Ranked Battles from (.+?) to ([^,.()]+)", text)
        date_start, date_end = (date_m.group(1).strip(), date_m.group(2).strip()) if date_m else (None, None)

        desc_m = re.search(r"(The Regulation Set .+?Ranked Battles from .+?\.)", text)
        description = desc_m.group(1).strip() if desc_m else None

        additions_m = re.search(r"The (\d+) Pokémon additions", text)
        pokemon_additions_count = int(additions_m.group(1)) if additions_m else None

        megas_m = re.search(r"new Mega Evolutions listed here:\s*(.*?)(?:In addition to the Mega Stones|$)", text)
        new_megas = _split_mega_names(megas_m.group(1)) if megas_m else []

        items_m = re.search(rf"added in Regulation Set {code}:\s*(.*?)(?:Regulation Set|Twitter\s*Youtube|$)", text)
        new_items = _tokenize_known_items(items_m.group(1), known_items_by_len_desc) if items_m else []

        tournaments = []
        for m in LINK_RE.finditer(section_html):
            label = html_mod.unescape(m.group(1)).strip()
            if any(k in label.lower() for k in TOURNAMENT_KEYWORDS):
                tournaments.append(label)

        regulations.append({
            "code": code,
            "order_index": i,
            "date_start": date_start,
            "date_end": date_end,
            "description": description,
            "pokemon_additions_count": pokemon_additions_count,
            "new_megas": new_megas,
            "new_items": new_items,
            "tournaments": tournaments,
        })
    return regulations


def populate_regulations(conn):
    known_items = sorted(
        {r[0] for r in conn.execute("SELECT display_name FROM items WHERE display_name IS NOT NULL").fetchall()},
        key=len, reverse=True,
    )

    print(f"Descargando {URL}...")
    # Sin caché: aquí se documenta la regulación VIGENTE, que cambia.
    html_text = get_text(URL, use_cache=False)
    regulations = _parse_sections(html_text, known_items)

    conn.execute("DELETE FROM regulations")
    for reg in regulations:
        conn.execute(
            """INSERT INTO regulations
               (code, order_index, date_start, date_end, description,
                pokemon_additions_count, new_megas, new_items, tournaments, source_url)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                reg["code"], reg["order_index"], reg["date_start"], reg["date_end"], reg["description"],
                reg["pokemon_additions_count"], json.dumps(reg["new_megas"]), json.dumps(reg["new_items"]),
                json.dumps(reg["tournaments"]), URL,
            ),
        )
    conn.commit()
    print(f"Regulaciones guardadas: {len(regulations)}")
    for reg in regulations:
        print(f"  {reg['code']}: +{reg['pokemon_additions_count'] or 0} pokémon, "
              f"+{len(reg['new_megas'])} megas, +{len(reg['new_items'])} objetos")


def main():
    conn = db.get_connection()
    db.create_schema(conn)
    populate_regulations(conn)
    conn.close()


if __name__ == "__main__":
    main()
