'use strict';
// node teams.js <showdown dir> <n> <seed0>: n pairs of gen9 random-battle teams with exact stats and move data, as JSON
const path = require('path');
const SD = process.argv[2], n = +process.argv[3], seed0 = +process.argv[4];
const {Battle} = require(path.join(SD, 'dist/sim/battle'));
const {Teams} = require(path.join(SD, 'dist/sim/teams'));
const {toID} = require(path.join(SD, 'dist/sim/dex'));
const FORMAT = 'gen9randombattle';
function moveData(dex, id) {
  const m = dex.moves.get(id);
  const status = m.status || m.secondary?.status || null;
  return {id: m.id, name: m.name, type: m.type.toLowerCase(), basePower: m.basePower,
    accuracy: m.accuracy === true ? 1 : m.accuracy / 100, category: m.category.toLowerCase(),
    pp: m.noPPBoosts ? m.pp : Math.floor(m.pp * 8 / 5), priority: m.priority,
    status, statusChance: m.status || !status ? 1 : m.secondary.chance / 100};
}
const out = [];
for (let i = 0; i < n; i++) {
  const h = k => (Math.imul(seed0 + i + 1, 2654435761 + 2 * k) >>> 0) & 0xffff; const seed = [h(0), h(1), h(2), h(3)].join(",");
  const gen = Teams.getGenerator(FORMAT, seed);
  const teams = [gen.getTeam(), gen.getTeam()];
  const battle = new Battle({formatid: FORMAT, seed});
  battle.setPlayer('p1', {name: 'a', team: teams[0]});
  battle.setPlayer('p2', {name: 'b', team: teams[1]});
  out.push(battle.sides.map(side => side.pokemon.map(p => {
    const sp = gen.dex.species.get(p.species.name);
    return {
      species: toID(p.species.name), level: p.level, types: p.species.types.map(t => t.toLowerCase()),
      stats: {hp: p.maxhp, ...p.storedStats}, baseStats: sp.baseStats,
      nAbilities: Object.keys(sp.abilities).length, abilities: Object.values(sp.abilities).map(toID),
      ability: toID(p.baseAbility), item: toID(p.item), teraType: p.teraType.toLowerCase(),
      moves: p.moveSlots.map(s => moveData(gen.dex, s.id)),
    };
  })));
}
process.stdout.write(JSON.stringify(out));
