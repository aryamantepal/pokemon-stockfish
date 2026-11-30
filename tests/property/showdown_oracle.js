'use strict';

// Ground truth from Pokémon Showdown's own data and sim, for the oracle tests in test_prop_data.py.
// usage: node showdown_oracle.js <Showdown checkout> typechart | stats  (stats reads {key: team export} on stdin)
const path = require('path');

const showdown = path.resolve(process.argv[2]);
const {Dex, Teams} = require(path.join(showdown, 'dist', 'sim'));
const {Battle} = require(path.join(showdown, 'dist', 'sim', 'battle'));

if (process.argv[3] === 'typechart') {
	// damageTaken codes: 0 neutral, 1 super effective, 2 resisted, 3 immune
	const out = {};
	for (const type of Dex.types.all()) {
		for (const [attacker, code] of Object.entries(type.damageTaken)) {
			if (!Dex.types.get(attacker).exists) continue;
			const mult = [1, 2, 0.5, 0][code];
			(out[attacker.toLowerCase()] = out[attacker.toLowerCase()] || {})[type.name.toLowerCase()] = mult;
		}
	}
	console.log(JSON.stringify(out));
} else {
	let input = '';
	process.stdin.on('data', chunk => { input += chunk; });
	process.stdin.on('end', () => {
		const out = {};
		for (const [key, text] of Object.entries(JSON.parse(input))) {
			const team = Teams.import(text);
			const battle = new Battle({formatid: 'gen9customgame', seed: [1, 2, 3, 4],
				p1: {name: 'a', team: Teams.pack(team)}, p2: {name: 'b', team: Teams.pack(team)}});
			out[key] = battle.sides[0].pokemon.map(p => ({
				species: p.species.name, level: p.level, maxhp: p.maxhp,
				stats: p.storedStats, types: p.getTypes(), moves: p.moves,
			}));
		}
		console.log(JSON.stringify(out));
	});
}
