#!/usr/bin/env node
// Exporta los movimientos del mod de Pokémon Champions de Pokémon Showdown
// (y los mismos campos del Gen 9 base, para poder comparar).
//
// Uso: node export_moves.js <salida.json> [mod=champions] [baseMod=gen9]
//
// El mod "champions" es el de la regulación vigente (VGC 2026 Reg M-B);
// "championsregma" hereda de él y solo cambia objetos/formats-data. Si Showdown
// renombra el mod en otra temporada, pasarlo como 2º argumento.
const fs = require('fs');
const path = require('path');
const { Dex } = require('pokemon-showdown');

const outPath = process.argv[2] || path.join(__dirname, 'moves.json');
const champMod = process.argv[3] || 'champions';
const baseMod = process.argv[4] || 'gen9';

function pick(m) {
  return {
    id: m.id,
    name: m.name,
    num: m.num,
    type: m.type,
    category: m.category,
    basePower: m.basePower,
    // accuracy === true significa "nunca falla" -> null
    accuracy: m.accuracy === true ? null : m.accuracy,
    pp: m.pp,
    priority: m.priority,
    target: m.target,
    flags: Object.keys(m.flags || {}).sort(),
    secondary: m.secondary || null,
    secondaries: m.secondaries || null,
    // Algunos movimientos tienen el efecto en código y no en `secondaries`,
    // pero Sheer Force los potencia igual.
    hasSheerForce: !!m.hasSheerForce,
    desc: m.desc || '',
    shortDesc: m.shortDesc || '',
  };
}

let champ, base;
try {
  champ = Dex.mod(champMod);
  base = Dex.mod(baseMod);
} catch (e) {
  console.error(`No se pudo cargar el mod '${champMod}' / '${baseMod}': ${e.message}`);
  process.exit(2);
}
if (!champ.data || !champ.data.Moves || !champ.data.Moves.tackle) {
  console.error(`El mod '${champMod}' no existe en esta versión de pokemon-showdown.`);
  process.exit(2);
}

const moves = [];
for (const m of champ.moves.all()) {
  if (!(m.num > 0)) continue;
  // Showdown crea una variante por tipo ("Hidden Power Water"...) con el mismo id; nos quedamos con la genérica.
  if (/^Hidden Power /.test(m.name)) continue;  // (la genérica "Hidden Power" sí se exporta)
  const b = base.moves.get(m.id);
  const entry = pick(m);
  entry.base = b && b.exists ? pick(b) : null;
  moves.push(entry);
}

// Especies: solo lo que PokeAPI no da o puede no tener (nfe = aún puede
// evolucionar, para Eviolite; habilidades, para formas nuevas sin datos).
const species = [];
for (const s of champ.species.all()) {
  if (!(s.num > 0)) continue;
  species.push({
    id: s.id, name: s.name, nfe: !!s.nfe, abilities: s.abilities,
    // Movimientos usables en Champions (incluye los heredados de la forma
    // base/preevolución). Champions no tiene niveles: todo es "9M".
    learnset: [...champ.species.getMovePool(s.id)].sort(),
  });
}

// Textos de habilidades del mod (Champions cambia algunas, p. ej. Healer).
const abilities = [];
for (const a of champ.abilities.all()) {
  if (!(a.num > 0)) continue;
  abilities.push({ id: a.id, name: a.name, desc: a.desc || '', shortDesc: a.shortDesc || '' });
}

// Objetos legales en Champions según Showdown (sin isNonstandard). Sirve a
// prune_items.py para no borrar objetos legales sin uso registrado (bayas...).
const items = champ.items.all()
  .filter(i => i.num > 0 && !i.isNonstandard)
  .map(i => ({ id: i.id, name: i.name }));

fs.mkdirSync(path.dirname(path.resolve(outPath)), { recursive: true });
fs.writeFileSync(outPath, JSON.stringify({
  mod: champMod,
  baseMod,
  showdownVersion: require('pokemon-showdown/package.json').version,
  moves,
  species,
  abilities,
  items,
}));
console.log(`${moves.length} movimientos, ${species.length} especies y ${abilities.length} habilidades exportados (mod '${champMod}') -> ${outPath}`);
