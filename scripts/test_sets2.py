import sqlite3, json

def ev_to_pe(ev): return max(0, min(32, round(ev / 8)))

conn = sqlite3.connect('pokedex.db')
conn.row_factory = sqlite3.Row

for name in ['garchomp', 'greninja', 'blaziken', 'aegislash-shield']:
    pid = conn.execute('SELECT id FROM pokemon WHERE name=?', (name,)).fetchone()
    if not pid:
        print(name, '-> NOT IN DB'); continue
    rows = conn.execute('SELECT * FROM competitive_sets WHERE pokemon_id=? ORDER BY format', (pid['id'],)).fetchall()
    print(name + ':', len(rows), 'set(s)')
    for r in rows:
        evs_raw = json.loads(r['evs'])
        evs_pe = {k: ev_to_pe(v) for k, v in evs_raw.items()}
        moves_raw = json.loads(r['moves'])
        moves = [s[0] if isinstance(s, list) else s for s in moves_raw]
        fmt = r['format']
        sname = r['set_name']
        print('  [' + fmt + '] ' + sname + ' | pe=' + str(evs_pe) + ' | moves=' + str(moves))
