#!/usr/bin/env node
// Exporta los movimientos del mod de Pokémon Champions de Pokémon Showdown
// (y los mismos campos del Gen 9 base, para poder comparar).
//
// Uso: node export_moves.js <salida.json> [mod] [baseMod=gen9]
//
// Showdown NO viene de npm: lo descarga/compila src/populate_showdown.py en
// %LOCALAPPDATA%/pokemon-champions-wiki/showdown/<sha> (fuera de OneDrive), fijado al commit SHOWDOWN_SHA de ese
// fichero (el paquete npm va por detrás de las regulaciones). Para subir de
// versión basta cambiar ese SHA en populate_showdown.py y re-ejecutar el
// pipeline; se recompila solo. populate_showdown pasa la ruta en SHOWDOWN_DIR.
//
// Mod actual: se deduce de config/formats.ts (vía Dex.formats), cogiendo el
// formato "[Gen 9 Champions] VGC 2026 Reg M-<letra>" de letra más alta; su
// `mod` es el vigente (hoy Reg M-D -> 'champions'). El mod de la regulación
// anterior es el del formato VGC más reciente cuyo mod sea distinto (hoy
// M-B -> 'championsregmb'; M-C comparte mod 'champions', solo cambia el
// banlist). Con ese par se exportan los datos "prev" para comparar regulaciones.
// Pasar [mod] como 2º argumento fuerza uno concreto (sin comparación).
const fs = require('fs');
const path = require('path');
const sdDir = process.env.SHOWDOWN_DIR || path.join(__dirname, 'vendor', 'pokemon-showdown');
const { Dex } = require(path.join(sdDir, 'dist', 'sim'));

const outPath = process.argv[2] || path.join(__dirname, 'moves.json');
const baseMod = process.argv[4] || 'gen9';

// Regulaciones VGC de Champions: [{reg:'M-D', letter, mod, name}] de más nueva a más vieja.
const regs = Dex.formats.all()
  .map(f => ({ f, m: /^\[Gen 9 Champions\] VGC 2026 Reg (M-([A-Z]))$/.exec(f.name) }))
  .filter(x => x.m)
  .map(x => ({ reg: x.m[1], letter: x.m[2], mod: x.f.mod, name: x.f.name }))
  .sort((a, b) => b.letter.localeCompare(a.letter));
if (!regs.length) {
  console.error('No hay formatos "[Gen 9 Champions] VGC 2026 Reg M-?" en esta versión de Showdown.');
  process.exit(2);
}
const current = regs[0];
const champMod = process.argv[3] || current.mod;
const prevReg = process.argv[3] ? null : regs.find(r => r.mod !== current.mod);
const allMods = [...new Set(regs.map(r => r.mod))];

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
    // Golpes múltiples: número fijo (2) o [min, max] (2-5). `multiaccuracy`
    // = cada golpe tira precisión (Triple Axel, Population Bomb): pueden ser
    // de 1 a `multihit` golpes. `willCrit` = siempre crítico (Surging Strikes).
    multihit: m.multihit === undefined ? null : m.multihit,
    multiaccuracy: !!m.multiaccuracy,
    willCrit: !!m.willCrit,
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
    // Legal en Champions (sin isNonstandard: ni "Past" ni "Future"...).
    // prune_roster.py conserva estas especies aunque nadie las use todavía.
    legal: !s.isNonstandard,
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

// Regulación anterior (otro mod): mismos datos para calcular qué cambió entre
// regulaciones (movimientos, legalidad de objetos, learnsets).
let prev = null;
if (prevReg) {
  const pm = Dex.mod(prevReg.mod);
  prev = {
    reg: prevReg.reg,
    mod: prevReg.mod,
    moves: pm.moves.all().filter(m => m.num > 0 && !/^Hidden Power /.test(m.name)).map(pick),
    items: pm.items.all().filter(i => i.num > 0 && !i.isNonstandard).map(i => ({ id: i.id, name: i.name })),
    species: pm.species.all().filter(s => s.num > 0)
      .map(s => ({ id: s.id, learnset: [...pm.species.getMovePool(s.id)].sort() })),
  };
}

fs.mkdirSync(path.dirname(path.resolve(outPath)), { recursive: true });
fs.writeFileSync(outPath, JSON.stringify({
  mod: champMod,
  baseMod,
  format: current.name,
  regulation: current.reg,
  mods: regs.map(r => ({ reg: r.reg, mod: r.mod })),
  allMods,
  showdownVersion: JSON.parse(fs.readFileSync(path.join(sdDir, 'package.json'), 'utf8')).version,
  moves,
  species,
  abilities,
  items,
  prev,
}));
console.log(`${moves.length} movimientos, ${species.length} especies y ${abilities.length} habilidades exportados (mod '${champMod}', ${current.reg}) -> ${outPath}`);
