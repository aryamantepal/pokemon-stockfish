'use strict';

// Prints a pool of Gen 9 Random Battle sets as JSON: {species name: [Showdown export of one set, ...]}.
// The sets come from Showdown's own team generator on fixed seeds, so the output is repeatable.
// usage: node random_sets.js <path to the Showdown checkout> [teams] [sets per species]
const path = require('path');

const showdown = path.resolve(process.argv[2]);
const teamCount = Number(process.argv[3] || 300);
const perSpecies = Number(process.argv[4] || 2);
const {Dex, Teams} = require(path.join(showdown, 'dist', 'sim'));

const pool = {};
for (let i = 1; i <= teamCount; i++) {
	const team = Teams.generate('gen9randombattle', {seed: [i, 2 * i + 1, 3 * i + 2, 5]});
	for (const set of team) {
		const sets = pool[set.species] || (pool[set.species] = []);
		set.moves = set.moves.map(move => Dex.moves.get(move).name);
		const text = Teams.export([set]).split('\n').map(line => line.trimEnd()).join('\n').trim();
		if (sets.length < perSpecies && !sets.includes(text)) sets.push(text);
	}
}

const sorted = {};
for (const species of Object.keys(pool).sort()) sorted[species] = pool[species];
process.stdout.write(JSON.stringify(sorted));
