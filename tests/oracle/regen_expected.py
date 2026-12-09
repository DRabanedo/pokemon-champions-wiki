#!/usr/bin/env python3
"""Regenera el campo `expected` de tests/fixtures/calc_cases.json con @smogon/calc.

Cuándo usarlo: solo cuando cambia A PROPÓSITO el comportamiento de la
calculadora (p. ej. se corrige una mecánica) o se añaden casos nuevos al
fixture. NUNCA para "arreglar" un test rojo sin entender por qué: un fallo
significa que la calculadora se ha desviado del oráculo.

Requiere Node. Instala @smogon/calc (versión fijada en package.json) la
primera vez. Uso:  python tests/oracle/regen_expected.py
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent / "fixtures" / "calc_cases.json"


def main():
    npm = shutil.which("npm")
    node = shutil.which("node")
    if not (npm and node):
        sys.exit("Hace falta Node.js (node y npm en el PATH).")
    if not (HERE / "node_modules" / "@smogon" / "calc").exists():
        subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=HERE, check=True)
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
    result = subprocess.run([node, "oracle.js", str(FIXTURE)], cwd=HERE,
                            capture_output=True, text=True, check=True, encoding="utf-8")
    expected = json.loads(result.stdout)
    if len(expected) != len(cases):
        sys.exit("El oráculo devolvió un número distinto de resultados.")
    changed = 0
    for case, exp in zip(cases, expected):
        if case.get("expected") != exp:
            changed += 1
        case["expected"] = exp
    FIXTURE.write_text(json.dumps(cases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(cases)} casos, {changed} expectativas cambiadas.")


if __name__ == "__main__":
    main()
