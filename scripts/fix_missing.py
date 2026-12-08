import sqlite3, json
DB = 'pokedex.db'
FMT = 'Champions PE'

SETS = [
    ('arcanine', 'Intimidate Attacker', 'Intimidate', ['Sitrus Berry', 'Lum Berry'], 'Jolly',
     {'hp': 4, 'atk': 252, 'spe': 252}, ['Extreme Speed', 'Flare Blitz', 'Close Combat', 'Protect']),
    ('beedrill', 'Swarm Attacker', 'Sniper', ['Focus Sash', 'Life Orb'], 'Jolly',
     {'hp': 4, 'atk': 252, 'spe': 252}, ['Poison Jab', 'X-Scissor', 'Knock Off', 'Protect']),
    ('blastoise', 'Torrent Support', 'Torrent', ['Assault Vest', 'Sitrus Berry'], 'Modest',
     {'hp': 252, 'spa': 172, 'spd': 84}, ['Scald', 'Ice Beam', 'Aura Sphere', 'Protect']),
    ('pidgeot', 'No Guard Attacker', 'No Guard', ['Choice Specs', 'Life Orb'], 'Timid',
     {'hp': 4, 'spa': 252, 'spe': 252}, ['Hurricane', 'Heat Wave', 'Hyper Voice', 'Protect']),
    ('gourgeist-average', 'Frisk Support', 'Frisk', 'Sitrus Berry', 'Careful',
     {'hp': 252, 'def': 120, 'spd': 136}, ['Shadow Sneak', 'Will-O-Wisp', 'Synthesis', 'Protect']),
]

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
ins = 0
for name, set_name, ability, item, nature, evs, moves in SETS:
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
