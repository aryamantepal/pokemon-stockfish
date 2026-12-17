'use strict';
// Counts the sets Showdown's gen9 random-battle generator gives each species, for pkmn_engine/set_predictor.py.
//
//   node scripts/build_set_prior.js [teams=600000] [.showdown dir] [out file]
//
// Whole teams are drawn, not single sets, so the counts include the generator's team rules (one Stealth Rock user, and
// so on). The lead is counted apart, because some items and moves go only to leads. Same arguments, same file.
// Output (gzip'd JSON): {showdown, teams, names, species: {id: [[item, ability, tera, [move...], asLead, notLead], ...]},
// aliases: {forme id: species id}}. Items, abilities, Tera types and moves are indexes into `names`.
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const {execFileSync} = require('child_process');

const TEAMS = Number(process.argv[2] || 600000);
const SD = path.resolve(process.argv[3] || path.join(__dirname, '../.showdown'));
const OUT = process.argv[4] || path.join(__dirname, '../pkmn_engine/data/randbats_set_prior_gen9.json.gz');
const {Teams} = require(path.join(SD, 'dist/sim/teams'));
const {toID} = require(path.join(SD, 'dist/sim/dex'));

const generator = Teams.getGenerator('gen9randombattle', '2,2,8,0');
const counts = new Map(); // species id -> Map(set key -> [asLead, notLead])
for (let t = 0; t < TEAMS; t++) {
	generator.getTeam().forEach((s, slot) => {
		const id = toID(s.species);
		const key = [toID(s.item), toID(s.ability), toID(s.teraType), ...s.moves.map(toID).sort()].join(',');
		if (!counts.has(id)) counts.set(id, new Map());
		const sets = counts.get(id);
		if (!sets.has(key)) sets.set(key, [0, 0]);
		sets.get(key)[slot === 0 ? 0 : 1]++;
	});
}

const names = [], index = new Map();
const ref = name => {
	if (!index.has(name)) index.set(name, names.push(name) - 1);
	return index.get(name);
};
const species = {};
for (const id of [...counts.keys()].sort()) {
	species[id] = [...counts.get(id)].sort((a, b) => (b[1][0] + b[1][1]) - (a[1][0] + a[1][1]) || (a[0] < b[0] ? -1 : 1))
		.map(([key, [lead, rest]]) => {
			const [item, ability, tera, ...moves] = key.split(',');
			return [ref(item), ref(ability), ref(tera), moves.map(ref), lead, rest];
		});
}

// A forme a battle can show that no team is built with (Ogerpon's Tera formes, Palafin-Hero) -> the one it is built as
const aliases = {};
for (const s of generator.dex.species.all()) {
	for (const forme of [s.name, ...(s.cosmeticFormes || [])]) {
		const id = toID(forme);
		if (species[id]) continue;
		const from = [].concat(s.battleOnly || [], s.changesFrom || [], s.name, s.baseSpecies).map(toID).find(x => species[x]);
		if (from) aliases[id] = from;
	}
}

const showdown = execFileSync('git', ['-C', SD, 'rev-parse', 'HEAD'], {encoding: 'utf8'}).trim();
fs.writeFileSync(OUT, zlib.gzipSync(JSON.stringify({showdown, teams: TEAMS, names, species, aliases}), {level: 9}));
console.log(`${TEAMS} teams, ${Object.keys(species).length} species, ` +
	`${Object.values(species).reduce((n, s) => n + s.length, 0)} distinct sets, ${fs.statSync(OUT).size} bytes`);
