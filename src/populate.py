"""ETL: descarga datos de PokeAPI y los inserta en pokedex.db.

Orden de pasos (importa porque los movimientos necesitan los tipos,
y los pokémon necesitan tipos, habilidades, movimientos y especies):

1. Tipos (+ tabla de efectividad)
2. Habilidades
3. Movimientos
4. Especies de pokémon
5. Pokémon (formas individuales)
"""

import argparse
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from tqdm import tqdm

from . import api_client, db
from .api_client import BASE_URL, id_from_url

STAT_NAME_TO_COLUMN = {
    "hp": "hp",
    "attack": "attack",
    "defense": "defense",
    "special-attack": "special_attack",
    "special-defense": "special_defense",
    "speed": "speed",
}


def fetch_all(urls, workers, desc):
    """Descarga cada URL (en paralelo). Devuelve (detalles_ok, urls_fallidas).

    Un fallo puntual de PokeAPI en un recurso no debe abortar todo el ETL:
    se omite, se reporta, y una ejecución posterior lo recogerá gracias a la caché.
    """
    results = []
    failed = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_url = {executor.submit(api_client.get_json, url): url for url in urls}
        for future in tqdm(as_completed(future_to_url), total=len(urls), desc=desc):
            url = future_to_url[future]
            try:
                results.append(future.result())
            except Exception as exc:
                failed.append((url, exc))
    if failed:
        print(f"\n  [!] {len(failed)} elemento(s) no se pudieron descargar (vuelve a ejecutar el script para reintentarlos):")
        for url, exc in failed:
            print(f"      {url}: {exc}")
    return results, failed


def _english_effect(effect_entries):
    for entry in effect_entries:
        if entry["language"]["name"] == "en":
            return entry.get("effect"), entry.get("short_effect")
    return None, None


_CHANCE_PHRASE = re.compile(r"\ba (higher |separate )?chance to\b(?=(?P<rest>[^.]{0,60}))")


def _move_chances(detail):
    """(chance genérica, chance de flinch) de un movimiento de PokeAPI.

    PokeAPI ya no deja el marcador `$effect_chance` en los textos, así que el
    porcentaje hay que reinsertarlo; `effect_chance` es la fuente principal y
    `meta.*_chance` el respaldo si viene a null.
    """
    meta = detail.get("meta") or {}
    chance = detail.get("effect_chance")
    if chance is None:
        chance = meta.get("ailment_chance") or meta.get("stat_chance") or meta.get("flinch_chance") or None
    flinch = meta.get("flinch_chance") or chance
    return chance, flinch


def _apply_effect_chance(text, chance, flinch_chance=None):
    """Inserta el porcentaje en "a chance to ..." (-> "a 30% chance to ...").

    Soporta también el marcador `$effect_chance` por si PokeAPI lo devuelve.
    Un 100 % no es una "chance", así que esos textos se dejan como están.
    """
    if not text or chance is None:
        return text
    text = text.replace("$effect_chance", str(chance))
    if chance >= 100:
        return text

    def repl(m):
        pct = flinch_chance if "flinch" in m.group("rest") and flinch_chance else chance
        return f"a {m.group(1) or ''}{pct}% chance to"

    return _CHANCE_PHRASE.sub(repl, text)


def _name_for_lang(names, lang="es"):
    """Nombre localizado de un recurso de PokeAPI (`names[]`), o None."""
    for entry in names or []:
        if entry["language"]["name"] == lang and entry.get("name"):
            return entry["name"]
    return None


def _flavor_for_lang(entries, lang="es"):
    """Último texto descriptivo (flavor_text) del idioma pedido, o None."""
    found = None
    for entry in entries or []:
        if entry["language"]["name"] == lang:
            found = (entry.get("flavor_text") or "").replace("\n", " ").replace("\f", " ").strip() or found
    return found


# Sufijos de forma -> plantilla del nombre español cuando PokeAPI no trae el
# nombre de la forma en español (p.ej. "charizard-mega-x" -> "Mega-Charizard X").
_FORM_SUFFIXES = (
    ("-mega-x", "Mega-{} X"), ("-mega-y", "Mega-{} Y"), ("-mega-z", "Mega-{} Z"), ("-mega", "Mega-{}"),
    ("-primal", "{} Primigenio"),
    # Razas de Tauros de Paldea: PokeAPI no trae nombre español y las tres
    # caerían en "Tauros de Paldea" (van antes que "-paldea").
    ("-paldea-combat-breed", "{} de Paldea (Raza Combatiente)"),
    ("-paldea-blaze-breed", "{} de Paldea (Raza Ardiente)"),
    ("-paldea-aqua-breed", "{} de Paldea (Raza Acuática)"),
    # Formas por sexo (Basculegion no trae nombre español de forma en PokeAPI).
    ("-female", "{} (Hembra)"), ("-male", "{} (Macho)"),
    ("-alola", "{} de Alola"), ("-galar", "{} de Galar"),
    ("-hisui", "{} de Hisui"), ("-paldea", "{} de Paldea"),
)


def spanish_form_name(slug, species_es, form_names_es=None, species_slug=None):
    """Nombre español de una forma de pokémon.

    1) `form_names_es` si PokeAPI lo trae (pokemon-form `names`);
    2) plantilla por sufijo (Mega, regionales...) sobre el nombre de especie;
    3) "Especie (Forma)" con la forma en inglés.
    """
    if form_names_es:
        return form_names_es
    for suffix, template in _FORM_SUFFIXES:
        if slug.endswith(suffix) or f"{suffix}-" in slug:
            return template.format(species_es)
    if species_slug and slug.startswith(species_slug + "-"):
        form = " ".join(w.capitalize() for w in slug[len(species_slug) + 1:].split("-"))
        return f"{species_es} ({form})"
    return species_es


def _english_flavor_text(entries):
    for entry in entries:
        if entry["language"]["name"] == "en":
            return entry["flavor_text"].replace("\n", " ").replace("\f", " ")
    return None


def populate_types(conn, workers):
    # Los listados (a diferencia del detalle de cada recurso) se piden
    # siempre en fresco: son la única forma de detectar recursos nuevos
    # (tipos, habilidades, movimientos, especies, pokémon) en una recarga.
    list_data = api_client.get_json(f"{BASE_URL}/type?limit=100", use_cache=False)
    urls = [r["url"] for r in list_data["results"]]
    details, failed = fetch_all(urls, workers, "Tipos")
    details = [d for d in details if d["id"] < 10000]

    type_rows = [(d["id"], d["name"]) for d in details]
    conn.executemany(
        "INSERT OR REPLACE INTO types (id, name, name_es) VALUES (?, ?, ?)",
        [(d["id"], d["name"], _name_for_lang(d.get("names"))) for d in details],
    )

    effectiveness_rows = []
    for detail in details:
        for relation_key, multiplier in (
            ("double_damage_to", 2.0),
            ("half_damage_to", 0.5),
            ("no_damage_to", 0.0),
        ):
            for target in detail["damage_relations"][relation_key]:
                effectiveness_rows.append((detail["id"], id_from_url(target["url"]), multiplier))

    # Antes de reinsertar: si una relación de tipo ya no aplica (PokeAPI la
    # quitó/cambió desde la última vez), "INSERT OR REPLACE" no la borraría
    # por sí solo — solo sobreescribe filas que coinciden en (ataque,
    # defensa), nunca limpia las que sobran.
    type_ids = [d["id"] for d in details]
    if type_ids:
        placeholders = ",".join("?" * len(type_ids))
        conn.execute(f"DELETE FROM type_effectiveness WHERE attacking_type_id IN ({placeholders})", type_ids)

    conn.executemany(
        "INSERT OR REPLACE INTO type_effectiveness (attacking_type_id, defending_type_id, multiplier) VALUES (?, ?, ?)",
        effectiveness_rows,
    )
    conn.commit()
    return {name: id_ for id_, name in type_rows}, len(failed)


def populate_natures(conn, workers):
    """Naturalezas con su nombre en español (para la interfaz en español)."""
    list_data = api_client.get_json(f"{BASE_URL}/nature?limit=100", use_cache=False)
    urls = [r["url"] for r in list_data["results"]]
    details, failed = fetch_all(urls, workers, "Naturalezas")
    conn.executemany(
        "INSERT OR REPLACE INTO natures (id, name, name_es) VALUES (?, ?, ?)",
        [(d["id"], d["name"], _name_for_lang(d.get("names"))) for d in details],
    )
    conn.commit()
    return len(failed)


def populate_abilities(conn, workers, limit):
    list_data = api_client.get_json(f"{BASE_URL}/ability?limit=10000", use_cache=False)
    results = list_data["results"][:limit] if limit else list_data["results"]
    urls = [r["url"] for r in results]
    details, failed = fetch_all(urls, workers, "Habilidades")

    rows = []
    for d in details:
        effect, short_effect = _english_effect(d.get("effect_entries", []))
        rows.append((d["id"], d["name"], effect, short_effect, d["generation"]["name"],
                     _name_for_lang(d.get("names")), _flavor_for_lang(d.get("flavor_text_entries"))))

    conn.executemany(
        """INSERT OR REPLACE INTO abilities
           (id, name, effect, short_effect, generation, name_es, flavor_es) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.commit()
    return len(failed)


def populate_moves(conn, workers, limit, type_name_to_id):
    list_data = api_client.get_json(f"{BASE_URL}/move?limit=10000", use_cache=False)
    results = list_data["results"][:limit] if limit else list_data["results"]
    urls = [r["url"] for r in results]
    details, failed = fetch_all(urls, workers, "Movimientos")

    rows = []
    for d in details:
        effect, short_effect = _english_effect(d.get("effect_entries", []))
        chance, flinch_chance = _move_chances(d)
        effect = _apply_effect_chance(effect, chance, flinch_chance)
        short_effect = _apply_effect_chance(short_effect, chance, flinch_chance)
        damage_class = d["damage_class"]["name"] if d.get("damage_class") else None
        rows.append((
            d["id"],
            d["name"],
            type_name_to_id.get(d["type"]["name"]),
            d.get("power"),
            d.get("pp"),
            d.get("accuracy"),
            d.get("priority"),
            damage_class,
            effect,
            short_effect,
            d["generation"]["name"],
            d["target"]["name"] if d.get("target") else None,
            _name_for_lang(d.get("names")),
            _flavor_for_lang(d.get("flavor_text_entries")),
        ))

    conn.executemany(
        """INSERT OR REPLACE INTO moves
           (id, name, type_id, power, pp, accuracy, priority, damage_class, effect, short_effect, generation, target,
            name_es, flavor_es)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.commit()
    return len(failed)


def populate_species(conn, workers, limit):
    list_data = api_client.get_json(f"{BASE_URL}/pokemon-species?limit=10000", use_cache=False)
    results = list_data["results"][:limit] if limit else list_data["results"]
    urls = [r["url"] for r in results]
    details, failed = fetch_all(urls, workers, "Especies")

    rows = []
    for d in details:
        evolves_from = d.get("evolves_from_species")
        evolves_from_id = id_from_url(evolves_from["url"]) if evolves_from else None
        rows.append((
            d["id"],
            d["name"],
            d["generation"]["name"],
            d.get("capture_rate"),
            d.get("base_happiness"),
            int(d.get("is_legendary", False)),
            int(d.get("is_mythical", False)),
            evolves_from_id,
            _english_flavor_text(d.get("flavor_text_entries", [])),
            d["color"]["name"] if d.get("color") else None,
            d["habitat"]["name"] if d.get("habitat") else None,
            _name_for_lang(d.get("names")),
            _flavor_for_lang(d.get("flavor_text_entries")),
        ))

    conn.executemany(
        """INSERT OR REPLACE INTO pokemon_species
           (id, name, generation, capture_rate, base_happiness, is_legendary, is_mythical,
            evolves_from_species_id, flavor_text, color, habitat, name_es, flavor_es)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.commit()
    return len(failed)


def _form_name_es(form):
    """(nombre completo, solo la forma) en español de un recurso pokemon-form.
    `names` trae el nombre completo; `form_names` a veces es completo ("Rotom
    Calor") y a veces solo la forma ("Hembra")."""
    return _name_for_lang(form.get("names")), _name_for_lang(form.get("form_names"))


def _pokemon_name_es(d, species_es, form_es):
    base = species_es.get(id_from_url(d["species"]["url"]))
    if not base:
        return None
    if d.get("is_default"):
        return base
    form_name = (d.get("forms") or [{}])[0].get("name")
    full, form_only = form_es.get(form_name) or (None, None)
    # `form_names` solo si ninguna plantilla de sufijo aplica: para regionales
    # trae "Forma de Alola", y el nombre de juego es "Raichu de Alola".
    has_template = any(d["name"].endswith(s) or f"{s}-" in d["name"] for s, _ in _FORM_SUFFIXES)
    if not full and form_only and not has_template:
        full = form_only if base.lower() in form_only.lower() else f"{base} ({form_only})"
    return spanish_form_name(d["name"], base, full, d["species"]["name"])


def populate_pokemon(conn, workers, limit, type_name_to_id):
    list_data = api_client.get_json(f"{BASE_URL}/pokemon?limit=10000", use_cache=False)
    results = list_data["results"][:limit] if limit else list_data["results"]
    urls = [r["url"] for r in results]
    details, failed = fetch_all(urls, workers, "Pokémon")

    pokemon_rows = []
    type_rows = []
    ability_rows = []
    move_rows = []

    # Nombres en español: la especie da el nombre base; las formas (Megas,
    # regionales...) usan el `names` de su pokemon-form si PokeAPI lo trae y,
    # si no, una plantilla por sufijo (ver spanish_form_name). El detalle de
    # cada forma se cachea como el resto de recursos.
    species_es = {r[0]: r[1] for r in conn.execute("SELECT id, name_es FROM pokemon_species")}
    form_urls = [d["forms"][0]["url"] for d in details if not d.get("is_default") and d.get("forms")]
    form_details, _form_failed = fetch_all(form_urls, workers, "Formas") if form_urls else ([], [])
    form_es = {f["name"]: _form_name_es(f) for f in form_details}

    for d in details:
        stats = {STAT_NAME_TO_COLUMN[s["stat"]["name"]]: s["base_stat"] for s in d["stats"]}
        sprites = d.get("sprites") or {}
        other_sprites = sprites.get("other") or {}
        # Formas muy nuevas a veces no tienen el sprite clásico (front_default)
        # todavía aunque ya tengan el resto de datos; home/official-artwork
        # existen casi siempre antes.
        sprite_url = (
            sprites.get("front_default")
            or (other_sprites.get("home") or {}).get("front_default")
            or (other_sprites.get("official-artwork") or {}).get("front_default")
        )
        pokemon_rows.append((
            d["id"],
            d["name"],
            id_from_url(d["species"]["url"]),
            d["height"],
            d["weight"],
            d.get("base_experience"),
            stats.get("hp"),
            stats.get("attack"),
            stats.get("defense"),
            stats.get("special_attack"),
            stats.get("special_defense"),
            stats.get("speed"),
            sprite_url,
            int(d.get("is_default", False)),
            _pokemon_name_es(d, species_es, form_es),
        ))

        for t in d["types"]:
            type_rows.append((d["id"], type_name_to_id.get(t["type"]["name"]), t["slot"]))

        for a in d["abilities"]:
            ability_rows.append((d["id"], id_from_url(a["ability"]["url"]), int(a["is_hidden"]), a["slot"]))

        move_levels = {}
        for m in d["moves"]:
            move_id = id_from_url(m["move"]["url"])
            for vgd in m["version_group_details"]:
                key = (move_id, vgd["move_learn_method"]["name"])
                level = vgd["level_learned_at"]
                if key not in move_levels or level > move_levels[key]:
                    move_levels[key] = level
        for (move_id, method), level in move_levels.items():
            move_rows.append((d["id"], move_id, method, level))

    # Antes de reinsertar: "INSERT OR REPLACE" en estas tablas solo sobreescribe
    # filas que coinciden en su clave (pokemon_id + type_id/ability_id/move_id),
    # nunca borra las que ya no deberían estar. Sin este borrado previo, un
    # tipo/habilidad/movimiento que un pokémon tuviera en una descarga antigua
    # (por un error de PokeAPI, un id reciclado al añadir formas nuevas, o un
    # bug ya corregido en esta misma base) se queda pegado para siempre, y con
    # cada recarga el pokémon va acumulando más habilidades/movimientos de los
    # que realmente tiene — exactamente el bug que mezclaba cosas como
    # "Illusion" en Basculegion o "Ball Fetch" en Charizard.
    pokemon_ids = [d["id"] for d in details]
    if pokemon_ids:
        placeholders = ",".join("?" * len(pokemon_ids))
        conn.execute(f"DELETE FROM pokemon_types WHERE pokemon_id IN ({placeholders})", pokemon_ids)
        conn.execute(f"DELETE FROM pokemon_abilities WHERE pokemon_id IN ({placeholders})", pokemon_ids)
        conn.execute(f"DELETE FROM pokemon_moves WHERE pokemon_id IN ({placeholders})", pokemon_ids)

    conn.executemany(
        """INSERT OR REPLACE INTO pokemon
           (id, name, species_id, height, weight, base_experience, hp, attack, defense,
            special_attack, special_defense, speed, sprite_url, is_default, name_es)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        pokemon_rows,
    )
    conn.executemany(
        "INSERT OR REPLACE INTO pokemon_types (pokemon_id, type_id, slot) VALUES (?, ?, ?)",
        type_rows,
    )
    conn.executemany(
        "INSERT OR REPLACE INTO pokemon_abilities (pokemon_id, ability_id, is_hidden, slot) VALUES (?, ?, ?, ?)",
        ability_rows,
    )
    conn.executemany(
        "INSERT OR REPLACE INTO pokemon_moves (pokemon_id, move_id, learn_method, level_learned_at) VALUES (?, ?, ?, ?)",
        move_rows,
    )
    # Filas que PokeAPI no refrescó (o sin nombre de forma): al menos el nombre de la especie.
    conn.execute(
        """UPDATE pokemon SET name_es = (SELECT s.name_es FROM pokemon_species s WHERE s.id = pokemon.species_id)
           WHERE name_es IS NULL""")
    conn.commit()
    inherit_base_form_moves(conn)
    return len(failed)


def inherit_base_form_moves(conn):
    """PokeAPI no da learnset a las Megas: copia los movimientos de la forma
    por defecto (is_default = 1) de la misma especie a todo pokémon que se
    quede con 0 filas en pokemon_moves. No toca habilidades (las Megas
    tienen las suyas). Devuelve los nombres de los pokémon actualizados."""
    targets = conn.execute(
        """SELECT p.id, p.name FROM pokemon p
           WHERE NOT EXISTS (SELECT 1 FROM pokemon_moves pm WHERE pm.pokemon_id = p.id)
             AND p.is_default = 0"""
    ).fetchall()
    updated = []
    for t in targets:
        cur = conn.execute(
            """INSERT OR IGNORE INTO pokemon_moves (pokemon_id, move_id, learn_method, level_learned_at)
               SELECT ?, pm.move_id, pm.learn_method, pm.level_learned_at
               FROM pokemon_moves pm
               JOIN pokemon base ON base.id = pm.pokemon_id
               WHERE base.is_default = 1
                 AND base.species_id = (SELECT species_id FROM pokemon WHERE id = ?)""",
            (t[0], t[0]),
        )
        if cur.rowcount:
            updated.append(t[1])
    conn.commit()
    if updated:
        print(f"  Movimientos heredados de la forma base para {len(updated)} pokémon: {', '.join(updated)}")
    return updated


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Pobla pokedex.db con datos de PokeAPI")
    parser.add_argument("--workers", type=int, default=10, help="Peticiones HTTP concurrentes")
    parser.add_argument("--limit", type=int, default=None, help="Limitar elementos por categoría (para pruebas)")
    args = parser.parse_args()

    conn = db.get_connection()
    db.create_schema(conn)

    type_name_to_id, failed = populate_types(conn, args.workers)
    failed += populate_natures(conn, args.workers)
    failed += populate_abilities(conn, args.workers, args.limit)
    failed += populate_moves(conn, args.workers, args.limit, type_name_to_id)
    failed += populate_species(conn, args.workers, args.limit)
    failed += populate_pokemon(conn, args.workers, args.limit, type_name_to_id)

    conn.close()
    print("\n¡Listo! Base de datos creada en pokedex.db")
    if failed:
        print(f"({failed} elemento(s) no se pudieron descargar. Vuelve a ejecutar el script para reintentarlos.)")


if __name__ == "__main__":
    main()
