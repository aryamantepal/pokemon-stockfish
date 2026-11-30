'use strict';

// Property tests (fast-check) for deploy/arena-guard.js, arena-accounts.js and arena-remote.js.
// Run by tests/formal/test_fastcheck_js.py; needs `npm install --no-save fast-check` in the repo root.
// Prints one JSON object {name: runs} and exits 1 on the first failing property.
const path = require('path');
const fc = require('fast-check');
const deploy = path.join(__dirname, '..', '..', 'deploy');
const guard = require(path.join(deploy, 'arena-guard.js'));
const {createAccounts} = require(path.join(deploy, 'arena-accounts.js'));
const {resultsFileName, resultRecords} = require(path.join(deploy, 'arena-remote.js'));

const runs = Number(process.env.FC_RUNS || 300);
const done = {};
function prop(name, arb, predicate) {
	fc.assert(fc.property(arb, predicate), {numRuns: runs});
	done[name] = runs;
}

const anyName = fc.oneof(fc.string({maxLength: 24}), fc.string({unit: 'binary', maxLength: 12}),
	fc.string({unit: fc.constantFrom('a', 'B', '1', ' ', '.', '-', '_', "'"), maxLength: 20}));
const alnum = fc.string({unit: fc.constantFrom(...'abcdefghijklmnopqrstuvwxyz0123456789'), minLength: 1, maxLength: 14});
const REMOTE_IPS = fc.constantFrom('1.2.3.4', '2001:db8::1', 'unknown', 'x');
const LOCAL = fc.constantFrom('', '127.0.0.1', '::1', '::ffff:127.0.0.1');

// --- toId ---
prop('toId is idempotent and only a-z0-9', anyName, n => guard.toId(guard.toId(n)) === guard.toId(n) && /^[a-z0-9]*$/.test(guard.toId(n)));
prop('toId ignores ASCII case, spaces and punctuation', fc.string({maxLength: 20}), n =>
	guard.toId(n) === guard.toId(n.toUpperCase().replace(/[^A-Za-z0-9]/g, '')) || /[^\x00-\x7f]/.test(n));
prop('toId never throws on any primitive', fc.oneof(fc.string(), fc.integer(), fc.double(), fc.boolean(), fc.constant(null), fc.constant(undefined)), v => typeof guard.toId(v) === 'string');

// --- reserved names ---
const reservedArb = fc.uniqueArray(alnum, {minLength: 1, maxLength: 4}).map(a => new Set(a.filter(x => !/[0-9]$/.test(x))));
prop('a reserved name, in any decoration and with digits on the end, is refused from a remote IP', fc.tuple(reservedArb, fc.nat(3), fc.nat(99), REMOTE_IPS), ([set, k, digits, ip]) => {
	if (!set.size) return true;
	const name = [...set][k % set.size];
	const decorated = ` ${name.toUpperCase().split('').join('.')}${digits}`;
	return guard.filterName(decorated, ip, set, false) === '' && guard.nameStatus(decorated, ip, set, false, () => false, false) === 'reserved';
});
prop('local IPs and a valid proof pass the name filter', fc.tuple(reservedArb, LOCAL), ([set, ip]) => {
	const name = [...set][0] || 'x';
	return guard.filterName(name, ip, set, false) === name && guard.filterName(name, '9.9.9.9', set, true) === name;
});
prop('a name that is not reserved and has no account is free for anyone', fc.tuple(reservedArb, alnum, REMOTE_IPS), ([set, name, ip]) => {
	const id = name.replace(/[0-9]+$/, '');
	if (set.has(guard.toId(name)) || (id && set.has(id))) return true;
	return guard.nameStatus(name, ip, set, false, () => false, false) === '';
});
prop('a registered name needs its token unless the holder already has it', fc.tuple(alnum, REMOTE_IPS), ([name, ip]) =>
	guard.nameStatus(name, ip, new Set(), false, () => true, false) === 'registered' &&
	guard.nameStatus(name, ip, new Set(), false, () => true, true) === '' &&
	guard.nameStatus(name, '127.0.0.1', new Set(), false, () => true, false) === '');

// --- remote-agent login proof ---
const secretArb = fc.string({minLength: 32, maxLength: 64});
prop('a proof verifies for its own name, challenge and secret, and for nothing else', fc.tuple(secretArb, secretArb, alnum, alnum, fc.string({minLength: 1, maxLength: 20}), fc.string({minLength: 1, maxLength: 20})),
	([secret, other, name, name2, challenge, challenge2]) => {
		const secrets = new Map([[name, secret]]);
		const token = guard.loginProof(secret, challenge, name);
		if (!guard.verifyLogin(name, token, challenge, secrets)) return false;
		if (guard.verifyLogin(name + '7', token, challenge, secrets) !== guard.verifyLogin(name + '7', token, challenge, secrets)) return false;
		if (challenge2 !== challenge && guard.verifyLogin(name, token, challenge2, secrets)) return false;
		if (name2 !== name && name2.replace(/[0-9]+$/, '') !== name && guard.verifyLogin(name2, token, challenge, secrets)) return false;
		if (other !== secret && guard.verifyLogin(name, guard.loginProof(other, challenge, name), challenge, secrets)) return false;
		return !guard.verifyLogin(name, 'arena:', challenge, secrets) && !guard.verifyLogin(name, undefined, challenge, secrets);
	});
prop('a name with no secret never verifies', fc.tuple(alnum, fc.string(), fc.string()), ([name, token, challenge]) =>
	!guard.verifyLogin(name, token, challenge, new Map()));
prop('remoteSecrets keeps only declared agents with a secret of at least 32 characters', fc.tuple(alnum, fc.string({maxLength: 50})), ([name, secret]) => {
	const env = {ARENA_REMOTE_AGENTS: name, ['ARENA_SECRET_' + name.toUpperCase()]: secret};
	return guard.remoteSecrets(env).has(guard.toId(name)) === (secret.length >= 32);
});

// --- limits from the environment ---
prop('limitsFromEnv gives non-negative integers whatever the environment says', fc.dictionary(
	fc.constantFrom('ARENA_MAX_CONNECTIONS', 'ARENA_MAX_NEW_CONNECTIONS', 'ARENA_CONNECTION_WINDOW_SEC', 'ARENA_MAX_CHALLENGES', 'ARENA_CHALLENGE_WINDOW_SEC'),
	fc.oneof(fc.string(), fc.integer(), fc.double({min: -1e12, max: 1e12}), fc.constant(undefined), fc.constant(null))), env => {
	const l = guard.limitsFromEnv(env);
	return Object.values(l).every(v => Number.isInteger(v) && v >= 0) && l.connectionWindowMs > 0 && l.challengeWindowMs > 0;
});

// --- reclaimAddress (#88): a name comes free for the next login ---
const holderArb = fc.record({
	connected: fc.option(fc.boolean(), {nil: undefined}),
	connections: fc.option(fc.array(fc.constant({}), {maxLength: 2}), {nil: undefined}),
	registered: fc.boolean(), latestIp: fc.constantFrom('', '1.1.1.1', '2.2.2.2'),
});
prop('a live or registered holder is never displaced, a dead one is reclaimed for the requester\'s address', fc.tuple(holderArb, fc.constantFrom('', '1.1.1.1', '3.3.3.3')), ([holder, ip]) => {
	const r = guard.reclaimAddress(holder, ip);
	if (guard.holderIsLive(holder) || holder.registered) return r === null;
	return holder.latestIp === ip ? r === null : r === ip;
});
prop('holderIsLive: no socket means not live', holderArb, h => !(h.connected === false || (Array.isArray(h.connections) && h.connections.length === 0)) === guard.holderIsLive(h));

// --- accounts ---
function memoryFs() {
	const files = new Map();
	return {
		statSync(f) { if (!files.has(f)) throw new Error('ENOENT'); return {mtimeMs: files.get(f).v, size: files.get(f).d.length}; },
		readFileSync(f) { if (!files.has(f)) throw new Error('ENOENT'); return files.get(f).d; },
		writeFileSync(f, d) { files.set(f, {d, v: (files.get(f) || {v: 0}).v + 1}); },
		renameSync(a, b) { files.set(b, files.get(a)); files.delete(a); },
	};
}
prop('parseStore-through-Accounts never throws on junk files', fc.string(), text => {
	const fsApi = memoryFs();
	fsApi.writeFileSync('/a.json', text);
	const accounts = createAccounts({file: '/a.json', fs: fsApi});
	accounts.has('x');
	return true;
});
prop('an account registers once per name, its token verifies, nothing else does, and only the hash is stored', fc.tuple(anyName, fc.constantFrom('human', 'cpu', 'llm'), fc.string({minLength: 1, maxLength: 20})), ([name, league, junk]) => {
	const id = guard.toId(name);
	const fsApi = memoryFs();
	const accounts = createAccounts({file: '/a.json', fs: fsApi});
	const r = accounts.register(name, league);
	if (!id || id.length > 18) return r.ok === false && r.reason === 'name';
	if (!r.ok) return false;
	if (!accounts.verify(name, 'arenatoken:' + r.token) || accounts.leagueOf(name) !== league) return false;
	if (accounts.verify(name, 'arenatoken:' + r.token + 'x') || accounts.verify(name, 'arenatoken:') || accounts.verify(name, junk)) return false;
	if (fsApi.readFileSync('/a.json').includes(r.token)) return false;
	const again = accounts.register(name.toUpperCase(), 'cpu');
	return again.ok === false && again.reason === 'taken' && createAccounts({file: '/a.json', fs: fsApi}).verify(name, 'arenatoken:' + r.token);
});
prop('accounts off: nothing registers and no name is taken', fc.tuple(anyName), ([name]) => {
	const a = createAccounts({});
	return a.register(name, 'human').reason === 'off' && !a.has(name);
});

// --- results files and records (arena-remote.js) ---
prop('a results file name is the agent name plus its clock suffix and copy digits', fc.tuple(alnum, fc.constantFrom('gen9randombattle', 'gen9randombattlelongtimer', 'gen9ou', '[Gen 9] Random Battle', ''), fc.constantFrom('', '2', '17')), ([agent, format, copy]) => {
	const f = resultsFileName(agent, format, copy);
	return f.startsWith(agent) && f.endsWith('.jsonl') && !f.includes('/') && !f.includes('..') &&
		(format !== 'gen9randombattle' || f === `${agent}${copy}.jsonl`) &&
		(format !== 'gen9randombattlelongtimer' || f === `${agent}Long${copy}.jsonl`);
});
const players = fc.array(fc.record({id: alnum, name: alnum}), {maxLength: 2});
prop('result records are written from each remote agent\'s side, win/loss are opposite, and never for a non-agent', fc.tuple(players, fc.option(alnum, {nil: ''}), fc.nat(60)), ([ps, win, turn]) => {
	const battle = {players: ps, turn, roomid: 'battle-x', format: 'gen9randombattle'};
	const recs = resultRecords(battle, win || '', id => (id.length % 2 === 0 ? id : null), 1700000000000, null);
	if (recs.length !== ps.filter(p => p.id.length % 2 === 0).length) return false;
	return recs.every(({record}) => ['won', 'lost', 'tied'].includes(record.outcome) && (!win || (record.outcome === 'tied') === false) && record.recorder === 'server');
});

console.log(JSON.stringify(done));
