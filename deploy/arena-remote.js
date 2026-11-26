'use strict';

// Hosted agents that run on another machine (deploy/README.md, "Hosting a remote
// agent"). The Showdown process records their battle results itself, so a remote
// agent can't invent them, and keeps a presence file so the front page can show an
// agent as offline when its machine is asleep. deploy/showdown-config.js wires these
// functions into the server; the decisions are pure so tests can run them without one.

const fs = require('fs');
const path = require('path');
const {toId} = require('./arena-guard');

const NORMAL_FORMAT = 'gen9randombattle';
const LONG_TIMER_FORMAT = 'gen9randombattlelongtimer';

// An agent pings every 20 seconds (arena/remote.py). The page treats an agent as
// online while its last ping is under PRESENCE_FRESH_MS old; past STALE_MS the
// server drops the connection, which frees the name for the agent's next login.
const PRESENCE_FRESH_MS = 60 * 1000;
const STALE_MS = 120 * 1000;
const SWEEP_MS = 15 * 1000;
const PRESENCE_FILE = 'presence.json';

// The names as declared in ARENA_REMOTE_AGENTS, case kept: they name the results
// files, and Caddy serves those paths case-sensitively.
function declaredNames(env) {
	const names = new Map();
	for (const word of String((env || {}).ARENA_REMOTE_AGENTS || '').split(/\s+/)) {
		const id = toId(word);
		if (id) names.set(id, word);
	}
	return names;
}

// Which results file a battle of this agent goes to, as for the bot copies:
// Name.jsonl for the normal clock, NameLong.jsonl for the long timer. A numbered
// copy adds its digits at the end (Name2.jsonl, NameLong2.jsonl). Any other format
// goes to Name-other.jsonl, which no board reads.
function resultsFileName(agentName, battleFormat, copy = '') {
	const format = toId(battleFormat);
	if (format === NORMAL_FORMAT) return `${agentName}${copy}.jsonl`;
	if (format === LONG_TIMER_FORMAT) return `${agentName}Long${copy}.jsonl`;
	return `${agentName}${copy}-other.jsonl`;
}

function isoSeconds(ms) {
	return new Date(ms).toISOString().slice(0, 19) + '+00:00';
}

// One line per remote agent in the battle, from that agent's point of view. The shape
// is arena.serve.result_record's, so the same boards read it. There is no clock
// record: the server can't see the agent's decision times. `fallback` is only
// written when the agent said it played on its fallback (see "arenafallback").
// `league` is the other player's declared league, when that name has an account
// (leagueOf(userid) returns 'human', 'cpu', 'llm' or nothing).
function resultRecords(battle, winnerid, remoteAgent, now, leagueOf) {
	const players = (battle.players || []).filter(player => player && player.id);
	const records = [];
	for (const player of players) {
		const agent = remoteAgent(player.id);
		if (!agent) continue;
		const other = players.find(candidate => candidate !== player);
		const record = {
			time: isoSeconds(now),
			bot: player.name || player.id,
			opponent: other ? (other.name || other.id) : '?',
			outcome: !winnerid ? 'tied' : winnerid === player.id ? 'won' : 'lost',
			turns: Number(battle.turn) || 0,
			battle: battle.roomid,
			format: battle.format,
			recorder: 'server',
		};
		if (battle.arenaFallback && battle.arenaFallback.has(player.id)) record.fallback = true;
		const league = other && leagueOf ? leagueOf(other.id) : null;
		if (league) record.league = league;
		records.push({agent, record});
	}
	return records;
}

// Appends the battle's results. The agent's name in the file name is the declared
// one plus any copy digits, so PokeChamp2 would write PokeChamp2.jsonl.
function recordBattle(battle, winnerid, ctx) {
	const names = declaredNames(ctx.env);
	const written = [];
	const leagueOf = id => (ctx.accounts ? ctx.accounts.leagueOf(id) : null);
	for (const {agent, record} of resultRecords(battle, winnerid, id => ctx.guard.remoteAgent(id), ctx.now(), leagueOf)) {
		const base = names.get(agent) || agent;
		const copy = toId(record.bot).slice(agent.length);
		const file = path.join(ctx.resultsDir, resultsFileName(base, battle.format, copy));
		try {
			ctx.fs.appendFileSync(file, JSON.stringify(record) + '\n');
			written.push(file);
		} catch (err) {
			ctx.log(`[arena-remote] could not record ${battle.roomid} in ${file}: ${err && err.message || err}`);
		}
	}
	return written;
}

// {updated, online}: online lists the declared names whose agent is connected and
// has pinged recently. updated lets the page tell a stopped server from a live one.
function presenceDoc(names, lastSeen, isConnected, now) {
	const online = [];
	for (const [id, name] of names) {
		const seen = lastSeen.get(id);
		if (seen !== undefined && now - seen < PRESENCE_FRESH_MS && isConnected(id)) online.push(name);
	}
	return {updated: Math.floor(now / 1000), online};
}

function writePresence(dir, doc, fsApi) {
	const file = path.join(dir, PRESENCE_FILE);
	const tmp = file + '.tmp';
	fsApi.writeFileSync(tmp, JSON.stringify(doc));
	fsApi.renameSync(tmp, file);
}

// The two chat commands an agent sends (arena/remote.py) and the battle-end handler.
// Only a logged-in remote agent may use them. ctx has guard, env, resultsDir, now,
// log, fs and Users, and accounts when there are any.
function createRemote(ctx) {
	const lastSeen = new Map();

	function agentOf(user) {
		return user && ctx.guard.remoteAgent(user.id);
	}
	function touch(user) {
		const agent = agentOf(user);
		if (agent) lastSeen.set(agent, ctx.now());
		return agent;
	}
	function isConnected(id) {
		const user = ctx.Users.get(id);
		return !!(user && user.connected);
	}

	const commands = {
		arenaping(target, room, user) {
			if (!touch(user)) return this.errorReply('Only a hosted remote agent can use this.');
		},
		arenafallback(target, room, user) {
			const agent = touch(user);
			if (!agent) return this.errorReply('Only a hosted remote agent can use this.');
			const game = room && (room.battle || room.game);
			if (!game || !game.playerTable || !game.playerTable[user.id]) {
				return this.errorReply('Send this in a battle you are playing.');
			}
			if (!game.arenaFallback) game.arenaFallback = new Set();
			game.arenaFallback.add(user.id);
		},
	};

	function onBattleEnd(battle, winnerid) {
		try {
			recordBattle(battle, winnerid, ctx);
		} catch (err) {
			ctx.log(`[arena-remote] could not record ${battle && battle.roomid}: ${err && err.stack || err}`);
		}
	}

	function sweep() {
		const names = declaredNames(ctx.env);
		const now = ctx.now();
		for (const [id] of names) {
			const seen = lastSeen.get(id);
			if (seen === undefined || now - seen < STALE_MS || !isConnected(id)) continue;
			const user = ctx.Users.get(id);
			ctx.log(`[arena-remote] ${id} has not pinged for ${Math.round((now - seen) / 1000)}s; disconnecting it`);
			user.disconnectAll();
			lastSeen.delete(id);
		}
		try {
			writePresence(ctx.resultsDir, presenceDoc(names, lastSeen, isConnected, now), ctx.fs);
		} catch (err) {
			ctx.log(`[arena-remote] could not write ${PRESENCE_FILE}: ${err && err.message || err}`);
		}
	}

	return {commands, handlers: {onBattleEnd}, touch, sweep, lastSeen, SWEEP_MS};
}

module.exports = {
	LONG_TIMER_FORMAT,
	NORMAL_FORMAT,
	PRESENCE_FILE,
	PRESENCE_FRESH_MS,
	STALE_MS,
	SWEEP_MS,
	createRemote,
	declaredNames,
	presenceDoc,
	recordBattle,
	resultRecords,
	resultsFileName,
	writePresence,
};
