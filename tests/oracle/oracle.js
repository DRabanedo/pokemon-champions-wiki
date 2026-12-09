const {calculate, Generations, Pokemon, Move, Field} = require('@smogon/calc');
const gen = Generations.get(9);
const cases = JSON.parse(require('fs').readFileSync(process.argv[2],'utf8'));
const STATS = ['hp','atk','def','spa','spd','spe'];
const out = cases.map(c => {
  const mk = (s) => {
    const opts = {level: s.level||50, nature:'Hardy', ability: s.ability||'Pressure',
     item: s.item||undefined, status: s.status||undefined, boosts: s.boosts||{},
     abilityOn: !!s.ability_on,
     evs: Object.fromEntries(STATS.map(k=>[k,(s.pe&&s.pe[k]||0)*8])), ivs: {hp:31,atk:31,def:31,spa:31,spd:31,spe:31}};
    const p = new Pokemon(gen, s.name, opts);
    // Vida actual en %: la web usa round(maxHP * pct / 100), mínimo 1.
    if (s.hp_pct && s.hp_pct < 100) opts.curHP = Math.max(1, Math.round(p.rawStats.hp * s.hp_pct / 100));
    return s.hp_pct && s.hp_pct < 100 ? new Pokemon(gen, s.name, opts) : p;
  };
  const a = mk(c.atk), d = mk(c.def);
  const ruin = c.ruin || {};
  const f = new Field({gameType: c.singles?'Singles':'Doubles', weather: c.weather, terrain: c.terrain,
     isSwordOfRuin: !!ruin.sword, isBeadsOfRuin: !!ruin.beads, isTabletsOfRuin: !!ruin.tablets, isVesselOfRuin: !!ruin.vessel,
     attackerSide: {isHelpingHand: !!c.hh, isBattery: !!c.battery, isPowerSpot: !!c.power_spot,
                    isSteelySpirit: !!c.steely_spirit, isFlowerGift: !!c.flower_gift_atk},
     defenderSide: {isReflect:!!c.reflect, isLightScreen:!!c.ls, isAuroraVeil:!!c.av, isFriendGuard:!!c.fg,
                    isFlowerGift: !!c.flower_gift_def}});
  let r; try { r = calculate(gen, a, d, new Move(gen, c.move, {isCrit: !!c.crit, hits: c.hits || undefined, ability: a.ability}), f);} catch(e){ return ["ERR", String(e).slice(0,80)]; }
  const rg = r.range();
  return [rg[0], rg[1]];
});
console.log(JSON.stringify(out));
