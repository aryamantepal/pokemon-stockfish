'use strict';

// Challenger accounts: the store, the /arenaregister command, the guard's checks and the
// login wiring in deploy/showdown-config.js, without a Showdown server. The same flow
// against a real server is in tests/test_arena_accounts_server.py.

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const root = path.join(__dirname, '..');
const guardLib = require(path.join(root, 'deploy/arena-guard'));
const remoteLib = require(path.join(root, 'deploy/arena-remote'));
const accountsLib = require(path.join(root, 'deploy/arena-accounts'));
const {createGuard, limitsFromEnv, DEFAULT_LIMITS} = guardLib;
const {createAccounts, createCommands, hashToken, parseStore, TOKEN_PREFIX} = accountsLib;

function tmpDir() {
	return fs.mkdtempSync(path.join(os.tmpdir(), 'arena-accounts-'));
}

function testStore() {
	const dir = tmpDir();
	const file = path.join(dir, 'accounts.json');
	let now = Date.UTC(2026, 10, 26, 9, 0, 0);
	const accounts = createAccounts({file, now: () => now});
	assert.strictEqual(accounts.enabled, true);
	assert.strictEqual(accounts.has('Ash'), false); // no file yet

	const result = accounts.register('Ash Ketchum', 'human');
	assert.strictEqual(result.ok, true);
	assert.ok(/^[A-Za-z0-9_-]{43}$/.test(result.token), 'a 256-bit token in base64url');

	// Only a hash is stored, with the league and the time
	const text = fs.readFileSync(file, 'utf8');
	assert.ok(!text.includes(result.token), 'the token is not in the file');
	assert.deepStrictEqual(JSON.parse(text), {version: 1, accounts: {ashketchum: {
		name: 'Ash Ketchum', league: 'human', tokenHash: hashToken(result.token), created: '2026-11-26T09:00:00+00:00',
	}}});
	assert.strictEqual(fs.statSync(file).mode & 0o777, 0o600);
	assert.deepStrictEqual(fs.readdirSync(dir), ['accounts.json']); // the temporary file was renamed away

	// The token logs in as that name, however it is spelled, and nothing else does
	assert.strictEqual(accounts.verify('Ash Ketchum', TOKEN_PREFIX + result.token), true);
	assert.strictEqual(accounts.verify('ashketchum', TOKEN_PREFIX + result.token), true);
	assert.strictEqual(accounts.verify('Ash Ketchum', result.token), false); // needs the prefix
	assert.strictEqual(accounts.verify('Ash Ketchum', TOKEN_PREFIX + result.token + 'x'), false);
	assert.strictEqual(accounts.verify('Ash Ketchum', TOKEN_PREFIX + result.token.slice(1)), false);
	assert.strictEqual(accounts.verify('Ash Ketchum', TOKEN_PREFIX), false);
	assert.strictEqual(accounts.verify('Ash Ketchum', undefined), false);
	assert.strictEqual(accounts.verify('Misty', TOKEN_PREFIX + result.token), false);
	assert.strictEqual(accounts.leagueOf('ASH KETCHUM'), 'human');
	assert.strictEqual(accounts.leagueOf('Misty'), null);

	// A taken name, a bad league and a bad name are refused
	assert.deepStrictEqual(accounts.register('ashketchum', 'cpu'), {ok: false, reason: 'taken'});
	assert.deepStrictEqual(accounts.register('Misty', 'admin'), {ok: false, reason: 'league'});
	assert.deepStrictEqual(accounts.register('Misty', 'Human'), {ok: false, reason: 'league'}); // callers pass ids
	assert.deepStrictEqual(accounts.register('!!!', 'cpu'), {ok: false, reason: 'name'});
	assert.deepStrictEqual(accounts.register('A'.repeat(19), 'cpu'), {ok: false, reason: 'name'});
	assert.strictEqual(accounts.register('A'.repeat(18), 'cpu').ok, true);

	// Another process (python -m arena.accounts delete) rewrote the file: the server sees it
	const other = createAccounts({file});
	assert.strictEqual(other.has('Ash Ketchum'), true); // a second reader loads what is on disk
	fs.writeFileSync(file, JSON.stringify({version: 1, accounts: {}}) + '\n');
	assert.strictEqual(accounts.has('Ash Ketchum'), false);
	assert.strictEqual(accounts.verify('Ash Ketchum', TOKEN_PREFIX + result.token), false);
	assert.strictEqual(accounts.register('Ash Ketchum', 'cpu').ok, true); // the name is free again
	assert.strictEqual(accounts.leagueOf('Ash Ketchum'), 'cpu');

	// A broken or unknown file is an empty store, and a bad row is skipped
	fs.writeFileSync(file, '{not json');
	assert.strictEqual(accounts.has('Ash Ketchum'), false);
	assert.strictEqual(parseStore('[]').size, 0);
	assert.strictEqual(parseStore(JSON.stringify({version: 2, accounts: {ash: {}}})).size, 0);
	const good = {name: 'Ada', league: 'llm', tokenHash: 'a'.repeat(64), created: ''};
	const parsed = parseStore(JSON.stringify({version: 1, accounts: {
		ada: good,
		BadId: good,
		nolg: Object.assign({}, good, {league: 'x'}),
		nohash: Object.assign({}, good, {tokenHash: 'abc'}),
		nul: null,
	}}));
	assert.deepStrictEqual([...parsed.keys()], ['ada']);

	// The cap, and a file that cannot be written
	const capped = createAccounts({file: path.join(dir, 'capped.json'), maxAccounts: 2});
	assert.strictEqual(capped.register('One', 'cpu').ok, true);
	assert.strictEqual(capped.register('Two', 'cpu').ok, true);
	assert.deepStrictEqual(capped.register('Three', 'cpu'), {ok: false, reason: 'full'});
	const unwritable = createAccounts({file: path.join(dir, 'missing', 'accounts.json')});
	const failed = unwritable.register('Ada', 'cpu');
	assert.strictEqual(failed.reason, 'write');
	assert.strictEqual(unwritable.has('Ada'), false); // a failed save is not kept in memory

	// No file configured: accounts are off and no name is taken
	const off = createAccounts({file: ''});
	assert.strictEqual(off.enabled, false);
	assert.deepStrictEqual(off.register('Ada', 'cpu'), {ok: false, reason: 'off'});
	assert.strictEqual(off.has('Ada'), false);
	fs.rmSync(dir, {recursive: true, force: true});
}

function testGuard() {
	const dir = tmpDir();
	const file = path.join(dir, 'accounts.json');
	const accounts = createAccounts({file});
	let now = 1_000_000;
	const env = {ARENA_BOTS: 'Mewtwo', ARENA_RESERVED_NAMES: 'aryamantepal', ARENA_MAX_REGISTRATIONS: '2', ARENA_REGISTRATION_WINDOW_SEC: '60'};
	const guard = createGuard(env, () => now, accounts);
	const remoteIp = '203.0.113.20';

	assert.strictEqual(guard.nameStatus('Ada', remoteIp, false, false), '');
	accounts.register('Ada', 'cpu');
	assert.strictEqual(guard.nameStatus('Ada', remoteIp, false, false), 'registered');
	assert.strictEqual(guard.nameStatus('A d a', remoteIp, false, false), 'registered');
	assert.strictEqual(guard.nameStatus('Ada', remoteIp, true, false), ''); // a verified token
	assert.strictEqual(guard.nameStatus('Ada', remoteIp, false, true), ''); // the user already holds the name
	assert.strictEqual(guard.nameStatus('Ada', '', false, false), ''); // this machine, like the bots
	assert.strictEqual(guard.nameStatus('Ada2', remoteIp, false, false), ''); // only the exact name is taken
	assert.strictEqual(guard.filterName('Ada', remoteIp), 'Ada'); // the old check still only knows reserved names

	// Reserved names stay reserved, and holding one does not open it
	assert.strictEqual(guard.nameStatus('Mewtwo', remoteIp, false, false), 'reserved');
	assert.strictEqual(guard.nameStatus('Mewtwo', remoteIp, false, true), 'reserved');
	assert.strictEqual(guard.nameStatus('Aryaman Tepal', remoteIp, false, true), 'reserved');
	assert.strictEqual(guard.nameStatus('Mewtwo', '', false, false), '');

	// An account made before a name was reserved never logs in
	const old = {version: 1, accounts: {mewtwo: {name: 'Mewtwo', league: 'cpu', tokenHash: hashToken('abc'), created: ''}}};
	fs.writeFileSync(file, JSON.stringify(old));
	assert.strictEqual(accounts.has('Mewtwo'), true);
	assert.strictEqual(guard.verifyAccount('Mewtwo', TOKEN_PREFIX + 'abc'), false);
	assert.strictEqual(createAccounts({file}).verify('Mewtwo', TOKEN_PREFIX + 'abc'), true); // the store alone would accept it
	// With no accounts at all, nothing is registered and nothing verifies
	const bare = createGuard(env, () => now);
	assert.strictEqual(bare.isRegistered('Ada'), false);
	assert.strictEqual(bare.verifyAccount('Ada', TOKEN_PREFIX + 'abc'), false);
	assert.strictEqual(bare.nameStatus('Ada', remoteIp, false, false), '');

	// Registrations per IP, per window; this machine is exempt
	assert.strictEqual(guard.allowRegistration(remoteIp), true);
	assert.strictEqual(guard.allowRegistration(remoteIp), true);
	assert.strictEqual(guard.allowRegistration(remoteIp), false);
	assert.strictEqual(guard.allowRegistration('203.0.113.21'), true);
	for (let i = 0; i < 20; i++) assert.strictEqual(guard.allowRegistration(''), true);
	now += 61 * 1000;
	assert.strictEqual(guard.allowRegistration(remoteIp), true);

	assert.strictEqual(DEFAULT_LIMITS.maxRegistrations, 5);
	assert.strictEqual(DEFAULT_LIMITS.registrationWindowMs, 24 * 3600 * 1000);
	assert.strictEqual(limitsFromEnv({ARENA_MAX_REGISTRATIONS: '0'}).maxRegistrations, 0);
	assert.strictEqual(limitsFromEnv({ARENA_MAX_REGISTRATIONS: 'many'}).maxRegistrations, 5);
	assert.strictEqual(limitsFromEnv({ARENA_REGISTRATION_WINDOW_SEC: '3600'}).registrationWindowMs, 3600 * 1000);
	fs.rmSync(dir, {recursive: true, force: true});
}

function fakeReply() {
	return {
		errors: [],
		popups: [],
		errorReply(message) { this.errors.push(message); return false; },
		popupReply(message) { this.popups.push(message); },
	};
}

function testCommand() {
	const dir = tmpDir();
	const file = path.join(dir, 'accounts.json');
	const accounts = createAccounts({file});
	const guard = createGuard({ARENA_BOTS: 'Mewtwo', ARENA_MAX_REGISTRATIONS: '3', ARENA_RESERVED_NAMES: 'aryamantepal'}, undefined, accounts);
	const logged = [];
	const command = createCommands({accounts, guard, log: m => logged.push(m)}).arenaregister;
	const ip = '203.0.113.30';
	const user = (name, extra) => Object.assign({id: guardLib.toId(name), name, named: true, latestIp: ip}, extra);
	const connection = {ip};

	let reply = fakeReply();
	command.call(reply, ' LLM ', null, user('Rook Bot'), connection);
	assert.deepStrictEqual(reply.errors, []);
	assert.strictEqual(reply.popups.length, 1);
	const token = accounts.accounts.get('rookbot') && /\n([A-Za-z0-9_-]{43})\n/.exec(reply.popups[0])[1];
	assert.ok(token, 'the popup shows the token');
	assert.ok(reply.popups[0].includes('Registered Rook Bot as LLM League.'));
	assert.ok(reply.popups[0].includes(`/trn Rook Bot,0,arenatoken:${token}`));
	assert.strictEqual(accounts.leagueOf('rookbot'), 'llm');
	assert.strictEqual(accounts.verify('rookbot', TOKEN_PREFIX + token), true);
	assert.ok(logged.some(m => m.includes('registered rookbot as llm')));
	assert.ok(!logged.some(m => m.includes(token)), 'the token is not logged');
	assert.ok(!fs.readFileSync(file, 'utf8').includes(token));

	const attempts = [
		['human', user('Guest 1', {named: false}), 'Choose a name first'],
		['', user('Ada'), '/arenaregister human'],
		['wizard', user('Ada'), '/arenaregister human'],
		['cpu', user('Mewtwo'), 'reserved'],
		['cpu', user('Mewtwo7'), 'reserved'],
		['cpu', user('Aryaman Tepal'), 'reserved'],
		['cpu', user('Rook Bot'), 'already registered'],
	];
	for (const [target, who, expected] of attempts) {
		reply = fakeReply();
		command.call(reply, target, null, who, connection);
		assert.strictEqual(reply.popups.length, 0, `${target} ${who.name}`);
		assert.ok(reply.errors[0] && reply.errors[0].includes(expected), `${target} ${who.name}: ${reply.errors}`);
	}
	assert.strictEqual(accounts.accounts.size, 1);

	// The IP limit counts attempts that made an account, not typos. This one has 2 left of 3.
	for (const name of ['Ada', 'Bea']) {
		reply = fakeReply();
		command.call(reply, 'cpu', null, user(name), connection);
		assert.deepStrictEqual(reply.errors, [], name);
	}
	reply = fakeReply();
	command.call(reply, 'cpu', null, user('Cy'), connection);
	assert.ok(reply.errors[0].includes('Too many registrations'));
	assert.strictEqual(accounts.has('Cy'), false);
	// A different IP is fine; the server's own address is exempt
	reply = fakeReply();
	command.call(reply, 'human', null, user('Cy', {latestIp: '203.0.113.31'}), {ip: '203.0.113.31'});
	assert.deepStrictEqual(reply.errors, []);

	// A file that cannot be written says so, logs the cause and keeps no account
	const broken = createAccounts({file: path.join(dir, 'missing', 'accounts.json')});
	const brokenCommand = createCommands({accounts: broken, guard: createGuard({}, undefined, broken), log: m => logged.push(m)}).arenaregister;
	reply = fakeReply();
	brokenCommand.call(reply, 'cpu', null, user('Dee'), connection);
	assert.ok(reply.errors[0].includes('could not be saved'));
	assert.ok(logged.some(m => m.includes('could not save')));
	assert.strictEqual(broken.has('Dee'), false);

	// Accounts off
	const off = createAccounts({file: ''});
	const offCommand = createCommands({accounts: off, guard: createGuard({}, undefined, off), log() {}}).arenaregister;
	reply = fakeReply();
	offCommand.call(reply, 'cpu', null, user('Eve'), connection);
	assert.ok(reply.errors[0].includes('not turned on'));
	fs.rmSync(dir, {recursive: true, force: true});
}

function testRemoteResultsCarryTheLeague() {
	const dir = tmpDir();
	const accounts = createAccounts({file: path.join(dir, 'accounts.json')});
	accounts.register('Ash', 'llm');
	const env = {ARENA_REMOTE_AGENTS: 'PokeChamp', ARENA_SECRET_POKECHAMP: 'x'.repeat(32)};
	const guard = createGuard(env, undefined, accounts);
	const battle = {
		roomid: 'battle-gen9randombattlelongtimer-12', format: 'gen9randombattlelongtimer', turn: 9,
		players: [{id: 'ash', name: 'Ash'}, {id: 'pokechamp', name: 'PokeChamp'}],
	};
	const results = path.join(dir, 'results');
	fs.mkdirSync(results);
	const ctx = {guard, env, resultsDir: results, accounts, now: () => Date.UTC(2026, 10, 26), log() {}, fs};
	remoteLib.recordBattle(battle, 'ash', ctx);
	const record = JSON.parse(fs.readFileSync(path.join(results, 'PokeChampLong.jsonl'), 'utf8'));
	assert.strictEqual(record.opponent, 'Ash');
	assert.strictEqual(record.league, 'llm');

	// A challenger with no account has no league, and neither does a context with no accounts
	remoteLib.recordBattle(Object.assign({}, battle, {players: [{id: 'red', name: 'Red'}, {id: 'pokechamp', name: 'PokeChamp'}]}), 'red', ctx);
	remoteLib.recordBattle(battle, 'ash', Object.assign({}, ctx, {accounts: undefined}));
	const lines = fs.readFileSync(path.join(results, 'PokeChampLong.jsonl'), 'utf8').trim().split('\n').map(JSON.parse);
	assert.deepStrictEqual(lines.map(line => line.league), ['llm', undefined, undefined]);
	fs.rmSync(dir, {recursive: true, force: true});
}

// The config as Showdown loads it, with a fake Users and Chat: registering, then logging in.
async function testLoginWiring() {
	const dir = tmpDir();
	const file = path.join(dir, 'accounts.json');
	Object.assign(process.env, {
		ARENA_BOTS: 'Mewtwo',
		ARENA_REMOTE_AGENTS: '',
		ARENA_RESERVED_NAMES: 'aryamantepal',
		ARENA_RESULTS_DIR: dir,
		ARENA_ACCOUNTS_FILE: file,
		ARENA_MAX_REGISTRATIONS: '10',
		ARENA_MAX_CONNECTIONS: '0',
		ARENA_MAX_NEW_CONNECTIONS: '0',
		ARENA_MAX_CHALLENGES: '0',
	});
	const configPath = path.join(root, 'deploy/showdown-config.js');
	delete require.cache[configPath];
	const config = require(configPath);

	const renames = [];
	class FakeUser {
		constructor(props) {
			Object.assign(this, {id: '', name: '', named: false, latestIp: '203.0.113.40', sent: [], popups: []}, props);
		}
		send(message) { this.sent.push(message); }
		popup(message) { this.popups.push(message); }
		async rename(name, token, newlyRegistered, connection) {
			// Showdown runs the namefilter in its synchronous part
			const filtered = config.namefilter(name, this);
			renames.push({name, token, filtered, proven: this.arenaProven});
			if (!filtered) return false;
			this.id = guardLib.toId(filtered);
			this.name = filtered;
			this.named = true;
			Users.users.set(this.id, this);
			return true;
		}
	}
	global.Users = {users: new Map(), User: FakeUser, connections: new Map(), socketConnect() {}, get: id => Users.users.get(id)};
	global.Chat = {loadPlugins() { this.commands = {challenge() {}}; }};
	config.startuphook();

	// Registering: a user logged in under a free name sends /arenaregister
	const ip = '203.0.113.40';
	const connection = {ip, challenge: 'c0ffee'};
	const login = (name, token) => {
		const user = new FakeUser({latestIp: ip});
		return Promise.resolve(user.rename(name, token, false, connection)).then(result => ({user, result}));
	};
	let {user: ash, result} = await login('Ash', '');
	assert.strictEqual(result, true); // free until registered
	const reply = fakeReply();
	config.commands.arenaregister.call(reply, 'human', null, ash, connection);
	assert.deepStrictEqual(reply.errors, []);
	const token = /\n([A-Za-z0-9_-]{43})\n/.exec(reply.popups[0])[1];
	const loginToken = TOKEN_PREFIX + token;

	// The holder can change the spelling of its own name without the token
	renames.length = 0;
	assert.strictEqual(await ash.rename('ASH', '', false, connection), true);
	assert.strictEqual(renames[0].filtered, 'ASH');

	// Anyone else logging in as the name needs the token, whether or not Ash is still connected
	for (const holderState of ['live', 'gone']) {
		Users.users.set('ash', holderState === 'live' ?
			{id: 'ash', connected: true, latestIp: ip, connections: [{}], disconnectAll() { this.dropped = (this.dropped || 0) + 1; }} :
			{id: 'ash', connected: false, latestIp: ip, connections: []});
		renames.length = 0;
		const {user: intruder, result: intruded} = await login('Ash', '');
		assert.strictEqual(intruded, false, holderState);
		assert.deepStrictEqual(renames, [{name: 'Ash', token: '', filtered: '', proven: undefined}]);
		assert.ok(intruder.popups[0].includes('is registered'), intruder.popups[0]);
		assert.ok(intruder.popups[0].includes('arenatoken:<your token>'));
		assert.ok(!intruder.popups[0].includes(token));
	}

	// The token logs in, and the older live connection of the same account is dropped
	let dropped = 0;
	Users.users.set('ash', {id: 'ash', connected: true, latestIp: '198.51.100.9', connections: [{}], disconnectAll() { dropped++; }});
	renames.length = 0;
	const {user: back, result: ok} = await login('Ash', loginToken);
	assert.strictEqual(ok, true);
	assert.deepStrictEqual(renames, [{name: 'Ash', token: '', filtered: 'Ash', proven: 'ash'}]);
	assert.strictEqual(back.arenaProven, undefined);
	assert.strictEqual(dropped, 1);
	assert.deepStrictEqual(back.sent, []);
	assert.strictEqual(config.namefilter('Ash', new FakeUser({latestIp: ip})), ''); // the token was for that one login
	// A disconnected holder from another address does not block the token login
	const stale = {id: 'ash', connected: false, registered: false, latestIp: '198.51.100.9', connections: []};
	Users.users.set('ash', stale);
	assert.strictEqual((await login('Ash', loginToken)).result, true);
	assert.strictEqual(stale.latestIp, ip); // the merge step Showdown needs: arena-guard released the name

	// A wrong token, a token for another name, a name with no account, and the token of a reserved name
	const refused = [
		['Ash', TOKEN_PREFIX + token.slice(1) + 'A'],
		['Ash', TOKEN_PREFIX],
		['Misty', loginToken],
		['Ash2', loginToken],
		['Mewtwo', loginToken],
		['Aryaman Tepal', loginToken],
	];
	renames.length = 0;
	for (const [name, bad] of refused) {
		const {user: failed, result: no} = await login(name, bad);
		assert.strictEqual(no, false, name);
		assert.ok(failed.sent[0].startsWith(`|nametaken|${name}|No account matches`), failed.sent[0]);
		assert.ok(!failed.sent[0].includes(token));
	}
	assert.deepStrictEqual(renames, []); // Showdown's own rename never ran

	// Reserved and remote-agent logins are untouched: no account token opens a bot's name
	assert.strictEqual(config.namefilter('Mewtwo', new FakeUser({latestIp: ip})), '');
	assert.strictEqual(config.namefilter('Mewtwo', new FakeUser({latestIp: ''})), 'Mewtwo');
	assert.strictEqual(config.namefilter('Pikachu', new FakeUser({latestIp: ip})), 'Pikachu');

	// What a deletion by the maintainer does: the name is free again, with no restart
	fs.writeFileSync(file, JSON.stringify({version: 1, accounts: {}}) + '\n');
	Users.users.clear();
	assert.strictEqual((await login('Ash', '')).result, true);
	assert.strictEqual((await login('Ash', loginToken)).result, false);
	fs.rmSync(dir, {recursive: true, force: true});
}

async function main() {
	testStore();
	testGuard();
	testCommand();
	testRemoteResultsCarryTheLeague();
	await testLoginWiring();
	console.log('arena-accounts checks passed');
}

main().catch(err => {
	console.error(err);
	process.exit(1);
});
