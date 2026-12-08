#!/usr/bin/env python3
"""Populates the `priority` column of the `moves` table.

The pokebase.app API does not expose move priority, so this script uses a
hardcoded map of every non-zero-priority move in mainline Pokémon (Gen 9).
Every move not listed here gets priority = 0.

Run from the project root:
    python scripts/fix_move_priority.py
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "pokedex.db"

# Standard Gen 9 priority map (slug -> priority).
# Only non-zero entries are listed; everything else defaults to 0.
PRIORITY_MAP: dict[str, int] = {
    # +5
    "helping-hand": 5,

    # +4  (protection moves)
    "baneful-bunker": 4,
    "detect": 4,
    "endure": 4,
    "kings-shield": 4,
    "magic-coat": 4,
    "max-guard": 4,
    "obstruct": 4,
    "protect": 4,
    "silk-trap": 4,
    "snatch": 4,
    "spiky-shield": 4,

    # +3
    "fake-out": 3,
    "follow-me": 3,
    "quick-guard": 3,
    "rage-powder": 3,
    "wide-guard": 3,

    # +2
    "extreme-speed": 2,
    "extremespeed": 2,
    "feint": 2,
    "first-impression": 2,

    # +1  (priority attacking/utility moves)
    "accelerock": 1,
    "ally-switch": 1,
    "aqua-jet": 1,
    "baby-doll-eyes": 1,
    "bide": 1,
    "bullet-punch": 1,
    "ice-shard": 1,
    "jet-punch": 1,
    "mach-punch": 1,
    "quick-attack": 1,
    "shadow-sneak": 1,
    "sucker-punch": 1,
    "vacuum-wave": 1,
    "water-shuriken": 1,

    # -1  (nothing widespread, skip)

    # -3  (slow charge moves)
    "beak-blast": -3,
    "focus-punch": -3,
    "shell-trap": -3,

    # -5  (after-you retaliation)
    "counter": -5,
    "metal-burst": -5,
    "mirror-coat": -5,

    # -6  (phazing)
    "circle-throw": -6,
    "dragon-tail": -6,
    "roar": -6,
    "whirlwind": -6,

    # -7  (room moves — reversed turn order)
    "trick-room": -7,
}


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Set everything to 0 first, then apply overrides
    conn.execute("UPDATE moves SET priority = 0")
    updated = 0
    not_found = []
    for slug, prio in PRIORITY_MAP.items():
        cur = conn.execute("UPDATE moves SET priority = ? WHERE name = ?", (prio, slug))
        if cur.rowcount:
            updated += 1
        else:
            not_found.append((slug, prio))

    conn.commit()

    total = conn.execute("SELECT COUNT(*) FROM moves").fetchone()[0]
    non_zero = conn.execute("SELECT COUNT(*) FROM moves WHERE priority != 0").fetchone()[0]
    print(f"Total moves: {total}")
    print(f"Set to 0 (normal priority): {total - non_zero}")
    print(f"Non-zero priority applied: {non_zero}")
    print()

    if not_found:
        print(f"WARNING — {len(not_found)} slugs in the map had no match in DB:")
        for s, p in not_found:
            print(f"  {s}: {p}")
        print()

    print("Non-zero priority moves in DB:")
    for r in conn.execute(
        "SELECT name, priority FROM moves WHERE priority != 0 ORDER BY priority DESC, name"
    ).fetchall():
        print(f"  {r['name']:40s}  {r['priority']:+d}")

    conn.close()


if __name__ == "__main__":
    main()
