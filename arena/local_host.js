'use strict';
// Hosts Pokémon Showdown battles in-process for arena/local.py: Showdown's own BattleStream, with
// no server and no websocket.
//
//   node arena/local_host.js <.showdown dir>
//
// Reads one JSON request per line on stdin and writes one JSON reply per line.
//   {op: "start", format, seed, players: [{name, team, seed}, {name, team, seed}]}
//   {op: "choose", choices: {p1: "move 1", p2: "switch 3"}}
//   {op: "forfeit", side: "p1"}
// Every reply is {msgs: {p1: [line, ...], p2: [line, ...]}, ended: bool}: what each player would have
// received over the websocket since the last reply, in the order the simulator emitted it. A line is a
// protocol line ("|move|p1a: Pikachu|Thunderbolt|p2a: Gyarados") or a "|request|{...}" or "|error|..."
// line. Each player gets its own view (the simulator's `|split|` lines resolved for that side), so a
// side's lines never carry the other side's hidden information.
// `team` is null (a random-battle format generates one), packed, or Showdown export text. A seed is four
// 16-bit words (Showdown's Gen 5 PRNG state); a player's seed generates its random team. arena/local.py sends
// all of them. A battle seed may also be one integer, and a missing player seed is derived from the battle's.
const path = require('path');
const readline = require('readline');

const SD = path.resolve(process.argv[2]);
const {BattleStream} = require(path.join(SD, 'dist/sim/battle-stream'));
const {extractChannelMessages} = require(path.join(SD, 'dist/sim/battle'));
const {Teams} = require(path.join(SD, 'dist/sim/teams'));

let stream = null;
let out = null;

function fresh() {
	return {msgs: {p1: [], p2: []}, ended: false};
}

function newStream() {
	const s = new BattleStream({noCatch: true});
	// Capture what the stream would push, in order, instead of reading it back asynchronously.
	s.pushMessage = (type, data) => {
		if (type === 'update') {
			const channels = extractChannelMessages(data, [1, 2]);
			// A chunk is lines joined by "\n"; a line can itself be multi-line only before splitting
			for (const [side, ch] of [['p1', 1], ['p2', 2]]) {
				for (const chunk of channels[ch]) for (const line of chunk.split('\n')) if (line) out.msgs[side].push(line);
			}
		} else if (type === 'sideupdate') {
			const i = data.indexOf('\n');
			const side = data.slice(0, i);
			if (out.msgs[side]) for (const line of data.slice(i + 1).split('\n')) if (line) out.msgs[side].push(line);
		} else if (type === 'end') {
			out.ended = true;
		}
	};
	return s;
}

function packed(team) {
	if (team === null || team === undefined) return null;
	// Export text has line breaks; packed teams are a single line with "|" separators
	if (team.includes('\n') || !team.includes('|')) return Teams.pack(Teams.import(team));
	return team;
}

function write(line) {
	stream._write(line);
}

function handle(req) {
	out = fresh();
	if (req.op === 'start') {
		stream = newStream();
		const seed = Array.isArray(req.seed) ? req.seed : [req.seed & 0xffff, (req.seed >>> 16) & 0xffff, 0x5eed, 0x2b1d];
		write(`>start ${JSON.stringify({formatid: req.format, seed})}`);
		req.players.forEach((p, i) => {
			// Random teams come from each player's own seed, not the battle's, so derive one from the battle's
			const opts = {name: p.name, seed: Array.isArray(p.seed) ? p.seed : [seed[0], seed[1], 0x7e4d + i, seed[3]]};
			const team = packed(p.team);
			if (team) opts.team = team;
			write(`>player p${i + 1} ${JSON.stringify(opts)}`);
		});
	} else if (req.op === 'choose') {
		for (const side of ['p1', 'p2']) {
			if (req.choices[side] !== undefined) write(`>${side} ${req.choices[side]}`);
		}
	} else if (req.op === 'forfeit') {
		write(`>forcelose ${req.side}`);
	} else {
		throw new Error(`unknown op ${req.op}`);
	}
	return out;
}

const rl = readline.createInterface({input: process.stdin});
rl.on('line', line => {
	let reply;
	try {
		reply = handle(JSON.parse(line));
	} catch (e) {
		reply = {error: String(e && e.stack || e)};
	}
	process.stdout.write(JSON.stringify(reply) + '\n');
});
