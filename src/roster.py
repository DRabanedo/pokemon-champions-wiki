"""Reglas compartidas sobre qué cuenta como "el roster de Pokémon Champions"
y cómo convertir un nombre de pokémon tal y como aparece en una fuente
externa (Smogon, metavgc.com, Victory Road...) al `pokemon.id` de pokedex.db.

Usado por populate_vgc.py, populate_champions.py, populate_replicas.py y
scripts/prune_roster.py — si un pokémon necesita un remap especial, se añade
UNA vez aquí y las tres fuentes lo heredan automáticamente.
"""

import json
from pathlib import Path

# Complemento (ya no la fuente principal): desde diciembre de 2026 la
# legalidad sale sola de Showdown (`champions_pokemon`, mod Champions vigente),
# y prune_roster.py la usa primero. Esta lista solo hace falta para algo legal
# que Showdown todavía no marque.
#
# Lista de referencia de pokémon confirmados como legales en Pokémon
# Champions, independientemente de si tienen algún set/equipo guardado ahora
# mismo (hay pokémon legales que sencillamente nadie ha usado en los torneos,
# estadísticas o equipos que rastreamos). No existe ninguna API fiable y
# siempre actualizada para esto (se intentó con pokebase.app y con el
# catálogo de metavgc.com; ver README § "Fuentes de datos"), así que esta
# lista se mantiene a mano: añade aquí cualquier pokémon nuevo que una
# regulación incorpore al juego. prune_roster.py conserva esta lista MÁS
# cualquier pokémon con datos reales (así nunca hace falta tocar esto para
# que aparezca un pokémon con uso real, solo para los que todavía no se usan).
_SEED_PATH = Path(__file__).parent / "champions_roster_seed.json"
SEED_ROSTER = frozenset(json.loads(_SEED_PATH.read_text(encoding="utf-8")))

# Pokémon Champions reales que alguna fuente nombra con un slug distinto al
# que usa PokeAPI, o que el juego trata como una única entrada aunque
# PokeAPI modele formas separadas (p.ej. por sexo). Mapea slug-de-la-fuente
# -> slug-real-en-pokedex.db.
SLUG_REMAPS = {
    "basculegion-male": "basculegion",
    "maushold-four": "maushold",
    "maushold-family-of-four": "maushold",
    "palafin-hero": "palafin",
    "mimikyu-disguised": "mimikyu",
    "meowstic-male": "meowstic",
    "meowstic-f-mega": "meowstic-mega",
    "pyroar-male": "pyroar",
    "morpeko-full-belly": "morpeko",
    "gourgeist-small": "gourgeist",
    "lucario-mega-z": "lucario-mega",
}

# Pokémon Champions reales sin ningún set competitivo guardado todavía (p.ej.
# porque pokebase/metavgc no los ha etiquetado aún), que prune_roster.py debe
# conservar igualmente.
KEEP_EXCEPTIONS = {"floette-eternal"}


def resolve_pokemon_id(conn, display_name):
    """Convierte un nombre de pokémon de una fuente externa (p.ej. 'Indeedee-F',
    'Charizard Mega Y', 'basculegion-male') al id de `pokemon` en pokedex.db,
    o None si no hay ninguna coincidencia razonable."""
    slug = display_name.lower().replace(".", "").replace("'", "").replace(" ", "-")
    slug = SLUG_REMAPS.get(slug, slug)

    row = conn.execute("SELECT id FROM pokemon WHERE name = ?", (slug,)).fetchone()
    if row:
        return row["id"]

    # Nombres genéricos sin forma (Tornadus, Urshifu, Ogerpon-Hearthflame...)
    # caen en la forma por defecto de PokeAPI.
    row = conn.execute(
        "SELECT id FROM pokemon WHERE name LIKE ? ORDER BY is_default DESC, id ASC LIMIT 1",
        (f"{slug}%",),
    ).fetchone()
    if row:
        return row["id"]

    # Última opción: alguna variante cosmética sin forma propia en PokeAPI
    # (p.ej. "alcremie-rainbow-swirl" -> "alcremie"); se prueba con el
    # nombre base quitando el último segmento hasta encontrar coincidencia.
    base = slug
    while "-" in base:
        base = base.rsplit("-", 1)[0]
        row = conn.execute("SELECT id FROM pokemon WHERE name = ?", (base,)).fetchone()
        if row:
            return row["id"]

    return None
