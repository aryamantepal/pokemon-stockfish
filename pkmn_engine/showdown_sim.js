'use strict';
// Plays single turns on Pokémon Showdown's own simulator for pkmn_engine/showdown_sim.py.
//
//   node pkmn_engine/showdown_sim.js <.showdown dir>
//
// Reads one JSON request per line on stdin and writes one JSON reply per line:
//   {seed, field, sides: [side, side], pairs: [[choice1, choice2], ...]}
//   -> {results: [result, ...], hidden: [hidden, hidden]}   (one result per pair, each played from a fresh Battle)
// `hidden` maps a side's team index to the sampled moves its view doesn't list (shared by every pair).
// A side is {team: [mon, ...], active, canTera, forceSwitch, conditions}; see showdown_sim.py.
const path = require('path');
const readline = require('readline');

const SD = process.argv[2];
const {Battle} = require(path.join(SD, 'dist/sim/battle'));
const {Teams} = require(path.join(SD, 'dist/sim/teams'));
const {toID} = require(path.join(SD, 'dist/sim/dex'));

const FORMAT = 'gen9randombattle';
const generator = Teams.getGenerator(FORMAT, '1,2,3,4');
const STACKING = new Set(['spikes', 'toxicspikes']);

function seedOf(n) {
	return [n & 0xffff, (n >>> 16) & 0xffff, 0x5eed, 0x2b1d].join(',');
}

function sampleSet(species) {
	for (const s of [species, generator.dex.species.get(species).baseSpecies]) {
		try { return generator.randomSet(s); } catch {}
	}
	return null;
}

// A full set for one of our mons: what the observation knows, the rest sampled from
// gen9 random-battle sets, preferring sets that contain the moves already revealed.
function completeSet(mon) {
	const known = mon.moves.map(m => m.id);
	let best = null, bestHits = -1;
	// Up to 16 samples while moves, item or ability are unknown; one for a missing Tera type
	const tries = known.length < 4 || !mon.ability || mon.item === null ? 16 : mon.teraType ? 0 : 1;
	for (let k = 0; k < tries && bestHits < known.length; k++) {
		const s = sampleSet(mon.species);
		if (!s) break;
		const hits = known.filter(m => s.moves.map(toID).includes(m)).length;
		if (hits > bestHits) [best, bestHits] = [s, hits];
	}
	const species = generator.dex.species.get(mon.species);
	const moves = [...known, ...(best ? best.moves.map(toID) : [])].filter((m, i, all) => all.indexOf(m) === i);
	return {
		name: species.baseSpecies, species: species.name, level: mon.level, gender: '',
		moves: moves.length ? moves.slice(0, 4) : ['tackle'],
		ability: mon.ability || best?.ability || species.abilities[0],
		item: mon.item ?? best?.item ?? '',
		teraType: generator.dex.types.get(mon.teraType || best?.teraType || species.types[0]).name, // views use lowercase
		evs: {hp: 84, atk: 84, def: 84, spa: 84, spd: 84, spe: 84}, ivs: {hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31},
	};
}

// Copies what the observation knows onto a freshly built Pokémon.
function patch(battle, p, mon, isActive) {
	const {hp, ...rest} = mon.stats;
	p.baseStoredStats = {...rest};
	p.storedStats = {...rest};
	p.maxhp = p.baseMaxhp = mon.maxhp;
	p.hp = mon.hp;
	if (!mon.hp) {
		p.fainted = true;
		p.status = 'fnt';
		p.side.pokemonLeft--;
	} else if (mon.status) {
		p.status = mon.status;
		p.statusState = battle.initEffectState({id: mon.status, target: p});
		if (mon.status === 'slp') {
			p.statusState.startTime = battle.random(2, 5); // as Showdown's sleep condition rolls it
			p.statusState.time = Math.max(1, p.statusState.startTime - mon.statusTurns);
		}
		if (mon.status === 'tox') p.statusState.stage = mon.statusTurns;
	}
	if (isActive) Object.assign(p.boosts, mon.boosts);
	if (mon.terastallized) {
		p.terastallized = p.apparentType = p.teraType;
		p.addedType = '';
	}
	for (const slot of p.moveSlots) {
		const m = mon.moves.find(x => x.id === slot.id);
		if (m) slot.pp = Math.min(m.pp, slot.maxpp);
	}
}

function build(req, sets, leads) {
	const battle = new Battle({formatid: FORMAT, seed: seedOf(req.seed)});
	// Showdown sends out the first team slot, so each side's lead goes first; `order` maps back
	const orders = req.sides.map((side, i) => [leads[i], ...side.team.keys()].filter((x, j, all) => all.indexOf(x) === j));
	req.sides.forEach((side, i) => {
		battle.setPlayer(`p${i + 1}`, {name: `p${i + 1}`, team: orders[i].map(k => ({...sets[i][k], moves: [...sets[i][k].moves]}))});
	});
	battle.sides.forEach((s, i) => {
		const side = req.sides[i];
		s.pokemon.forEach((p, j) => {
			p.ourIndex = orders[i][j];
			patch(battle, p, side.team[p.ourIndex], j === 0);
		});
		if (!side.canTera || side.team.some(m => m.terastallized)) for (const p of s.pokemon) p.canTerastallize = null;
		for (const [id, layers] of Object.entries(side.conditions)) {
			for (let k = 0; k < (STACKING.has(id) ? layers : 1); k++) s.addSideCondition(id, 'debug');
		}
	});
	// The leads' switch-in abilities may have set weather or terrain; the observation wins
	const {weather, terrain} = req.field;
	if (weather) battle.field.setWeather(weather, 'debug'); else battle.field.clearWeather();
	if (terrain) battle.field.setTerrain(terrain, 'debug'); else battle.field.clearTerrain();
	battle.makeRequest('move');
	return {battle, orders};
}

// `unrevealedK` is the Kth of the active's moves that the observation doesn't list
function choiceText(c, order, side, active) {
	if ('switch' in c) return `switch ${order.indexOf(c.switch) + 1}`;
	let move = c.move;
	const k = /^unrevealed(\d)$/.exec(move);
	if (k) {
		const known = side.team[active.ourIndex].moves.map(m => m.id);
		move = active.moveSlots.filter(slot => !known.includes(slot.id))[+k[1] - 1]?.id ?? 'default';
	}
	return move === 'default' ? move : `move ${move}${c.tera ? ' terastallize' : ''}`;
}

function play(req, sets, pair) {
	// A forced switch (after a faint or U-turn) is a switch-in only: the target leads and no turn is played
	const forced = req.sides.map((side, i) => side.forceSwitch && 'switch' in pair[i]);
	const leads = req.sides.map((side, i) => {
		if (forced[i]) return pair[i].switch;
		return side.team[side.active].hp ? side.active : side.team.findIndex(m => m.hp);
	});
	const {battle, orders} = build(req, sets, leads);
	const mark = battle.log.length;
	if (!forced.some(Boolean)) {
		battle.sides.forEach((s, i) => {
			const text = choiceText(pair[i], orders[i], req.sides[i], s.active[0]);
			if (!battle.choose(s.id, text) && !battle.choose(s.id, text.replace(' terastallize', ''))) battle.choose(s.id, 'default');
		});
		// A mid-turn switch (U-turn, Eject Button) is not ours to pick: take Showdown's default and finish the turn
		while (!battle.ended && battle.requestState === 'switch' && battle.queue.list.length) {
			for (const s of battle.sides) if (s.activeRequest?.forceSwitch) battle.choose(s.id, 'default');
		}
	}
	const first = battle.log.slice(mark).find(l => /^\|(move|cant)\|p[12]a/.test(l));
	return {
		winner: battle.ended ? (battle.winner || 'draw') : null,
		first: first ? first.split('|')[2].slice(0, 2) : null,
		weather: battle.field.weather || null,
		terrain: battle.field.terrain || null,
		sides: battle.sides.map((s, i) => ({
			active: s.active[0].ourIndex,
			forceSwitch: !!s.activeRequest?.forceSwitch,
			conditions: Object.fromEntries(Object.entries(s.sideConditions).map(([id, st]) => [id, st.layers || 1])),
			team: [...s.pokemon].sort((a, b) => a.ourIndex - b.ourIndex).map(p => ({
				hp: p.hp, maxhp: p.maxhp, status: p.status || null, boosts: p.boosts, terastallized: !!p.terastallized,
				statusTurns: p.status === 'slp' ? p.statusState.startTime - p.statusState.time : p.statusState.stage || 0,
				pp: Object.fromEntries(p.moveSlots.map(m => [m.id, m.pp])),
			})),
		})),
	};
}

// The moves of each set that the observation didn't list, with what a damage estimate needs
function hiddenMoves(side, sets) {
	const out = {};
	side.team.forEach((mon, i) => {
		const known = mon.moves.map(m => m.id);
		const extra = sets[i].moves.filter(m => !known.includes(m)).map(id => {
			const m = generator.dex.moves.get(id);
			return {id, type: m.type.toLowerCase(), basePower: m.basePower, accuracy: m.accuracy === true ? 1 : m.accuracy / 100,
				category: m.category.toLowerCase(), priority: m.priority, pp: m.pp};
		});
		if (extra.length) out[i] = extra;
	});
	return out;
}

readline.createInterface({input: process.stdin}).on('line', line => {
	let reply;
	try {
		const req = JSON.parse(line);
		generator.setSeed(seedOf(req.seed + 1));
		const sets = req.sides.map(side => side.team.map(completeSet)); // shared by every pair
		reply = {results: req.pairs.map(pair => play(req, sets, pair)), hidden: req.sides.map((side, i) => hiddenMoves(side, sets[i]))};
	} catch (e) {
		reply = {error: String(e?.stack || e)};
	}
	process.stdout.write(JSON.stringify(reply) + '\n');
});
