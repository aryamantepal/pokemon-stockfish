'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const guardLib = require(path.join(root, 'deploy/arena-guard'));
const {
	DEFAULT_LIMITS,
	DEFAULT_RESERVED,
	createGuard,
	isLocalIp,
	isReserved,
	limitsFromEnv,
	parseList,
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
	assert.strictEqual(toId('Search-Bot'), 'searchbot');
	assert.strictEqual(toId('searchbot２'), 'searchbot'); // fullwidth digit is not [0-9], so it folds away

	const names = new Set(['searchbot', 'aryamantepal']);
	assert.strictEqual(isReserved('SearchBot', names), true);
	assert.strictEqual(isReserved('Search Bot', names), true);
	assert.strictEqual(isReserved('SearchBot2', names), true);
	assert.strictEqual(isReserved('aryamantepal99', names), true);
	assert.strictEqual(isReserved('Aryaman Tepal', names), true);
	assert.strictEqual(isReserved('SearcherBot', names), false);
	assert.strictEqual(isReserved('notsearchbot', names), false);
	assert.strictEqual(isReserved('Pikachu', names), false);
	assert.strictEqual(isReserved('', names), false);
	assert.strictEqual(isReserved('123', names), false);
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

	const off = createGuard({
		ARENA_MAX_CONNECTIONS: '0',
		ARENA_MAX_NEW_CONNECTIONS: '2',
		ARENA_MAX_CHALLENGES: '0',
	});
	assert.strictEqual(off.claimConnection('1.1.1.1', 100).ok, true);
	assert.strictEqual(off.claimConnection('1.1.1.1', 100).ok, true);
	assert.strictEqual(off.claimConnection('1.1.1.1', 100).reason, 'rate');
	for (let i = 0; i < 100; i++) assert.strictEqual(off.allowChallenge('1.1.1.1'), true);

	const onlyBots = createGuard({ARENA_BOTS: 'SearchBot', ARENA_RESERVED_NAMES: ''});
	assert.deepStrictEqual([...onlyBots.reserved], ['searchbot']);
	assert.strictEqual(onlyBots.filterName('Aryaman', '203.0.113.5'), 'Aryaman');
	assert.strictEqual(onlyBots.filterName('SearchBot', '203.0.113.5'), '');
	assert.strictEqual(onlyBots.filterName('SearchBot', ''), 'SearchBot');
}

function testArenaEnvMatchesDefaults() {
	const env = parseArenaEnv(fs.readFileSync(path.join(root, 'deploy/arena.env'), 'utf8'));
	assert.deepStrictEqual(limitsFromEnv(env), DEFAULT_LIMITS);
	assert.deepStrictEqual(parseList(env.ARENA_RESERVED_NAMES).sort(), [...DEFAULT_RESERVED].sort());
	const guard = createGuard(env);
	for (const bot of ['randombot', 'maxpowerbot', 'heuristicbot', 'searchbot']) {
		assert.strictEqual(guard.reserved.has(bot), true, bot);
	}
	assert.strictEqual(guard.filterName('Aryaman Tepal', '198.51.100.8'), '');
	assert.strictEqual(guard.filterName('RandomBot', '198.51.100.8'), '');
	assert.strictEqual(guard.filterName('RandomBot', '127.0.0.1'), 'RandomBot');
	assert.strictEqual(guard.filterName('AshBot', '198.51.100.8'), 'AshBot');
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

function testShowdownWiring() {
	process.env.ARENA_BOTS = 'SearchBot';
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
	global.Users = {connections, socketConnect, socketDisconnect};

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
			ctx, 'SearchBot, gen9randombattle', null, {latestIp: connectionIp}, {ip: connectionIp}
		);
		return {result, popups: ctx.popups};
	}
	const one = challenge(ip);
	const two = challenge(ip);
	const three = challenge(ip);
	assert.strictEqual(one.result, 'sent:SearchBot, gen9randombattle');
	assert.strictEqual(two.result, 'sent:SearchBot, gen9randombattle');
	assert.strictEqual(three.result, false);
	assert.ok(three.popups[0].includes('Too many challenges'));
	assert.deepStrictEqual(calls, [
		'SearchBot, gen9randombattle',
		'SearchBot, gen9randombattle',
	]);
	for (let i = 0; i < 5; i++) {
		const local = challenge('');
		assert.strictEqual(local.result, 'sent:SearchBot, gen9randombattle');
		assert.strictEqual(local.popups.length, 0);
	}

	const remote = {latestIp: ip, popups: [], popup(msg) { this.popups.push(msg); }};
	assert.strictEqual(config.namefilter('SearchBot', remote), '');
	assert.strictEqual(config.namefilter('Search Bot', remote), '');
	assert.strictEqual(config.namefilter('SearchBot2', remote), '');
	assert.strictEqual(config.namefilter('Aryaman Tepal', remote), '');
	assert.ok(remote.popups.every(msg => msg.includes('reserved')));
	assert.strictEqual(config.namefilter('PikachuFan', remote), 'PikachuFan');
	const localUser = {latestIp: '', popups: [], popup() { throw new Error('local names are not rejected'); }};
	assert.strictEqual(config.namefilter('SearchBot', localUser), 'SearchBot');

	const other = challenge('198.51.100.77');
	assert.strictEqual(other.result, 'sent:SearchBot, gen9randombattle');
}

function main() {
	testIdsAndReserved();
	testLocalIps();
	testEnvParsing();
	testArenaEnvMatchesDefaults();
	testLegitimateUseFits();
	testFloodIsStopped();
	testWindowExpires();
	testShowdownWiring();
	console.log('arena-guard checks passed');
}

try {
	main();
} catch (err) {
	console.error(err);
	process.exit(1);
}
