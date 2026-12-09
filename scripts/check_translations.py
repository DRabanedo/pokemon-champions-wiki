#!/usr/bin/env python3
"""Comprueba src/translations/es.json contra el código.

Extrae todo texto fuente (inglés) marcado con `_("...")`, `tr("...")`,
`N_("...")`, `translate("...")` o `ngettext("...", "...", n)` en las plantillas
(src/templates/*.html, vía el parser de Jinja) y en los .py (vía `ast`), y
informa de:
  - FALTAN: claves usadas en el código que no están en es.json (error, exit 1)
  - SOBRAN: claves de es.json que ya no se usan en ninguna parte (aviso)

Uso: python scripts/check_translations.py
"""

import ast
import json
import sys
from pathlib import Path

from jinja2 import Environment, nodes

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "src" / "templates"
ES_JSON = ROOT / "src" / "translations" / "es.json"
SINGLE = {"_", "tr", "N_", "translate"}
PLURAL = {"ngettext"}


def _callee(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def python_keys(path):
    keys = set()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _callee(node.func)
        take = 1 if name in SINGLE else 2 if name in PLURAL else 0
        for arg in node.args[:take]:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                keys.add(arg.value)
    return keys


def template_keys(path):
    keys = set()
    env = Environment()
    tree = env.parse(path.read_text(encoding="utf-8"))
    for node in tree.find_all(nodes.Call):
        func = node.node
        name = func.name if isinstance(func, nodes.Name) else None
        take = 1 if name in SINGLE else 2 if name in PLURAL else 0
        for arg in node.args[:take]:
            if isinstance(arg, nodes.Const) and isinstance(arg.value, str):
                keys.add(arg.value)
    return keys


def collect_keys():
    """{clave: [archivos]} de todo el código."""
    found = {}
    for path in sorted((ROOT / "src").glob("*.py")):
        for key in python_keys(path):
            found.setdefault(key, []).append(path.name)
    for path in sorted(TEMPLATES.glob("*.html")):
        for key in template_keys(path):
            found.setdefault(key, []).append(path.name)
    return found


def check():
    found = collect_keys()
    es = json.loads(ES_JSON.read_text(encoding="utf-8"))
    missing = sorted(k for k in found if k not in es)
    unused = sorted(k for k in es if k not in found)
    return found, es, missing, unused


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    found, es, missing, unused = check()
    print(f"Claves en el código: {len(found)} | en es.json: {len(es)}")
    print(f"FALTAN ({len(missing)}):")
    for k in missing:
        print(f"  - {k!r}  [{', '.join(found[k])}]")
    print(f"SOBRAN ({len(unused)}):")
    for k in unused:
        print(f"  - {k!r}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
