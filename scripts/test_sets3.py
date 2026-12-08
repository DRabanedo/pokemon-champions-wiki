import sqlite3, json

def ev_to_pe(ev): return max(0, min(32, round(ev / 8)))

conn = sqlite3.connect('pokedex.db')
conn.row_factory = sqlite3.Row

for name in ['greninja', 'blaziken', 'aegislash-shield', 'cofagrigus']:
    pid = conn.execute('SELECT id FROM pokemon WHERE name=?', (name,)).fetchone()
    if not pid:
        print(name, '-> NOT IN DB'); continue
    rows = conn.execute(
        'SELECT format, set_name, evs, moves, item, nature, ability FROM competitive_sets WHERE pokemon_id=?',
        (pid['id'],)
    ).fetchall()
    print(name + ': ' + str(len(rows)) + ' set(s)')
    for r in rows:
        evs_raw = json.loads(r['evs'])
        evs_pe = {k: ev_to_pe(v) for k, v in evs_raw.items()}
        moves_raw = json.loads(r['moves'])
        moves = [s[0] if isinstance(s, list) else s for s in moves_raw]
        nat = json.loads(r['nature'])
        item = json.loads(r['item'])
        ab = json.loads(r['ability']) if r['ability'] else None
        print('  fmt=' + r['format'] + ' | ' + r['set_name'])
        print('    evs_pe=' + str(evs_pe) + ' nature=' + str(nat) + ' item=' + str(item))
        print('    moves=' + str(moves))
