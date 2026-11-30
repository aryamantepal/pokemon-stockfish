'use strict';

// Runs traces against the real deploy/*.js code for tests/formal/test_model_*.py. Reads
// {kind, config, traces} as JSON on stdin and prints, for each trace, the list of
// observations after every op. The Python side holds the model and compares.

const path = require('path');
const deploy = path.join(__dirname, '..', '..', 'deploy');
const {createGuard, toId, loginProof} = require(path.join(deploy, 'arena-guard.js'));
const {createAccounts} = require(path.join(deploy, 'arena-accounts.js'));
const {createRemote, presenceDoc} = require(path.join(deploy, 'arena-remote.js'));

const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));

function runGuard(cfg, trace) {
	let now = 1000;
	const env = {
		ARENA_MAX_CONNECTIONS: String(cfg.maxConnections), ARENA_MAX_NEW_CONNECTIONS: String(cfg.maxNew),
		ARENA_CONNECTION_WINDOW_SEC: String(cfg.window), ARENA_MAX_CHALLENGES: String(cfg.maxChallenges),
		ARENA_CHALLENGE_WINDOW_SEC: String(cfg.window),
	};
	const guard = createGuard(env, () => now);
	// the windows are in whole seconds in the env, so a tick of 1 is 1000 ms
	const out = [];
	for (const op of trace) {
		if (op[0] === 'tick') {
			now += op[1] * 1000;
			out.push(null);
		} else if (op[0] === 'claim') {
			const r = guard.claimConnection(op[1], op[2]);
			out.push(r.ok ? 'ok' : r.reason);
		} else if (op[0] === 'challenge') {
			out.push(guard.allowChallenge(op[1]));
		}
	}
	return out;
}

function runPresence(cfg, trace) {
	// one declared agent, "Bot"; the clock is in seconds
	let now = 1000 * 1000;
	let connected = false;
	const logs = [];
	const user = {id: 'bot', get connected() { return connected; }, disconnectAll() { connected = false; }};
	const files = {};
	const fsApi = {writeFileSync(f, d) { files.tmp = d; }, renameSync() { files.doc = files.tmp; }};
	const guard = createGuard({ARENA_REMOTE_AGENTS: 'Bot', ARENA_SECRET_BOT: 'x'.repeat(40)}, () => now);
	const remote = createRemote({
		guard, env: {ARENA_REMOTE_AGENTS: 'Bot'}, resultsDir: '/tmp/none', now: () => now, log: m => logs.push(m), fs: fsApi,
		Users: {get: id => (id === 'bot' ? user : null)},
	});
	const out = [];
	for (const op of trace) {
		if (op[0] === 'tick') now += op[1] * 1000;
		else if (op[0] === 'connect') connected = true;
		else if (op[0] === 'disconnect') connected = false;
		else if (op[0] === 'ping') remote.touch(user);
		else if (op[0] === 'sweep') remote.sweep();
		const doc = presenceDoc(new Map([['bot', 'Bot']]), remote.lastSeen, id => connected, now);
		out.push({online: doc.online.length === 1, connected, seen: remote.lastSeen.has('bot')});
	}
	return out;
}

function runAccounts(cfg, text) {
	const files = new Map([['/a.json', text]]);
	const fsApi = {statSync: () => ({mtimeMs: 1, size: text.length}), readFileSync: f => files.get(f)};
	const accounts = createAccounts({file: '/a.json', fs: fsApi});
	accounts.reload();
	return [...accounts.accounts].map(([id, a]) => [id, a.league]).sort((x, y) => (x[0] < y[0] ? -1 : x[0] > y[0] ? 1 : 0));
}

const run = {accounts: runAccounts, guard: runGuard, presence: runPresence, toid: (c, t) => toId(t), proof: (c, t) => loginProof(t[0], t[1], t[2])}[input.kind];
process.stdout.write(JSON.stringify(input.traces.map(t => run(input.config, t))));
