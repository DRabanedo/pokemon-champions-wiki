import sqlite3, json
DB = 'pokedex.db'
FMT = 'Champions PE'

FIXES = [
    ('pyroar-male', 'Unnerve Attacker', 'Unnerve', ['Choice Specs', 'Life Orb'], 'Timid',
     {'hp': 4, 'spa': 252, 'spe': 252}, ['Heat Wave', 'Dark Pulse', 'Hyper Voice', 'Protect']),
    ('meowstic-male', 'Prankster Support', 'Prankster', 'Sitrus Berry', 'Timid',
     {'hp': 252, 'def': 76, 'spd': 180}, ['Psybeam', 'Thunder Wave', 'Helping Hand', 'Protect']),
    ('meowstic-female', 'Competitive Attacker', 'Competitive', 'Life Orb', 'Timid',
     {'hp': 4, 'spa': 252, 'spe': 252}, ['Psychic', 'Shadow Ball', 'Thunderbolt', 'Protect']),
    ('aegislash-shield', 'Stance Change TR', 'Stance Change', ['Weakness Policy', 'Life Orb'], 'Brave',
     {'hp': 252, 'atk': 252, 'spd': 4}, ['Shadow Sneak', 'Sacred Sword', 'Iron Head', "King's Shield"]),
    ('gourgeist-average', 'Frisk Support', 'Frisk', 'Sitrus Berry', 'Careful',
     {'hp': 252, 'def': 120, 'spd': 136}, ['Shadow Sneak', 'Will-O-Wisp', 'Synthesis', 'Protect']),
]

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
ins = 0
for name, set_name, ability, item, nature, evs, moves in FIXES:
    row = conn.execute('SELECT id FROM pokemon WHERE name=?', (name,)).fetchone()
    if not row:
        print('NOT FOUND:', name)
        continue
    conn.execute(
        'INSERT INTO competitive_sets (pokemon_id, format, set_name, ability, item, nature, evs, ivs, moves) VALUES (?,?,?,?,?,?,?,?,?)',
        (row['id'], FMT, set_name, json.dumps(ability), json.dumps(item),
         json.dumps(nature), json.dumps(evs), json.dumps({}), json.dumps(moves))
    )
    ins += 1
conn.commit()
print('Inserted:', ins)
