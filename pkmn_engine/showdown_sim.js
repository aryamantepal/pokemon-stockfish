'use strict';
// Plays single turns on Pokémon Showdown's own simulator for pkmn_engine/showdown_sim.py.
//
//   node pkmn_engine/showdown_sim.js <.showdown dir>
//
// Reads one JSON request per line on stdin and writes one JSON reply per line:
//   {seed, field, sides: [side, side], pairs: [[choice1, choice2], ...]}
//   -> {results: [result, ...]}   (one per pair, each played from a fresh Battle)
//   {seed, sample: [mon, ...]} -> {sets: [{moves, item, ability, teraType}, ...]}   (one sampled set per mon: the moves it doesn't list, and the rest of the set)
//   {seed, sampleWithRole: [{mon, truth: {moves, ability, teraType}}, ...]} -> {sets: [...], fits: [n, ...]}   (as sample, but each set is
//     drawn only from the roles of the species that can have the true set; fits is how many do. For auditing the sampler, #198)
//   {seed, prior: [species, ...], draws} -> {priors: [{item, ability, teraType, moves: [id by frequency], n}, ...]}   (the most common
//     item, ability, Tera type and moves over unconditioned draws of the species, for auditing the sampler)
//   {counters: true, reset?: bool} -> {counters: {sample: {...}, step: {...}}, copying}   (how the sampled sets matched what
//     was revealed; whether pairs play on copies of a built battle, null before the first step: see playOne)
//   {rounds: [{seeds: [seed, ...], field, sides, pairs}, ...], ms?} -> one line per job and seed, in that order:
//     {results: [...]} as the step request with that seed gives, or {skipped: true} from `ms` milliseconds
//     after the request came in (whoever asked has stopped waiting). Each line goes out as soon as it is played. After a
//     round fails ({error}), the rest of the request is skipped.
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

// How many sets were drawn, per request kind ("sample" for opponent_view, "step" for a turn), and how:
// free (nothing revealed), matched, composed, relaxed1..3 (see consistentSet) or noData. Read with {counters: true}.
const counters = {sample: {draws: 0, unexplainedMoves: 0, speedSeen: 0, speedFiltered: 0}, filtered: {draws: 0, unexplainedMoves: 0, speedSeen: 0, speedFiltered: 0}, audit: {draws: 0, unexplainedMoves: 0, speedSeen: 0, speedFiltered: 0}, step: {draws: 0, unexplainedMoves: 0, speedSeen: 0, speedFiltered: 0}};
const DRAWS = 48; // the most random-battle sets drawn at one constraint level (a draw costs about 0.03 ms)
// No cache of failed levels: a draw must depend only on the request (its seed and the views), so that worker
// processes and replayed seeds agree (ShowdownSimEngine(workers=N), step_many(seed=)). A hopeless level costs
// at most DRAWS draws, about 1.5 ms.

// Showdown's random-battle table for a species: its roles, each with a move pool, abilities and Tera types.
const tables = new Map();
function rolesOf(species) {
	for (const name of [species, generator.dex.species.get(species).baseSpecies]) {
		const id = generator.dex.species.get(name).id;
		const entry = generator.randomSets[id];
		if (!entry) continue;
		if (!tables.has(id)) {
			const roles = entry.sets.map(set => ({
				set, pool: new Set(set.movepool.map(m => generator.dex.moves.get(m).id)),
				abilities: set.abilities.map(toID), teras: set.teraTypes.map(toID),
			}));
			tables.set(id, {entry, name, roles, sets: entry.sets});
		}
		return tables.get(id);
	}
	return null;
}

// An index drawn with probability proportional to its weight, from the generator's seeded stream.
function weighted(weights) {
	let x = generator.random() * weights.reduce((a, b) => a + b, 0);
	for (let i = 0; i < weights.length - 1; i++) if ((x -= weights[i]) < 0) return i;
	return weights.length - 1;
}

// One random-battle set for the species that agrees with what the observation reveals: its `known`
// moves, `ability`, `tera` (ids or null) and `item` (an id, or null when it is unknown or was sampled).
// It draws Showdown's own generator, restricted to the roles whose move pool holds every known move
// and which can have the ability and Tera type, and keeps a draw with the same ability and item and the
// most known moves (all of them, unless four are known and there is nothing to match). When no draw
// fits, it drops the least trusted constraint (item, then ability, then Tera type) and tries again.
// Showdown picks a role uniformly, then a Tera type uniformly within it, so with a known Tera type a
// role is drawn with weight 1/(its number of Tera types), not uniformly.
// A known move that no role of the species has (called by Metronome, taken by Mimic, or a gap in
// Showdown's data) is left out of the matching; the caller still keeps it in the set.
// Returns {set, how}; `set` is null for a species with no table.
function consistentSet1(species, known, ability, tera, item, path, speed, only, ev) {
	const table = rolesOf(species);
	if (!table) return {set: null, how: 'noData'};
	const explained = known.filter(m => table.roles.some(r => r.pool.has(m)));
	counters[path].unexplainedMoves += known.length - explained.length;
	const wantMoves = known.length < 4;
	const free = !known.length && !ability && !tera && !item;
	const count = r => explained.filter(m => r.pool.has(m)).length;
	// With speed evidence, level -1 is the first try: drop 0, and only sets that explain every observed move order
	for (let level = speed ? -1 : 0; level <= 3; level++) {
		const drop = Math.max(level, 0);
		const use = {ability: drop < 2 && ability, tera: drop < 3 && tera, item: drop < 1 && item};
		const fits = r => (!use.ability || r.abilities.includes(use.ability)) && (!use.tera || r.teras.includes(use.tera));
		let roles = table.roles.filter(r => count(r) === explained.length && fits(r) && (!only || only.has(r)));
		if (!roles.length && drop === 3) { // no single role has all the known moves: take those with the most
			const pool = table.roles.filter(r => !only || only.has(r));
			const most = Math.max(...pool.map(count));
			roles = pool.filter(r => count(r) === most);
		}
		if (!roles.length) continue;
		let best = null;
		// randomSet reads the roles from the table, so swap in the fitting ones (Tera types narrowed) and restore
		const sets = roles.map(r => use.tera ? {...r.set, teraTypes: r.set.teraTypes.filter(t => toID(t) === use.tera)} : r.set);
		// With a known Tera type, pick the role here, weighted by P(Tera type | role); randomSet then has one role
		const weights = use.tera && roles.length > 1 ? roles.map(r => r.teras.filter(t => t === use.tera).length / r.teras.length) : null;
		table.entry.sets = sets;
		try {
			for (let k = 0; k < DRAWS; k++) {
				if (weights) table.entry.sets = [sets[weighted(weights)]];
				let s;
				try { s = generator.randomSet(table.name); } catch { break; }
				if (use.item && toID(s.item) !== use.item) continue;
				if (use.ability && toID(s.ability) !== use.ability) continue;
				if (level < 0 && !speedFits(s, speed)) continue;
				if (ev && evidenceRejects(ev, s, path)) continue;
				const moves = s.moves.map(toID);
				const hits = wantMoves ? explained.filter(m => moves.includes(m)).length : explained.length;
				if (!best || hits > best.hits) best = {s, hits};
				if (hits === explained.length) break;
			}
		} finally {
			table.entry.sets = table.sets;
		}
		if (!best || (level < 0 && best.hits < explained.length)) continue;
		if (level < 0) counters[path].speedFiltered++;
		return {set: best.s, how: free ? 'free' : drop ? `relaxed${drop}` : best.hits === explained.length ? 'matched' : 'composed', drop};
	}
	return {set: null, how: 'noData', drop: 4};
}

// consistentSet1 with the battle's evidence about the set (see set_beliefs.py) as extra constraints on each draw. When no
// draw fits the evidence at the level where the observation alone is matched, the evidence is dropped: the sampler never
// gives up a revealed item, ability or Tera type to keep a rule (a wrong rule can only cost a hit, not the truth).
function consistentSet(species, known, ability, tera, item, path, speed, only = null, ev = null) {
	if (!ev) return consistentSet1(species, known, ability, tera, item, path, speed, only, null);
	const withEv = consistentSet1(species, known, ability, tera, item, path, speed, only, ev);
	counters[path].evDraws = (counters[path].evDraws || 0) + 1;
	if (withEv.set && withEv.drop === 0) return withEv;
	const without = consistentSet1(species, known, ability, tera, item, path, speed, only, null);
	if (withEv.set && withEv.drop <= without.drop) return withEv;
	counters[path].evRelaxed = (counters[path].evRelaxed || 0) + 1;
	return without;
}

// ---- Evidence from the battle (pkmn_engine/set_beliefs.py): items ruled out, and hits the set has to explain.
function evidenceOf(mon) {
	const rules = mon.itemRules || [], obs = mon.damageObs || [];
	return rules.length || obs.length ? {rules, obs} : null;
}

// The name of the first piece of evidence a drawn set (Showdown's set: item, ability names) contradicts, or null.
function evidenceRejects(ev, s, path) {
	const item = toID(s.item), ability = toID(s.ability);
	let why = null;
	for (const r of ev.rules) {
		if (r.items.includes(item) && !r.unless.includes(ability)) { why = r.rule; break; }
	}
	if (!why) for (const o of ev.obs) if (!damageFits(o, s)) { why = 'damage'; break; }
	if (why) counters[path]['rej_' + why] = (counters[path]['rej_' + why] || 0) + 1;
	return why;
}

// Moves whose damage the single-battle replay does not get right (variable power, several hits, a charge turn, a type or
// effect set by an event it does not run), and abilities or items that act outside the damage formula: no verdict.
const ATTACKER_SKIP_ABILITIES = new Set(['sheerforce', 'parentalbond', 'normalize', 'pixilate', 'aerilate', 'galvanize', 'refrigerate',
	'protean', 'libero', 'scrappy', 'stakeout', 'analytic', 'supremeoverlord', 'protosynthesis', 'quarkdrive', 'flashfire',
	'slowstart', 'imposter', 'illusion', 'terashift', 'terashell', 'embodyaspect', 'mimicry', 'sandforce']);
const DEFENDER_SKIP_ABILITIES = new Set(['disguise', 'iceface', 'illusion', 'imposter', 'protosynthesis', 'quarkdrive', 'sturdy',
	'terashell', 'terashift', 'wonderguard', 'mimicry']);
const SKIP_ITEMS = new Set(['metronome', 'boosterenergy', 'loadeddice', 'focussash']);
const LOW_ITEM = {leftovers: 1 / 16, sitrusberry: 0.25, shellbell: 0.1, oranberry: 0.1, blacksludge: 1 / 16};
const BERRIES = new Set(['sitrusberry', 'oranberry', 'figyberry', 'wikiberry', 'magoberry', 'aguavberry', 'iapapaberry']);
// The replay leaves out things that move the damage a little (a roll of the Showdown build, a mid-turn effect): the
// window is widened by this share of the predicted damage on each side.
const TOLERANCE = 0.08;
const MOLD_BREAKERS = new Set(['moldbreaker', 'teravolt', 'turboblaze']);
const dmgCache = new Map();

function damageFits(obs, s) {
	const key = `${obs.key}|${toID(s.item)}|${toID(s.ability)}`;
	let hit = dmgCache.get(key);
	if (hit === undefined) {
		try { hit = damageFitsUncached(obs, s); } catch { hit = true; }
		if (dmgCache.size > 50000) dmgCache.clear();
		dmgCache.set(key, hit);
	}
	return hit;
}

function damageFitsUncached(obs, s, rangeOnly = false) {
	const moveData = generator.dex.moves.get(obs.move);
	if (!moveData.exists || moveData.basePowerCallback || moveData.damageCallback || moveData.ohko || moveData.multihit
		|| moveData.onModifyType || moveData.onModifyMove || moveData.damage || moveData.selfdestruct || moveData.flags.charge
		|| moveData.isMax || moveData.isZ || moveData.overrideOffensivePokemon || moveData.overrideDefensivePokemon) return true;
	const cand = {species: obs.theirs.species, level: obs.theirs.level, gender: '', moves: obs.role === 'atk' ? [obs.move] : ['tackle'],
		ability: s.ability, item: s.item, teraType: obs.theirs.terastallized && obs.theirs.teraType ? generator.dex.types.get(obs.theirs.teraType).name : (s.teraType || generator.dex.species.get(obs.theirs.species).types[0])};
	const ours = knownSet(obs.ours);
	if (obs.role === 'def' ? (ATTACKER_SKIP_ABILITIES.has(toID(ours.ability)) || DEFENDER_SKIP_ABILITIES.has(toID(cand.ability)))
		: (ATTACKER_SKIP_ABILITIES.has(toID(cand.ability)) || DEFENDER_SKIP_ABILITIES.has(toID(ours.ability)))) return true;
	const attItem = toID(obs.role === 'def' ? ours.item : cand.item), defItem = toID(obs.role === 'def' ? cand.item : ours.item);
	if (SKIP_ITEMS.has(attItem) || SKIP_ITEMS.has(defItem)) return true;
	const theirsMon = {...obs.theirs, ability: cand.ability, item: cand.item};
	const side = (mon, conditions) => ({team: [mon], active: 0, canTera: false, forceSwitch: false, conditions});
	const req = {seed: 1, field: obs.field, sides: [side(obs.ours, obs.conds[0]), side(theirsMon, obs.conds[1])]};
	const {battle} = build(req, [[ours], [{...cand, name: generator.dex.species.get(cand.species).baseSpecies, species: generator.dex.species.get(cand.species).name,
		evs: ours.evs, ivs: ours.ivs}]], [0, 0]);
	const ai = obs.role === 'def' ? 0 : 1, di = 1 - ai;
	const atk = battle.sides[ai].active[0], def = battle.sides[di].active[0];
	const tr = battle.trunc;
	const range = [];
	for (const [k, crit] of [[15, false], [0, true]]) {
		battle.randomizer = b => tr(tr(b * (100 - k)) / 100);
		const move = battle.dex.getActiveMove(obs.move);
		if (move.willCrit === undefined) move.willCrit = crit;
		if (MOLD_BREAKERS.has(atk.ability)) move.ignoreAbility = true;
		battle.activeMove = move; battle.activePokemon = atk; battle.activeTarget = def;
		const d = battle.actions.getDamage(atk, def, move, true);
		range.push(typeof d === 'number' ? d : 0);
	}
	const maxhp = def.maxhp, margin = 1;
	let [mn, mx] = [Math.min(...range), Math.max(...range)];
	if (rangeOnly) return {mn, mx, maxhp};
	const defAbility = toID(obs.role === 'def' ? cand.ability : ours.ability);
	let low = obs.lowSlack + (LOW_ITEM[defItem] || 0) + (BERRIES.has(defItem) ? (defAbility === 'cheekpouch' ? 1 / 3 : 0) + (defAbility === 'ripen' ? 0.25 : 0) : 0), high = obs.highSlack + (defItem === 'blacksludge' && !def.hasType('Poison') ? 1 / 8 : 0);
	let shift = 0;
	// Life Orb on the defender's side of the hit: it pays 10% when its own attack hit, and that adds to the change we saw
	if (obs.role === 'def' && defItem === 'lifeorb' && obs.yAttacked && !['magicguard', 'sheerforce'].includes(toID(cand.ability))) {
		if (obs.yHit) shift = Math.max(1, Math.floor(maxhp / 10)); else high += 0.1;
	}
	const drop = obs.drop * maxhp, slack = obs.quant * maxhp + margin;
	return drop >= mn * (1 - TOLERANCE) + shift - low * maxhp - slack - 0.01 && drop <= mx * (1 + TOLERANCE) + shift + high * maxhp + slack + 0.01;
}

// One of our mons (or a known one) as a Showdown set: its moves, ability, item and Tera type as the view has them.
function knownSet(mon) {
	const species = generator.dex.species.get(mon.species);
	const moves = mon.moves.map(m => m.id).filter(id => generator.dex.moves.get(id).exists);
	return {name: species.baseSpecies, species: species.name, level: mon.level, gender: '', moves: moves.length ? moves.slice(0, 4) : ['tackle'],
		ability: mon.ability || species.abilities[0], item: typeof mon.item === 'string' ? mon.item : '',
		teraType: generator.dex.types.get(mon.teraType || species.types[0]).name,
		evs: {hp: 84, atk: 84, def: 84, spa: 84, spd: 84, spe: 84}, ivs: {hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31}};
}

// The speed of a set's Pokémon (its stat, from the observation) with its item and ability, against the move orders seen.
// An order seen with the opponent first means its speed was at least ours; second, at most. Equal speeds can go either way.
const ITEM_SPEED = {choicescarf: 1.5, ironball: 0.5};
const SPEED_ABILITIES = {
	swiftswim: ['raindance', 'primordialsea'], chlorophyll: ['sunnyday', 'desolateland'], sandrush: ['sandstorm'],
	slushrush: ['snow', 'hail'], surgesurfer: ['electricterrain'],
};
function speedFits(set, speed) {
	const item = ITEM_SPEED[toID(set.item)] ?? 1, on = SPEED_ABILITIES[toID(set.ability)] ?? [];
	return speed.obs.every(o => {
		const theirs = Math.floor(speed.stat * o.theirs * item * (on.includes(o.weather) || on.includes(o.terrain) ? 2 : 1));
		return o.oppFirst ? theirs >= Math.floor(o.ours) : theirs <= Math.floor(o.ours);
	});
}

// The roles of the species whose move pool, abilities and Tera types hold a true set (moves, ability and Tera type as ids), as a
// Set; null when the species has no table or no role fits (the caller then draws from every role).
function fittingRoles(species, truth) {
	const table = rolesOf(species);
	if (!table) return null;
	const moves = truth.moves.filter(m => table.roles.some(r => r.pool.has(m)));
	const fit = table.roles.filter(r => moves.every(m => r.pool.has(m)) && (!truth.ability || r.abilities.includes(truth.ability))
		&& (!truth.teraType || r.teras.includes(truth.teraType)));
	return fit.length ? new Set(fit) : null;
}

// A full set for one of our mons: what the observation knows, the rest drawn from gen9 random-battle
// sets that agree with it (see consistentSet). A move id Showdown doesn't know (such as SearchBot's
// `guessrock`) gets no slot: Showdown would otherwise accept it as a choice and play a move that does nothing.
// A sampled item, ability or Tera type (mon.itemSampled, abilitySampled, teraSampled) was drawn by an
// earlier request: it is kept, but is no evidence.
function completeSet(mon, path = 'step', truth = null) {
	const known = mon.moves.map(m => m.id).filter(id => generator.dex.moves.get(id).exists);
	const item = typeof mon.item === 'string' && mon.item && !mon.itemSampled ? toID(mon.item) : null;
	const ability = mon.ability && !mon.abilitySampled ? toID(mon.ability) : null;
	const tera = mon.teraType && !mon.teraSampled ? toID(mon.teraType) : null;
	let best = null;
	if (known.length < 4 || !mon.ability || mon.item === null || !mon.teraType) {
		const speed = mon.speedObs?.length ? {stat: mon.stats.spe, obs: mon.speedObs} : null;
		let only = null;
		if (truth) only = fittingRoles(mon.species, truth);
		const {set, how} = consistentSet(mon.species, known, ability, tera, item, path, speed, only, evidenceOf(mon));
		if (speed && !(how === 'noData')) counters[path].speedSeen++;
		best = set;
		counters[path].draws++;
		counters[path][how] = (counters[path][how] || 0) + 1;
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

function moveData(id) {
	const m = generator.dex.moves.get(id);
	const status = m.status || m.secondary?.status || null;
	return {
		id: m.id, name: m.name, type: m.type.toLowerCase(), basePower: m.basePower,
		accuracy: m.accuracy === true ? 1 : m.accuracy / 100, category: m.category.toLowerCase(),
		pp: m.noPPBoosts ? m.pp : Math.floor(m.pp * 8 / 5), priority: m.priority,
		status, statusChance: m.status || !status ? 1 : m.secondary.chance / 100,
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
	if (isActive) {
		Object.assign(p.boosts, mon.boosts);
		// activeTurns counts the turn about to be played; Fake Out checks the moves already made
		p.activeMoveActions = Math.max(0, mon.activeTurns - 1);
		if (mon.protectCounter) {
			// Protect's success chance falls to 1/3 per use in a row: the stall volatile holds 3^n
			p.addVolatile('stall');
			p.volatiles.stall.counter = Math.min(3 ** mon.protectCounter, 729);
			p.volatiles.stall.duration = 1;
		}
	}
	if (mon.terastallized) {
		p.terastallized = p.apparentType = p.teraType;
		p.addedType = '';
	}
	for (const slot of p.moveSlots) {
		const m = mon.moves.find(x => x.id === slot.id);
		if (m && m.pp !== null) slot.pp = Math.min(m.pp, slot.maxpp); // null: PP unknown, so full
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

// Every pair of a step request starts from the same battle (the same position, seed and sets, and the same leads
// unless a forced switch sends another one in), and a copy of a built battle costs about half what `build` does. So
// a request builds its battle once per set of leads and plays each pair on a copy. A copy shares what all battles
// share (the dex's data, the format and its rule table) and copies the rest: the battle, its sides, Pokémon, field,
// queue and random generator, and the plain objects, arrays, maps and sets they hold, keeping the references between
// them. A function an object holds that closes over the object (a Pokémon's getHealth) is remade for the copy from
// its source. Which prototypes to copy and which functions to remake are read off the first two battles built, and
// the first pair is played on a copy and on a fresh build: if the two differ, or with SHOWDOWN_SIM_COPY=0, every
// pair gets a fresh build.
let copying = process.env.SHOWDOWN_SIM_COPY === '0' ? false : null; // null: not checked yet
const COPIED = new Set([Object.prototype, Array.prototype]);
const REMADE = new Map(); // prototype -> [[key, make]]: own functions of its objects that close over the object

function learnCopying(a, b) {
	for (const x of [a, a.field, a.queue, a.actions, a.prng, a.prng.rng, ...a.sides, ...a.sides.flatMap(s => s.pokemon)]) {
		COPIED.add(Object.getPrototypeOf(x));
	}
	// An own function that differs between two battles' objects was made for each object, so it may close over it
	const twins = [[a, b], [a.field, b.field], [a.queue, b.queue], [a.actions, b.actions], [a.prng, b.prng],
		[a.prng.rng, b.prng.rng], [a.sides[0], b.sides[0]], [a.sides[0].pokemon[0], b.sides[0].pokemon[0]]];
	for (const [x, y] of twins) {
		const keys = Object.keys(x).filter(k => typeof x[k] === 'function' && x[k] !== y[k]);
		if (keys.length) REMADE.set(Object.getPrototypeOf(x), keys.map(k => [k, new Function(`return (${x[k]})`)]));
	}
}

function copyBattle(src) {
	const memo = new Map();
	const remake = [];
	function copy(v) {
		if (v === null || typeof v !== 'object') return v;
		let out = memo.get(v);
		if (out !== undefined) return out;
		if (Array.isArray(v)) {
			out = new Array(v.length);
			memo.set(v, out);
			for (let i = 0; i < v.length; i++) out[i] = copy(v[i]);
			return out;
		}
		const proto = Object.getPrototypeOf(v);
		if (proto === Map.prototype) {
			memo.set(v, out = new Map());
			for (const [k, x] of v) out.set(copy(k), copy(x));
			return out;
		}
		if (proto === Set.prototype) {
			memo.set(v, out = new Set());
			for (const x of v) out.add(copy(x));
			return out;
		}
		if (proto !== null && !COPIED.has(proto)) return v; // shared by every battle, and never written by one
		memo.set(v, out = Object.create(proto));
		for (const k of Object.keys(v)) out[k] = copy(v[k]);
		if (REMADE.has(proto)) remake.push(out);
		return out;
	}
	const battle = copy(src);
	for (const out of remake) {
		for (const [k, make] of REMADE.get(Object.getPrototypeOf(out))) out[k] = make.call(out);
	}
	return battle;
}

function play(req, sets, pair, played, bases) {
	// A forced switch (after a faint or U-turn) is a switch-in only: the target leads and no turn is played
	const forced = req.sides.map((side, i) => side.forceSwitch && 'switch' in pair[i]);
	const leads = req.sides.map((side, i) => {
		if (forced[i]) return pair[i].switch;
		return side.team[side.active].hp ? side.active : side.team.findIndex(m => m.hp);
	});
	// With a switch-in and no turn, the result depends only on who leads: the other side's choice is never read.
	// Pairs that differ only there share one result (the same object, written out once per pair).
	const key = forced.some(Boolean) ? leads.join(',') : null;
	if (key !== null && played.has(key)) return played.get(key);
	const result = playOne(req, sets, pair, forced, leads, bases);
	if (key !== null) played.set(key, result);
	return result;
}

// One pair's turn, on a copy of the request's battle for these leads (built the first time: `bases` holds them)
function playOne(req, sets, pair, forced, leads, bases) {
	const key = leads.join(',');
	if (copying === null) {
		const base = build(req, sets, leads), built = build(req, sets, leads);
		let copied = null;
		try {
			learnCopying(base.battle, build(req, sets, leads).battle);
			copied = turn(req, copyBattle(base.battle), base.orders, pair, forced);
		} catch {}
		const result = turn(req, built.battle, built.orders, pair, forced);
		copying = copied !== null && JSON.stringify(copied) === JSON.stringify(result);
		if (copying) bases.set(key, base);
		else process.stderr.write('showdown_sim.js: a copied battle played differently from a built one: building every battle\n');
		return result;
	}
	if (!copying) {
		const {battle, orders} = build(req, sets, leads);
		return turn(req, battle, orders, pair, forced);
	}
	let base = bases.get(key);
	if (!base) bases.set(key, base = build(req, sets, leads));
	return turn(req, copyBattle(base.battle), base.orders, pair, forced);
}

function turn(req, battle, orders, pair, forced) {
	const mark = battle.log.length;
	const defaulted = [false, false];
	if (!forced.some(Boolean)) {
		battle.sides.forEach((s, i) => {
			const text = choiceText(pair[i], orders[i], req.sides[i], s.active[0]);
			if (text === 'default' || (!battle.choose(s.id, text) && !battle.choose(s.id, text.replace(' terastallize', '')))) {
				battle.choose(s.id, 'default');
				defaulted[i] = true;
			}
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
		defaulted,
		weather: battle.field.weather || null,
		terrain: battle.field.terrain || null,
		sides: battle.sides.map((s, i) => ({
			active: s.active[0].ourIndex,
			forceSwitch: !!s.activeRequest?.forceSwitch,
			conditions: Object.fromEntries(Object.entries(s.sideConditions).map(([id, st]) => [id, st.layers || 1])),
			team: [...s.pokemon].sort((a, b) => a.ourIndex - b.ourIndex).map(p => ({
				hp: p.hp, maxhp: p.maxhp, status: p.status || null, boosts: p.boosts, terastallized: !!p.terastallized,
				activeTurns: p.isActive ? p.activeMoveActions + 1 : 0,
				protectCounter: Math.round(Math.log(p.volatiles.stall?.counter ?? 1) / Math.log(3)),
				statusTurns: p.status === 'slp' ? p.statusState.startTime - p.statusState.time : p.statusState.stage || 0,
				pp: Object.fromEntries(p.moveSlots.map(m => [m.id, m.pp])),
			})),
		})),
	};
}

// A step request's results: every pair from its seed, the sets sampled once and shared by every pair.
function stepResults(req) {
	generator.setSeed(seedOf(req.seed + 1));
	const sets = req.sides.map(side => side.team.map(mon => completeSet(mon)));
	const played = new Map(); // forced-switch results already played for this request
	const bases = new Map(); // this request's built battles, by leads, which each pair plays a copy of
	return req.pairs.map(pair => play(req, sets, pair, played, bases));
}

function answer(line) {
	try {
		const req = JSON.parse(line);
		generator.setSeed(seedOf(req.seed + 1));
		if (req.damageRange) { // the damage range Showdown's code gives a set for an observed hit (for tests)
			return {range: damageFitsUncached(req.damageRange.obs, req.damageRange.set, true)};
		}
		if (req.damageCheck) { // whether each candidate {item, ability, teraType} (names) fits an observed hit (for tests and audits)
			return {fits: req.damageCheck.candidates.map(c => damageFits(req.damageCheck.obs, c))};
		}
		if (req.counters) {
			const reply = {counters: JSON.parse(JSON.stringify(counters)), copying};
			if (req.reset) for (const path of Object.keys(counters)) counters[path] = {draws: 0, unexplainedMoves: 0, speedSeen: 0, speedFiltered: 0};
			return reply;
		}
		if (req.prior) {
			return {priors: req.prior.map(species => {
				const table = rolesOf(species);
				if (!table) return null;
				const tally = {item: {}, ability: {}, teraType: {}, moves: {}};
				const add = (kind, key) => { tally[kind][key] = (tally[kind][key] || 0) + 1; };
				for (let k = 0; k < req.draws; k++) {
					const s = generator.randomSet(table.name);
					add('item', toID(s.item)); add('ability', toID(s.ability)); add('teraType', toID(s.teraType));
					for (const m of s.moves.map(toID)) add('moves', m);
				}
				const top = obj => Object.entries(obj).sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).map(e => e[0]);
				return {item: top(tally.item)[0], ability: top(tally.ability)[0], teraType: top(tally.teraType)[0],
					moves: top(tally.moves), n: req.draws};
			})};
		}
		if (req.sampleWithRole) {
			const fits = [];
			const sets = req.sampleWithRole.map(({mon, truth}) => {
				const known = mon.moves.map(m => m.id), roles = fittingRoles(mon.species, truth);
				fits.push(roles ? roles.size : 0);
				if (!roles) return null;
				const set = completeSet(mon, 'audit', truth);
				return {moves: set.moves.filter(id => !known.includes(id)).map(moveData), item: toID(set.item),
					ability: toID(set.ability), teraType: toID(set.teraType)};
			});
			return {sets, fits};
		}
		if (req.sample) {
			return {sets: req.sample.map(mon => {
				const known = mon.moves.map(m => m.id), set = completeSet(mon, counters[req.kind] ? req.kind : 'sample');
				return {moves: set.moves.filter(id => !known.includes(id)).map(moveData), item: toID(set.item),
					ability: toID(set.ability), teraType: toID(set.teraType)};
			})};
		}
		return {results: stepResults(req)};
	} catch (e) {
		return {error: String(e?.stack || e)};
	}
}

function write(reply) {
	process.stdout.write(JSON.stringify(reply) + '\n');
}

// One request at a time, in order. A rounds request plays one round per turn of the event loop, so each line is
// written out (and stdin read) between rounds.
const pending = [];
let busy = false;

function next() {
	if (busy || !pending.length) return;
	const line = pending.shift();
	let req = null;
	try {
		req = JSON.parse(line);
	} catch {}
	if (!req || !Array.isArray(req.rounds)) {
		write(answer(line));
		next();
		return;
	}
	busy = true;
	let until = typeof req.ms === 'number' ? performance.now() + req.ms : Infinity;
	const todo = req.rounds.flatMap(job => job.seeds.map(seed => ({...job, seed})));
	(function round() {
		const job = todo.shift();
		if (!job) {
			busy = false;
			next();
			return;
		}
		if (performance.now() >= until) {
			write({skipped: true});
		} else if (!job.pairs.length) {
			write({results: []}); // this process has none of the job's pairs
		} else {
			try {
				write({results: stepResults(job)});
			} catch (e) {
				write({error: String(e?.stack || e)});
				until = -Infinity; // the caller gives up on the whole request: skip the rest
			}
		}
		setImmediate(round);
	})();
}

readline.createInterface({input: process.stdin}).on('line', line => {
	pending.push(line);
	next();
});
