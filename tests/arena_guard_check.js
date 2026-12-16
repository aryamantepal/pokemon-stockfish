'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const guardLib = require(path.join(root, 'deploy/arena-guard'));
const remoteLib = require(path.join(root, 'deploy/arena-remote'));
const {
	DEFAULT_LIMITS,
	DEFAULT_RESERVED,
	createGuard,
	holderIsLive,
	isLocalIp,
	isReserved,
	loginProof,
	limitsFromEnv,
	parseList,
	reclaimAddress,
	toId,
} = guardLib;

function parseArenaEnv(text) {
	const env = {};
	for (const line of text.split('\n')) {
		const trimmed = line.trim();
		if (!trimmed || trimmed.startsWith('#') || trimmed.startsWith(';')) continue;
		const eq = trimmed.indexOf('=');
		if (eq < 0) continue;
		const key = trimmed.slice(0, eq).trim();
		let value = trimmed.slice(eq + 1).trim();
		if (value.length >= 2 && value.startsWith('"') && value.endsWith('"')) value = value.slice(1, -1);
		env[key] = value;
	}
	return env;
}

function testIdsAndReserved() {
	assert.strictEqual(toId('Aryaman Tepal'), 'aryamantepal');
	assert.strictEqual(toId('Mew-two'), 'mewtwo');
	assert.strictEqual(toId('mewtwo２'), 'mewtwo'); // fullwidth digit is not [0-9], so it folds away

	const names = new Set(['mewtwo', 'aryamantepal']);
	assert.strictEqual(isReserved('Mewtwo', names), true);
	assert.strictEqual(isReserved('Mew Two', names), true);
	assert.strictEqual(isReserved('Mewtwo2', names), true);
	assert.strictEqual(isReserved('aryamantepal99', names), true);
	assert.strictEqual(isReserved('Aryaman Tepal', names), true);
	assert.strictEqual(isReserved('Mewtwotwo', names), false);
	assert.strictEqual(isReserved('notmewtwo', names), false);
	assert.strictEqual(isReserved('Pikachu', names), false);
	assert.strictEqual(isReserved('', names), false);
	assert.strictEqual(isReserved('123', names), false);
}

function testReclaimAddress() {
	const disconnected = {connected: false, registered: false, latestIp: '203.0.113.1', connections: []};
	assert.strictEqual(holderIsLive(disconnected), false);
	assert.strictEqual(reclaimAddress(disconnected, '198.51.100.2'), '198.51.100.2');
	assert.strictEqual(reclaimAddress(disconnected, '203.0.113.1'), null);
	// A missing address is '', which is not the address the holder still has.
	assert.strictEqual(reclaimAddress(disconnected, undefined), '');
	assert.strictEqual(reclaimAddress(disconnected, ''), '');

	const live = {connected: true, registered: false, latestIp: '203.0.113.1', connections: [{}]};
	assert.strictEqual(holderIsLive(live), true);
	assert.strictEqual(reclaimAddress(live, '198.51.100.2'), null);

	// Flag still says connected, but the socket list is empty.
	const stale = {connected: true, registered: false, latestIp: '203.0.113.1', connections: []};
	assert.strictEqual(holderIsLive(stale), false);
	assert.strictEqual(reclaimAddress(stale, '198.51.100.2'), '198.51.100.2');

	const registered = {connected: false, registered: true, latestIp: '203.0.113.1', connections: []};
	assert.strictEqual(reclaimAddress(registered, '198.51.100.2'), null);
	assert.strictEqual(reclaimAddress(null, '198.51.100.2'), null);
	assert.strictEqual(holderIsLive(null), false);
}

function testLocalIps() {
	for (const ip of ['', '127.0.0.1', '::1', '::ffff:127.0.0.1']) {
		assert.strictEqual(isLocalIp(ip), true, ip);
	}
	assert.strictEqual(isLocalIp('203.0.113.10'), false);
	assert.strictEqual(isLocalIp(undefined), false);
	assert.strictEqual(isLocalIp('::ffff:203.0.113.10'), false);
}

function testEnvParsing() {
	assert.deepStrictEqual(limitsFromEnv({}), DEFAULT_LIMITS);
	const broken = limitsFromEnv({
		ARENA_MAX_CHALLENGES: 'lots',
		ARENA_CONNECTION_WINDOW_SEC: '0',
		ARENA_MAX_CONNECTIONS: '-3',
	});
	assert.strictEqual(broken.maxChallenges, DEFAULT_LIMITS.maxChallenges);
	assert.strictEqual(broken.connectionWindowMs, DEFAULT_LIMITS.connectionWindowMs);
	assert.strictEqual(broken.maxConnections, DEFAULT_LIMITS.maxConnections);
	// A window under one second used to floor to 0 ms, which counts no hits and so turns the limit off
	for (const tiny of ['0.5', '5e-324', '0.999']) {
		assert.strictEqual(limitsFromEnv({ARENA_CHALLENGE_WINDOW_SEC: tiny}).challengeWindowMs, DEFAULT_LIMITS.challengeWindowMs, tiny);
	}
	assert.strictEqual(limitsFromEnv({ARENA_CHALLENGE_WINDOW_SEC: '1'}).challengeWindowMs, 1000);

	const off = createGuard({
		ARENA_MAX_CONNECTIONS: '0',
		ARENA_MAX_NEW_CONNECTIONS: '2',
		ARENA_MAX_CHALLENGES: '0',
	});
	assert.strictEqual(off.claimConnection('1.1.1.1', 100).ok, true);
	assert.strictEqual(off.claimConnection('1.1.1.1', 100).ok, true);
	assert.strictEqual(off.claimConnection('1.1.1.1', 100).reason, 'rate');
	for (let i = 0; i < 100; i++) assert.strictEqual(off.allowChallenge('1.1.1.1'), true);

	const onlyBots = createGuard({ARENA_BOTS: 'Mewtwo', ARENA_RESERVED_NAMES: ''});
	assert.deepStrictEqual([...onlyBots.reserved], ['mewtwo']);
	assert.strictEqual(onlyBots.filterName('Aryaman', '203.0.113.5'), 'Aryaman');
	assert.strictEqual(onlyBots.filterName('Mewtwo', '203.0.113.5'), '');
	assert.strictEqual(onlyBots.filterName('Mewtwo', ''), 'Mewtwo');
	assert.strictEqual(onlyBots.filterName('Mewtwo2', '203.0.113.5'), '');

	const variants = createGuard({ARENA_BOTS: 'Mewtwo Magikarp', ARENA_VARIANT_SUFFIXES: 'Long', ARENA_RESERVED_NAMES: ''});
	assert.deepStrictEqual([...variants.reserved].sort(), ['magikarp', 'magikarplong', 'mewtwo', 'mewtwolong']);
	for (const name of ['MewtwoLong', 'mewtwo long', 'MagikarpLong2']) {
		assert.strictEqual(variants.filterName(name, '203.0.113.5'), '', name);
		assert.strictEqual(variants.filterName(name, ''), name, name);
	}
	assert.strictEqual(variants.filterName('Long', '203.0.113.5'), 'Long');
	assert.strictEqual(onlyBots.filterName('MewtwoLong', '203.0.113.5'), 'MewtwoLong');
}

function testArenaEnvMatchesDefaults() {
	const env = parseArenaEnv(fs.readFileSync(path.join(root, 'deploy/arena.env'), 'utf8'));
	assert.deepStrictEqual(limitsFromEnv(env), DEFAULT_LIMITS);
	assert.deepStrictEqual(parseList(env.ARENA_RESERVED_NAMES).sort(), [...DEFAULT_RESERVED].sort());
	const bots = ['magikarp', 'rampardos', 'alakazam', 'mewtwo', 'arceus'];
	assert.deepStrictEqual(parseList(env.ARENA_BOTS), bots);
	assert.deepStrictEqual(parseList(env.ARENA_VARIANT_SUFFIXES), ['long', 'ou']);
	const guard = createGuard(env);
	for (const bot of bots.map(b => b + 'long')) {
		assert.strictEqual(guard.filterName(bot + '2', '198.51.100.8'), '', bot + '2');
		assert.strictEqual(guard.filterName(bot, '127.0.0.1'), bot, bot);
	}
	for (const bot of bots) {
		assert.strictEqual(guard.reserved.has(bot), true, bot);
		assert.strictEqual(guard.filterName(bot, '198.51.100.8'), '', bot);
		assert.strictEqual(guard.filterName(bot + '2', '198.51.100.8'), '', bot + '2');
		assert.strictEqual(guard.filterName(bot, '127.0.0.1'), bot, bot);
	}
	assert.strictEqual(guard.filterName('Aryaman Tepal', '198.51.100.8'), '');
	assert.strictEqual(guard.filterName('Magikarp', '198.51.100.8'), '');
	assert.strictEqual(guard.filterName('Magikarp', '127.0.0.1'), 'Magikarp');
	assert.strictEqual(guard.filterName('Mewtwo2', '198.51.100.8'), '');
	assert.strictEqual(guard.filterName('AshBot', '198.51.100.8'), 'AshBot');
	assert.strictEqual(guard.filterName('Red', '198.51.100.8'), 'Red');
	// Retired usernames stay reserved, including the numbered copies.
	for (const retired of ['randombot', 'maxpowerbot', 'heuristicbot', 'searchbot']) {
		assert.strictEqual(guard.reserved.has(retired), true, retired);
		assert.strictEqual(guard.filterName(retired, '198.51.100.8'), '', retired);
		assert.strictEqual(guard.filterName(retired + '2', '198.51.100.8'), '', retired + '2');
		assert.strictEqual(guard.filterName(retired, ''), retired, retired);
	}
}

const SECRET = '0123456789abcdef0123456789abcdef';
const REMOTE_ENV = {
	ARENA_BOTS: 'Mewtwo',
	ARENA_REMOTE_AGENTS: 'PokeChamp NoSecretBot ShortBot',
	ARENA_SECRET_POKECHAMP: SECRET,
	ARENA_SECRET_SHORTBOT: 'too-short',
	ARENA_SECRET_UNDECLARED: SECRET,
};

function testRemoteLoginProof() {
	// The same value arena/remote.py computes; tests/test_remote.py pins the same vector.
	assert.strictEqual(
		loginProof(SECRET, 'c0ffee', 'pokechamp'),
		'arena:44abf764f1d01ba2d14c3d87f6cda8d068b4875b9218c192f0c571efff4fc273'
	);

	const guard = createGuard(REMOTE_ENV);
	assert.deepStrictEqual([...guard.secrets.keys()], ['pokechamp']); // short and undeclared secrets are ignored
	for (const name of ['pokechamp', 'nosecretbot', 'shortbot']) assert.strictEqual(guard.reserved.has(name), true, name);
	assert.strictEqual(guard.remoteAgent('PokeChamp2'), 'pokechamp');
	assert.strictEqual(guard.remoteAgent('Pikachu'), null);

	const proof = loginProof(SECRET, 'c0ffee', 'pokechamp');
	assert.strictEqual(guard.verifyLogin('PokeChamp', proof, 'c0ffee'), true);
	assert.strictEqual(guard.verifyLogin('Poke Champ', proof, 'c0ffee'), true); // same id
	assert.strictEqual(guard.verifyLogin('PokeChamp2', loginProof(SECRET, 'c0ffee', 'pokechamp2'), 'c0ffee'), true);

	assert.strictEqual(guard.verifyLogin('PokeChamp', proof, 'another-connection'), false); // not replayable
	assert.strictEqual(guard.verifyLogin('PokeChamp2', proof, 'c0ffee'), false); // bound to the name
	assert.strictEqual(guard.verifyLogin('PokeChamp', loginProof('x'.repeat(32), 'c0ffee', 'pokechamp'), 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('PokeChamp', '', 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('PokeChamp', undefined, 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('PokeChamp', 'arena:', 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('PokeChamp', proof.slice(6), 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('PokeChamp', proof, ''), false);
	assert.strictEqual(guard.verifyLogin('PokeChamp', proof + 'x', 'c0ffee'), false);
	// No usable secret for the name: nothing verifies, even a proof made with some other secret
	assert.strictEqual(guard.verifyLogin('NoSecretBot', loginProof(SECRET, 'c0ffee', 'nosecretbot'), 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('ShortBot', loginProof('too-short', 'c0ffee', 'shortbot'), 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('Undeclared', loginProof(SECRET, 'c0ffee', 'undeclared'), 'c0ffee'), false);
	assert.strictEqual(guard.verifyLogin('Mewtwo', loginProof(SECRET, 'c0ffee', 'mewtwo'), 'c0ffee'), false);

	const remoteIp = '203.0.113.9';
	assert.strictEqual(guard.filterName('PokeChamp', remoteIp), ''); // no proof
	assert.strictEqual(guard.filterName('PokeChamp', remoteIp, false), '');
	assert.strictEqual(guard.filterName('PokeChamp', remoteIp, true), 'PokeChamp');
	assert.strictEqual(guard.filterName('PokeChamp', ''), 'PokeChamp'); // this machine, like the bots
	assert.strictEqual(guard.filterName('Mewtwo', remoteIp), '');
	assert.strictEqual(guard.filterName('Pikachu', remoteIp), 'Pikachu');
	// A proof does not open a name that is not a remote agent
	assert.strictEqual(guard.filterName('Mewtwo', remoteIp, guard.verifyLogin('Mewtwo', proof, 'c0ffee')), '');
}

function arenaEnvRemoteAgents() {
	const env = parseArenaEnv(fs.readFileSync(path.join(root, 'deploy/arena.env'), 'utf8'));
	assert.deepStrictEqual(parseList(env.ARENA_REMOTE_AGENTS), ['pokechamp']);
	assert.ok(!Object.keys(env).some(key => key.startsWith('ARENA_SECRET_')), 'secrets must not be in arena.env');
	const guard = createGuard(env);
	assert.strictEqual(guard.reserved.has('pokechamp'), true);
	assert.strictEqual(guard.filterName('PokeChamp', '198.51.100.8'), ''); // no secret on this server yet
	assert.strictEqual(guard.filterName('PokeChamp2', '198.51.100.8'), '');
	assert.strictEqual(guard.filterName('PokeChamp', '127.0.0.1'), 'PokeChamp');
}

function fakeBattle(overrides) {
	return Object.assign({
		roomid: 'battle-gen9randombattlelongtimer-12',
		format: 'gen9randombattlelongtimer',
		turn: 17,
		players: [{id: 'ash', name: 'Ash'}, {id: 'pokechamp', name: 'PokeChamp'}],
	}, overrides);
}

function testRemoteResults() {
	const guard = createGuard(REMOTE_ENV);
	const remoteAgent = id => guard.remoteAgent(id);
	const now = Date.UTC(2026, 10, 11, 12, 30, 5);

	const lost = remoteLib.resultRecords(fakeBattle(), 'ash', remoteAgent, now);
	assert.deepStrictEqual(lost, [{agent: 'pokechamp', record: {
		time: '2026-11-11T12:30:05+00:00', bot: 'PokeChamp', opponent: 'Ash', outcome: 'lost', turns: 17,
		battle: 'battle-gen9randombattlelongtimer-12', format: 'gen9randombattlelongtimer', recorder: 'server',
	}}]);
	assert.strictEqual(remoteLib.resultRecords(fakeBattle(), 'pokechamp', remoteAgent, now)[0].record.outcome, 'won');
	assert.strictEqual(remoteLib.resultRecords(fakeBattle(), '', remoteAgent, now)[0].record.outcome, 'tied');
	const marked = fakeBattle({arenaFallback: new Set(['pokechamp'])});
	assert.strictEqual(remoteLib.resultRecords(marked, 'ash', remoteAgent, now)[0].record.fallback, true);
	// Someone else's flag does not mark this agent
	assert.ok(!('fallback' in remoteLib.resultRecords(fakeBattle({arenaFallback: new Set(['ash'])}), 'ash', remoteAgent, now)[0].record));
	assert.deepStrictEqual(remoteLib.resultRecords(fakeBattle({
		players: [{id: 'ash', name: 'Ash'}, {id: 'red', name: 'Red'}],
	}), 'ash', remoteAgent, now), []);

	assert.strictEqual(remoteLib.resultsFileName('PokeChamp', 'gen9randombattle'), 'PokeChamp.jsonl');
	assert.strictEqual(remoteLib.resultsFileName('PokeChamp', 'gen9randombattlelongtimer'), 'PokeChampLong.jsonl');
	assert.strictEqual(remoteLib.resultsFileName('PokeChamp', 'gen9trainercynthiaplatinum'), 'PokeChamp-other.jsonl');
	assert.strictEqual(remoteLib.resultsFileName('PokeChamp', '[Gen 9] Random Battle', '2'), 'PokeChamp2.jsonl');

	const dir = fs.mkdtempSync(path.join(require('os').tmpdir(), 'arena-remote-'));
	const ctx = {guard, env: REMOTE_ENV, resultsDir: dir, now: () => now, log() {}, fs};
	remoteLib.recordBattle(fakeBattle(), 'ash', ctx);
	remoteLib.recordBattle(fakeBattle({format: 'gen9randombattle', roomid: 'battle-gen9randombattle-3'}), 'pokechamp', ctx);
	remoteLib.recordBattle(fakeBattle({players: [{id: 'pokechamp2', name: 'PokeChamp2'}, {id: 'ash', name: 'Ash'}]}), 'ash', ctx);
	assert.deepStrictEqual(fs.readdirSync(dir).sort(), ['PokeChamp.jsonl', 'PokeChampLong.jsonl', 'PokeChampLong2.jsonl']);
	const line = JSON.parse(fs.readFileSync(path.join(dir, 'PokeChampLong.jsonl'), 'utf8').trim());
	assert.strictEqual(line.opponent, 'Ash');
	assert.strictEqual(JSON.parse(fs.readFileSync(path.join(dir, 'PokeChamp.jsonl'), 'utf8')).outcome, 'won');
	// A results directory that can't be written is logged, and does not throw into Showdown
	const logged = [];
	remoteLib.recordBattle(fakeBattle(), 'ash', Object.assign({}, ctx, {resultsDir: path.join(dir, 'missing'), log: m => logged.push(m)}));
	assert.strictEqual(logged.length, 1);
	fs.rmSync(dir, {recursive: true});
}

function testPresence() {
	const names = new Map([['pokechamp', 'PokeChamp']]);
	const now = 1_000_000_000;
	const seen = new Map([['pokechamp', now - 10_000]]);
	assert.deepStrictEqual(remoteLib.presenceDoc(names, seen, () => true, now), {updated: 1_000_000, online: ['PokeChamp']});
	assert.deepStrictEqual(remoteLib.presenceDoc(names, seen, () => false, now).online, []);
	seen.set('pokechamp', now - remoteLib.PRESENCE_FRESH_MS - 1);
	assert.deepStrictEqual(remoteLib.presenceDoc(names, seen, () => true, now).online, []);
	assert.deepStrictEqual(remoteLib.presenceDoc(names, new Map(), () => true, now).online, []);
}

function testRemoteCommandsAndSweep() {
	const dir = fs.mkdtempSync(path.join(require('os').tmpdir(), 'arena-remote-'));
	let now = Date.UTC(2026, 10, 11, 12, 0, 0);
	const users = new Map();
	const logged = [];
	const ctx = {
		guard: createGuard(REMOTE_ENV), env: REMOTE_ENV, resultsDir: dir, now: () => now, log: m => logged.push(m), fs,
		Users: {get: id => users.get(id)},
	};
	const remote = remoteLib.createRemote(ctx);
	const reply = {errors: [], errorReply(m) { this.errors.push(m); }};
	const champ = {id: 'pokechamp', connected: true, disconnected: 0, disconnectAll() { this.disconnected++; this.connected = false; }};
	const ash = {id: 'ash', connected: true};
	users.set('pokechamp', champ);
	const presence = () => JSON.parse(fs.readFileSync(path.join(dir, remoteLib.PRESENCE_FILE), 'utf8'));

	remote.commands.arenaping.call(reply, '', null, ash);
	assert.strictEqual(reply.errors.length, 1);
	assert.strictEqual(remote.lastSeen.size, 0);

	remote.sweep();
	assert.deepStrictEqual(presence().online, []); // connected but never pinged
	remote.commands.arenaping.call(reply, '', null, champ);
	assert.strictEqual(reply.errors.length, 1);
	remote.sweep();
	assert.deepStrictEqual(presence().online, ['PokeChamp']);

	// arenafallback marks the battle, only for a player in it, and only for a remote agent
	const battle = {playerTable: {pokechamp: {}, ash: {}}};
	remote.commands.arenafallback.call(reply, '', {battle}, ash);
	assert.strictEqual(battle.arenaFallback, undefined);
	remote.commands.arenafallback.call(reply, '', {battle: {playerTable: {ash: {}}}}, champ);
	remote.commands.arenafallback.call(reply, '', null, champ);
	assert.strictEqual(reply.errors.length, 4);
	remote.commands.arenafallback.call(reply, '', {battle}, champ);
	assert.deepStrictEqual([...battle.arenaFallback], ['pokechamp']);

	now += remoteLib.PRESENCE_FRESH_MS + 1000; // silent for a minute: offline on the page, still connected
	remote.sweep();
	assert.deepStrictEqual(presence().online, []);
	assert.strictEqual(champ.disconnected, 0);
	now += remoteLib.STALE_MS; // silent for minutes: the server drops it and frees the name
	remote.sweep();
	assert.strictEqual(champ.disconnected, 1);
	assert.ok(logged.some(m => m.includes('has not pinged')));
	remote.sweep();
	assert.strictEqual(champ.disconnected, 1);

	// The battle-end handler records through the same context
	remote.handlers.onBattleEnd(fakeBattle(), 'ash');
	assert.ok(fs.existsSync(path.join(dir, 'PokeChampLong.jsonl')));
	fs.rmSync(dir, {recursive: true});
}

function testLegitimateUseFits() {
	// A person and one agent, same IP. Each finishes a battle every 20 seconds
	// for the whole window (real battles are slower), and each refreshes a few
	// times. Both stay connected. None of that is refused.
	let now = 0;
	const guard = createGuard({}, () => now);
	const ip = '198.51.100.10';
	const browser = guard.claimConnection(ip, 0);
	const agent = guard.claimConnection(ip, 1);
	assert.strictEqual(browser.ok, true);
	assert.strictEqual(agent.ok, true);

	const step = 20 * 1000;
	let challenges = 0;
	for (now = 0; now < guard.limits.challengeWindowMs; now += step) {
		assert.strictEqual(guard.allowChallenge(ip), true, `agent at ${now}`);
		assert.strictEqual(guard.allowChallenge(ip), true, `person at ${now}`);
		challenges += 2;
	}
	assert.ok(challenges >= 60, `only ${challenges} back-to-back challenges fit`);

	// A couple of refreshes on top of the two live connections.
	now += 1000;
	for (let i = 0; i < 4; i++) {
		assert.strictEqual(guard.claimConnection(ip, 2).ok, true, `refresh ${i}`);
	}
}

function testFloodIsStopped() {
	const guard = createGuard({}, () => 1_000_000);
	const ip = '203.0.113.50';
	let opened = 0;
	for (let i = 0; i < 1000; i++) {
		if (guard.claimConnection(ip, opened).ok) opened++;
	}
	assert.strictEqual(opened, guard.limits.maxConnections);

	const reconnects = createGuard({}, () => 2_000_000);
	let accepted = 0;
	for (let i = 0; i < 1000; i++) {
		// Connect and drop: nothing stays open, so only the new-connection cap applies.
		if (reconnects.claimConnection(ip, 0).ok) accepted++;
	}
	assert.strictEqual(accepted, reconnects.limits.maxNewConnections);

	const challenges = createGuard({}, () => 3_000_000);
	let sent = 0;
	for (let i = 0; i < 1000; i++) {
		if (challenges.allowChallenge(ip)) sent++;
	}
	assert.strictEqual(sent, challenges.limits.maxChallenges);

	// A second address has its own budget, and the server's own bots are exempt.
	assert.strictEqual(challenges.allowChallenge('203.0.113.51'), true);
	for (let i = 0; i < 1000; i++) {
		assert.strictEqual(challenges.allowChallenge(''), true);
		assert.strictEqual(reconnects.claimConnection('::1', 1000).ok, true);
	}
}

function testWindowExpires() {
	let now = 10_000;
	const guard = createGuard({
		ARENA_MAX_CHALLENGES: '2',
		ARENA_CHALLENGE_WINDOW_SEC: '60',
		ARENA_MAX_NEW_CONNECTIONS: '1',
		ARENA_CONNECTION_WINDOW_SEC: '60',
	}, () => now);
	const ip = '203.0.113.9';
	assert.strictEqual(guard.allowChallenge(ip), true);
	assert.strictEqual(guard.allowChallenge(ip), true);
	assert.strictEqual(guard.allowChallenge(ip), false);
	assert.strictEqual(guard.claimConnection(ip, 0).ok, true);
	assert.strictEqual(guard.claimConnection(ip, 0).reason, 'rate');
	now += 60 * 1000 + 1;
	assert.strictEqual(guard.allowChallenge(ip), true);
	assert.strictEqual(guard.claimConnection(ip, 0).ok, true);
}

async function testShowdownWiring() {
	process.env.ARENA_BOTS = 'Mewtwo';
	process.env.ARENA_REMOTE_AGENTS = 'PokeChamp';
	process.env.ARENA_SECRET_POKECHAMP = SECRET;
	const resultsDir = fs.mkdtempSync(path.join(require('os').tmpdir(), 'arena-wiring-'));
	process.env.ARENA_RESULTS_DIR = resultsDir;
	process.env.ARENA_RESERVED_NAMES = 'aryamantepal';
	process.env.ARENA_MAX_CONNECTIONS = '2';
	process.env.ARENA_MAX_NEW_CONNECTIONS = '6';
	process.env.ARENA_CONNECTION_WINDOW_SEC = '600';
	process.env.ARENA_MAX_CHALLENGES = '2';
	process.env.ARENA_CHALLENGE_WINDOW_SEC = '600';

	const configPath = path.join(root, 'deploy/showdown-config.js');
	delete require.cache[configPath];
	const config = require(configPath);

	const connections = new Map();
	function socketConnect(worker, workerid, socketid, ip) {
		const id = `${workerid}-${socketid}`;
		const connection = {
			id,
			ip,
			popups: [],
			destroyed: false,
			popup(msg) { this.popups.push(msg); },
			destroy() {
				this.destroyed = true;
				connections.delete(id);
			},
		};
		connections.set(id, connection);
		return connection;
	}
	function socketDisconnect(worker, workerid, socketid) {
		connections.delete(`${workerid}-${socketid}`);
	}
	const renames = [];
	class FakeUser {
		constructor() {
			this.sent = [];
		}
		send(msg) { this.sent.push(msg); }
		async rename(name, token, newlyRegistered, connection) {
			// Showdown calls the namefilter before its first await
			renames.push({name, token, filtered: config.namefilter(name, this), proven: this.arenaProven});
			return true;
		}
	}
	const originalRename = FakeUser.prototype.rename;
	global.Users = {connections, socketConnect, socketDisconnect, User: FakeUser, users: new Map(), get: id => Users.users.get(id)};

	const calls = [];
	global.Chat = {
		loadPlugins() {
			if (this.commands) return;
			this.commands = {
				challenge(target) {
					calls.push(target);
					return `sent:${target}`;
				},
			};
		},
	};

	config.startuphook();
	config.startuphook(); // a second call must not wrap twice and double-count
	assert.ok(FakeUser.prototype.rename !== originalRename);
	assert.deepStrictEqual(Object.keys(config.commands).sort(), ['arenafallback', 'arenaping', 'arenaregister']);
	assert.strictEqual(typeof config.handlers.onBattleEnd, 'function');

	const ip = '203.0.113.8';
	const first = Users.socketConnect(null, 1, '1', ip, 'websocket');
	const second = Users.socketConnect(null, 1, '2', ip, 'websocket');
	assert.strictEqual(first.destroyed, false);
	assert.strictEqual(second.destroyed, false);
	const third = Users.socketConnect(null, 1, '3', ip, 'websocket');
	assert.strictEqual(third.destroyed, true);
	assert.ok(third.popups[0].includes('Too many connections are open'));
	assert.strictEqual(connections.has('1-3'), false);

	Users.socketDisconnect(null, 1, '1');
	Users.socketDisconnect(null, 1, '2');
	// The refused connection above still used a new-connection slot (3 so far).
	// Closing the two live ones frees the concurrent cap. Two more must fit:
	// a double-installed hook would have spent the budget of 6 already.
	const fourth = Users.socketConnect(null, 1, '4', ip, 'websocket');
	const fifth = Users.socketConnect(null, 1, '5', ip, 'websocket');
	assert.strictEqual(fourth.destroyed, false);
	assert.strictEqual(fifth.destroyed, false);
	Users.socketDisconnect(null, 1, '4');
	Users.socketDisconnect(null, 1, '5');
	const sixth = Users.socketConnect(null, 1, '6', ip, 'websocket');
	assert.strictEqual(sixth.destroyed, false);
	Users.socketDisconnect(null, 1, '6');
	const seventh = Users.socketConnect(null, 1, '7', ip, 'websocket');
	assert.strictEqual(seventh.destroyed, true);
	assert.ok(seventh.popups[0].includes('Wait a few minutes'));

	for (let i = 0; i < 6; i++) {
		const local = Users.socketConnect(null, 1, `local${i}`, '', 'websocket');
		assert.strictEqual(local.destroyed, false, `local connection ${i}`);
	}

	function challenge(connectionIp) {
		const ctx = {
			popups: [],
			popupReply(msg) { this.popups.push(msg); },
		};
		const result = Chat.commands.challenge.call(
			ctx, 'Mewtwo, gen9randombattle', null, {latestIp: connectionIp}, {ip: connectionIp}
		);
		return {result, popups: ctx.popups};
	}
	const one = challenge(ip);
	const two = challenge(ip);
	const three = challenge(ip);
	assert.strictEqual(one.result, 'sent:Mewtwo, gen9randombattle');
	assert.strictEqual(two.result, 'sent:Mewtwo, gen9randombattle');
	assert.strictEqual(three.result, false);
	assert.ok(three.popups[0].includes('Too many challenges'));
	assert.deepStrictEqual(calls, [
		'Mewtwo, gen9randombattle',
		'Mewtwo, gen9randombattle',
	]);
	for (let i = 0; i < 5; i++) {
		const local = challenge('');
		assert.strictEqual(local.result, 'sent:Mewtwo, gen9randombattle');
		assert.strictEqual(local.popups.length, 0);
	}

	const remote = {latestIp: ip, popups: [], popup(msg) { this.popups.push(msg); }};
	assert.strictEqual(config.namefilter('Mewtwo', remote), '');
	assert.strictEqual(config.namefilter('Mew Two', remote), '');
	assert.strictEqual(config.namefilter('Mewtwo2', remote), '');
	assert.strictEqual(config.namefilter('Aryaman Tepal', remote), '');
	assert.ok(remote.popups.every(msg => msg.includes('reserved')));
	assert.strictEqual(config.namefilter('PikachuFan', remote), 'PikachuFan');
	const localUser = {latestIp: '', popups: [], popup() { throw new Error('local names are not rejected'); }};
	assert.strictEqual(config.namefilter('Mewtwo', localUser), 'Mewtwo');

	const other = challenge('198.51.100.77');
	assert.strictEqual(other.result, 'sent:Mewtwo, gen9randombattle');

	const holder = {connected: false, registered: false, latestIp: '203.0.113.1', connections: []};
	const liveHolder = {connected: true, registered: false, latestIp: '203.0.113.1', connections: [{}]};
	const botHolder = {connected: false, registered: false, latestIp: '', connections: []};
	global.Users.users = new Map([
		['ashbot', holder],
		['livebot', liveHolder],
		['mewtwo', botHolder],
	]);
	const requester = {latestIp: '198.51.100.2', popups: [], popup(msg) { this.popups.push(msg); }};
	assert.strictEqual(config.namefilter('AshBot', requester), 'AshBot');
	assert.strictEqual(holder.latestIp, '198.51.100.2');
	assert.strictEqual(requester.popups.length, 0);
	assert.strictEqual(config.namefilter('LiveBot', requester), 'LiveBot');
	assert.strictEqual(liveHolder.latestIp, '203.0.113.1');
	assert.strictEqual(config.namefilter('Mewtwo', requester), '');
	assert.strictEqual(botHolder.latestIp, '');
	assert.ok(requester.popups.some(msg => msg.includes('reserved')));

	// A remote agent's login: /trn PokeChamp,0,arena:<proof>
	const remoteConnection = {challenge: 'c0ffee', ip: ip};
	const proof = loginProof(SECRET, 'c0ffee', 'pokechamp');
	const remoteUser = () => Object.assign(new FakeUser(), {id: 'pokechamp', latestIp: ip});
	renames.length = 0;

	let user = remoteUser();
	assert.strictEqual(await user.rename('PokeChamp', proof, false, remoteConnection), true);
	assert.deepStrictEqual(renames, [{name: 'PokeChamp', token: '', filtered: 'PokeChamp', proven: 'pokechamp'}]);
	assert.strictEqual(user.arenaProven, undefined); // only while the rename runs its synchronous part
	assert.deepStrictEqual(user.sent, []);
	assert.strictEqual(config.namefilter('PokeChamp', user), ''); // the proof was for that one login

	renames.length = 0;
	for (const [name, token, conn] of [
		['PokeChamp', loginProof('x'.repeat(32), 'c0ffee', 'pokechamp'), remoteConnection], // wrong secret
		['PokeChamp', proof, {challenge: 'other', ip: ip}], // recorded login on another connection
		['PokeChamp2', proof, remoteConnection], // proof for another name
		['Mewtwo', loginProof(SECRET, 'c0ffee', 'mewtwo'), remoteConnection], // a bot's name
		['Pikachu', loginProof(SECRET, 'c0ffee', 'pikachu'), remoteConnection], // not a remote agent
	]) {
		user = remoteUser();
		assert.strictEqual(await user.rename(name, token, false, conn), false, name);
		assert.ok(user.sent[0].startsWith(`|nametaken|${name}|`), name);
	}
	assert.deepStrictEqual(renames, []); // Showdown's own rename never ran for any of them

	user = remoteUser();
	await user.rename('PokeChamp', '', false, remoteConnection); // no secret at all
	assert.deepStrictEqual(renames, [{name: 'PokeChamp', token: '', filtered: '', proven: undefined}]);
	renames.length = 0;
	user = Object.assign(new FakeUser(), {latestIp: ''}); // the bots log in from this machine
	await user.rename('Mewtwo', '', false, {challenge: 'c0ffee', ip: ''});
	assert.deepStrictEqual(renames, [{name: 'Mewtwo', token: '', filtered: 'Mewtwo', proven: undefined}]);

	// A new login with the proof takes the name from an older live connection of the same agent
	let dropped = 0;
	const oldSession = {connected: true, registered: false, latestIp: '198.51.100.5', connections: [{}], disconnectAll() { dropped++; }};
	global.Users.users = new Map([['pokechamp', oldSession]]);
	await remoteUser().rename('PokeChamp', proof, false, remoteConnection);
	assert.strictEqual(dropped, 1);
	// ...but a wrong proof does not
	await remoteUser().rename('PokeChamp', 'arena:' + '0'.repeat(64), false, remoteConnection);
	assert.strictEqual(dropped, 1);

	fs.rmSync(resultsDir, {recursive: true, force: true});
}

async function main() {
	testIdsAndReserved();
	testReclaimAddress();
	testLocalIps();
	testEnvParsing();
	testArenaEnvMatchesDefaults();
	testLegitimateUseFits();
	testFloodIsStopped();
	testWindowExpires();
	testRemoteLoginProof();
	arenaEnvRemoteAgents();
	testRemoteResults();
	testPresence();
	testRemoteCommandsAndSweep();
	await testShowdownWiring();
	console.log('arena-guard checks passed');
}

main().catch(err => {
	console.error(err);
	process.exit(1);
});
