"""Exportación a formato Showdown/Pokepaste (módulo puro, sin acceso a BD).

Convenciones de Pokémon Champions:
  * La BD guarda los repartos como Puntos de Esfuerzo (PE, 0-32 por stat).
    Se exportan como líneas "EVs:" con 1 PE = 8 EVs, que es lo que espera el
    importador (`web._parse_pokepaste` + `web._ev_to_pe`), así que exportar e
    importar es un viaje de ida y vuelta (32 PE -> 256 EVs -> 32 PE).
  * Las formas Mega se exportan como la especie base llevando la piedra
    (Showdown no tiene "Charizard-Mega-X" como especie elegible en equipo).
  * Nivel 50 (el de Champions); "Tera Type" solo si el set lo tiene.
"""
import re

PE_TO_EV = 8
_STAT_ORDER = (("hp", "HP"), ("atk", "Atk"), ("def", "Def"),
               ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe"))

_MEGA_RE = re.compile(r"-mega(?:-[xyz])?$", re.IGNORECASE)

# Nombres cuyo slug no se reconstruye con solo "Title-Case". El importador
# quita puntos y comillas al slugificar, así que estos también casan.
_SPECIES_DISPLAY = {
    "mr-mime": "Mr. Mime", "mr-rime": "Mr. Rime", "mime-jr": "Mime Jr.",
    "mr-mime-galar": "Mr. Mime-Galar",
}


def base_species_slug(slug):
    """'charizard-mega-x' -> 'charizard'; las formas no Mega no cambian."""
    return _MEGA_RE.sub("", slug or "")


def is_mega(slug):
    return bool(_MEGA_RE.search(slug or ""))


def _title(text):
    """'body-press' -> 'Body Press'; un nombre ya con formato se respeta."""
    text = (text or "").strip()
    if text and text == text.lower() and ("-" in text or " " in text or text.isalpha()):
        return " ".join(w.capitalize() for w in text.replace("-", " ").split())
    return text


def species_display(slug):
    """Slug de la BD -> nombre de especie Showdown ('raichu-alola' ->
    'Raichu-Alola'). Las Megas se reducen a su especie base."""
    slug = base_species_slug(slug)
    if slug.lower() in _SPECIES_DISPLAY:
        return _SPECIES_DISPLAY[slug.lower()]
    return "-".join(p.capitalize() if p.lower() != "z" else "Z" for p in slug.split("-"))


def _first(value):
    """None | str | list -> primer valor no vacío (los sets de torneo pueden
    traer varias opciones; se exporta la primera)."""
    if isinstance(value, (list, tuple)):
        for v in value:
            v = _first(v)
            if v:
                return v
        return ""
    return (value or "").strip() if isinstance(value, str) else ""


def format_set(species, *, item=None, ability=None, nature=None, pe=None,
               moves=(), level=50, tera=None, ivs=None):
    """Paste Showdown de un set. `pe` = dict de Puntos de Esfuerzo (claves
    hp/atk/def/spa/spd/spe, 0-32); `ivs` = dict de IVs distintos de 31."""
    item = _first(item)
    head = species_display(species)
    if item:
        head += f" @ {item}"
    lines = [head]
    ability = _first(ability)
    if ability:
        lines.append(f"Ability: {_title(ability)}")
    if level and int(level) != 100:
        lines.append(f"Level: {int(level)}")
    tera = _first(tera)
    if tera:
        lines.append(f"Tera Type: {_title(tera)}")
    if isinstance(pe, (list, tuple)):
        pe = pe[0] if pe else {}
    evs = [f"{int(pe.get(key, 0)) * PE_TO_EV} {label}" for key, label in _STAT_ORDER
           if pe and int(pe.get(key, 0) or 0) > 0]
    if evs:
        lines.append("EVs: " + " / ".join(evs))
    nature = _first(nature)
    if nature:
        lines.append(f"{nature.capitalize()} Nature")
    if isinstance(ivs, (list, tuple)):
        ivs = ivs[0] if ivs else {}
    ivl = [f"{int(ivs[key])} {label}" for key, label in _STAT_ORDER
           if ivs and key in ivs and int(ivs[key]) != 31]
    if ivl:
        lines.append("IVs: " + " / ".join(ivl))
    for move in moves or ():
        move = _first(move)
        if move:
            lines.append(f"- {_title(move)}")
    return "\n".join(lines)


def format_team(sets):
    """Paste de un equipo: `sets` es una lista de dicts con los argumentos de
    `format_set` (incluida la clave `species`)."""
    return "\n\n".join(format_set(**s) for s in sets)
