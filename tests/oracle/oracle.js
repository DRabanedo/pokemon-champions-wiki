const {calculate, Generations, Pokemon, Move, Field} = require('@smogon/calc');
const gen = Generations.get(9);
const cases = JSON.parse(require('fs').readFileSync(process.argv[2],'utf8'));
const out = cases.map(c => {
  const mk = (s) => new Pokemon(gen, s.name, {level: s.level||50, nature:'Hardy', ability: s.ability||'Pressure',
     item: s.item||undefined, status: s.status||undefined, boosts: s.boosts||{},
     evs: Object.fromEntries(['hp','atk','def','spa','spd','spe'].map(k=>[k,(s.pe&&s.pe[k]||0)*8])), ivs: {hp:31,atk:31,def:31,spa:31,spd:31,spe:31}});
  const a = mk(c.atk), d = mk(c.def);
  const f = new Field({gameType: c.singles?'Singles':'Doubles', weather: c.weather, terrain: c.terrain,
     attackerSide: {isHelpingHand: !!c.hh}, defenderSide: {isReflect:!!c.reflect, isLightScreen:!!c.ls, isAuroraVeil:!!c.av, isFriendGuard:!!c.fg}});
  let r; try { r = calculate(gen, a, d, new Move(gen, c.move, {isCrit: !!c.crit}), f);} catch(e){ return ["ERR", String(e).slice(0,80)]; }
  const rg = r.range();
  return [rg[0], rg[1]];
});
console.log(JSON.stringify(out));
