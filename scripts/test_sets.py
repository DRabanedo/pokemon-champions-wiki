import sys; sys.path.insert(0, 'src')
from web import app, get_db, _set_options_for_pokemon

with app.app_context():
    conn = get_db()
    for name in ['garchomp', 'greninja', 'aegislash-shield', 'blaziken']:
        row = conn.execute('SELECT id FROM pokemon WHERE name=?', (name,)).fetchone()
        if not row:
            print(name, '-> NOT IN DB'); continue
        sets = _set_options_for_pokemon(conn, row['id'])
        print(f'\n{name} ({len(sets)} sets):')
        for s in sets:
            print(f"  {s['label']}  | evs={s['evs']} | moves={s['moves']}")
