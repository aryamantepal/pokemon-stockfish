'use strict';

// Per-IP connection and challenge limits, and the reserved-name list, for the
// hosted Arena. Showdown is started with --no-security, which turns off its own
// throttles, so this is what actually enforces them. deploy/showdown-config.js
// wires these functions into the server; the decisions are pure so tests can
// run them without a server. See deploy/README.md.

const crypto = require('crypto');

// Same folding Showdown uses for userids: case, spaces and punctuation drop out,
// so "Aryaman Tepal" and "aryamantepal" are one name.
function toId(name) {
	return String(name || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
}

// Owner's name and the lookalikes people squat, plus the bot usernames from
// before the Pokémon rename. Digits stuck on the end of any reserved name
// (aryamantepal2, Mewtwo2, SearchBot2) are reserved too; see isReserved.
const DEFAULT_RESERVED = Object.freeze([
	'aryamantepal',
	'aryamantepall',
	'aryaman',
	'aryamant',
	'aryamantepalbot',
	'aryamantepalagent',
	'randombot',
	'maxpowerbot',
	'heuristicbot',
	'searchbot',
]);

// A browser and one agent on the same IP, playing back to back, fit in these.
// A battle every 20 seconds from each of them is 60 challenges per 10 minutes;
// real battles are slower. 0 on a count means that check is off.
const DEFAULT_LIMITS = Object.freeze({
	maxConnections: 12,
	maxNewConnections: 60,
	connectionWindowMs: 600 * 1000,
	maxChallenges: 90,
	challengeWindowMs: 600 * 1000,
	// New accounts (/arenaregister) per IP per day. A person registers once, and an
	// agent's author may register a few names.
	maxRegistrations: 5,
	registrationWindowMs: 24 * 3600 * 1000,
});

// Direct connections from this machine. Showdown's proxy handling turns a
// localhost connection with no X-Forwarded-For (our bots) into ''.
const LOCAL_IPS = new Set(['', '127.0.0.1', '::1', '::ffff:127.0.0.1']);

function isLocalIp(ip) {
	return typeof ip === 'string' && LOCAL_IPS.has(ip);
}

function parseList(value) {
	return String(value || '').split(/\s+/).map(toId).filter(Boolean);
}

function readCount(value, fallback) {
	if (value === undefined || value === null || value === '') return fallback;
	const n = Number(value);
	if (!Number.isFinite(n) || n < 0) return fallback;
	return Math.floor(n);
}

function readWindowMs(value, fallbackMs) {
	if (value === undefined || value === null || value === '') return fallbackMs;
	const n = Number(value);
	if (!Number.isFinite(n) || n < 1) return fallbackMs; // under a second would floor to a 0 ms window, which limits nothing
	return Math.floor(n) * 1000;
}

function limitsFromEnv(env) {
	const source = env || {};
	return {
		maxConnections: readCount(source.ARENA_MAX_CONNECTIONS, DEFAULT_LIMITS.maxConnections),
		maxNewConnections: readCount(source.ARENA_MAX_NEW_CONNECTIONS, DEFAULT_LIMITS.maxNewConnections),
		connectionWindowMs: readWindowMs(source.ARENA_CONNECTION_WINDOW_SEC, DEFAULT_LIMITS.connectionWindowMs),
		maxChallenges: readCount(source.ARENA_MAX_CHALLENGES, DEFAULT_LIMITS.maxChallenges),
		challengeWindowMs: readWindowMs(source.ARENA_CHALLENGE_WINDOW_SEC, DEFAULT_LIMITS.challengeWindowMs),
		maxRegistrations: readCount(source.ARENA_MAX_REGISTRATIONS, DEFAULT_LIMITS.maxRegistrations),
		registrationWindowMs: readWindowMs(source.ARENA_REGISTRATION_WINDOW_SEC, DEFAULT_LIMITS.registrationWindowMs),
	};
}

// Hosted agents that run on another machine (PokeChamp on the maintainer's Mac).
// ARENA_REMOTE_AGENTS lists their names; each one's shared secret is in
// ARENA_SECRET_<NAME> (deploy/README.md, "Hosting a remote agent"). A name with no
// secret set is reserved and nobody can log in as it, not even the agent.
const SECRET_PREFIX = 'ARENA_SECRET_';
const MIN_SECRET_LENGTH = 32;
const PROOF_PREFIX = 'arena:';

function remoteNames(env) {
	return new Set(parseList((env || {}).ARENA_REMOTE_AGENTS));
}

// Map of userid -> secret, for declared remote agents whose secret is long enough.
function remoteSecrets(env) {
	const source = env || {};
	const secrets = new Map();
	for (const id of remoteNames(source)) {
		const secret = source[SECRET_PREFIX + id.toUpperCase()];
		if (typeof secret === 'string' && secret.length >= MIN_SECRET_LENGTH) secrets.set(id, secret);
	}
	return secrets;
}

// What the agent sends in /trn. It is bound to this connection's challstr and to the
// name, so a recorded login is useless on another connection and the secret itself
// never crosses the wire. arena/remote.py computes the same value.
function loginProof(secret, challenge, userid) {
	return PROOF_PREFIX + crypto.createHmac('sha256', secret)
		.update(`arena-login:${challenge}:${userid}`).digest('hex');
}

function isProofToken(token) {
	return typeof token === 'string' && token.startsWith(PROOF_PREFIX);
}

// The remote agent a name belongs to: its own id, or the id with digits stripped,
// the same reading isReserved gives to a numbered copy. ids is a Set or Map of agent ids.
function remoteIdFor(name, ids) {
	const id = toId(name);
	if (!id) return null;
	if (ids.has(id)) return id;
	const base = id.replace(/[0-9]+$/, '');
	return base !== id && ids.has(base) ? base : null;
}

// Does this token prove the holder of the name's secret? A name without a secret
// never verifies.
function verifyLogin(name, token, challenge, secrets) {
	const owner = remoteIdFor(name, secrets);
	if (!owner || !isProofToken(token) || !challenge) return false;
	const expected = Buffer.from(loginProof(secrets.get(owner), challenge, toId(name)));
	const given = Buffer.from(token);
	return given.length === expected.length && crypto.timingSafeEqual(given, expected);
}

// Every bot also runs under its name plus each suffix (MewtwoLong), as in
// VARIANTS in arena/bots.py. Digits on the end are covered by isReserved.
function reservedSet(env) {
	const source = env || {};
	const bots = parseList(source.ARENA_BOTS);
	const names = new Set(bots);
	for (const suffix of parseList(source.ARENA_VARIANT_SUFFIXES)) {
		for (const bot of bots) names.add(bot + suffix);
	}
	const extra = Object.prototype.hasOwnProperty.call(source, 'ARENA_RESERVED_NAMES') ?
		parseList(source.ARENA_RESERVED_NAMES) :
		DEFAULT_RESERVED;
	for (const name of extra) names.add(name);
	for (const name of remoteNames(source)) names.add(name);
	return names;
}

function isReserved(name, reserved) {
	const id = toId(name);
	if (!id) return false;
	if (reserved.has(id)) return true;
	const base = id.replace(/[0-9]+$/, '');
	return base !== id && base.length > 0 && reserved.has(base);
}

// '' rejects the name (Showdown then tells the user it contains a banned word).
// proven is true when this login carried a valid secret for the name (verifyLogin).
function filterName(name, ip, reserved, proven) {
	if (isLocalIp(ip) || proven === true) return name;
	return isReserved(name, reserved) ? '' : name;
}

// Why a name is refused: 'reserved' (a bot, a remote agent, the owner), 'registered' (a
// challenger's account, which needs its token), or '' for a name anyone may take.
// holdsName is true when the user already has this name, so a change of case or spacing
// is not a new login. A proof, or a connection from this machine, passes both checks.
function nameStatus(name, ip, reserved, proven, isRegistered, holdsName) {
	if (filterName(name, ip, reserved, proven) === '') return 'reserved';
	if (isLocalIp(ip) || proven === true || holdsName === true) return '';
	return isRegistered(name) ? 'registered' : '';
}

// Showdown keeps a named user after the socket closes (users.ts onDisconnect)
// and only drops them from pruneInactive, which runs every 30 minutes against
// inactiveuserthreshold (default 1 hour). An unregistered login (every login
// under --no-security) may take that name only when latestIp matches and the
// holder is disconnected (users.ts handleRename). A rerun often shows a
// different address than the one Showdown stored (another network, IPv4 and
// IPv6, a new Cloudflare edge), so the name comes back as |nametaken| with no
// socket left open. reclaimAddress is the IP the config layer stores on a
// disconnected holder so that merge runs. A live holder is left alone, and so
// is a registered one: that name is an account, not a free label.
function holderIsLive(holder) {
	if (!holder || holder.connected === false) return false;
	// The flag and the socket list can disagree. No socket means nobody is
	// actually using the name.
	if (Array.isArray(holder.connections) && holder.connections.length === 0) return false;
	return true;
}

function reclaimAddress(holder, requesterIp) {
	if (!holder || holderIsLive(holder) || holder.registered) return null;
	const ip = typeof requesterIp === 'string' ? requesterIp : '';
	if (holder.latestIp === ip) return null;
	return ip;
}

// Sliding window of timestamps. max <= 0 means unlimited.
class WindowLimiter {
	constructor(max, windowMs, now) {
		this.max = max;
		this.windowMs = windowMs;
		this.now = now;
		this.hits = new Map();
	}
	allow(key) {
		if (!(this.max > 0)) return true;
		const now = this.now();
		const start = now - this.windowMs;
		const prev = this.hits.get(key);
		const recent = [];
		if (prev) {
			for (const ts of prev) {
				if (ts > start) recent.push(ts);
			}
		}
		if (recent.length >= this.max) {
			if (recent.length) this.hits.set(key, recent);
			else this.hits.delete(key);
			return false;
		}
		recent.push(now);
		this.hits.set(key, recent);
		return true;
	}
	sweep(now) {
		const start = now - this.windowMs;
		for (const [key, stamps] of this.hits) {
			let latest = 0;
			for (const ts of stamps) if (ts > latest) latest = ts;
			if (latest <= start) this.hits.delete(key);
		}
	}
}

class Guard {
	// accounts is an arena-accounts.js Accounts, or nothing when accounts are off.
	constructor(env, now, accounts) {
		this.limits = limitsFromEnv(env);
		this.accounts = accounts || null;
		this.reserved = reservedSet(env);
		this.secrets = remoteSecrets(env);
		this.remote = remoteNames(env);
		this.now = now || Date.now;
		this.newConnections = new WindowLimiter(
			this.limits.maxNewConnections, this.limits.connectionWindowMs, this.now
		);
		this.challenges = new WindowLimiter(
			this.limits.maxChallenges, this.limits.challengeWindowMs, this.now
		);
		this.registrations = new WindowLimiter(
			this.limits.maxRegistrations, this.limits.registrationWindowMs, this.now
		);
		this.ops = 0;
	}
	filterName(name, ip, proven) {
		return filterName(name, ip, this.reserved, proven);
	}
	isReserved(name) {
		return isReserved(name, this.reserved);
	}
	isRegistered(name) {
		return !!this.accounts && this.accounts.has(name);
	}
	nameStatus(name, ip, proven, holdsName) {
		return nameStatus(name, ip, this.reserved, proven, id => this.isRegistered(id), holdsName);
	}
	// Does this account token belong to the name? A reserved name never logs in this way,
	// even if an account for it was made before the name was reserved.
	verifyAccount(name, token) {
		if (!this.accounts || isReserved(name, this.reserved)) return false;
		return this.accounts.verify(name, token);
	}
	verifyLogin(name, token, challenge) {
		return verifyLogin(name, token, challenge, this.secrets);
	}
	// The declared remote agent this name is (Name or Name2), whether or not it has a secret.
	remoteAgent(name) {
		return remoteIdFor(name, this.remote);
	}
	// openCount is how many connections from this IP are already open.
	// Every remote attempt counts toward the new-connection window, including
	// ones refused for being over the concurrent cap, so a retry loop can't
	// spin forever. Local connections (the bots) are not counted.
	claimConnection(ip, openCount) {
		if (isLocalIp(ip)) return {ok: true};
		const key = typeof ip === 'string' && ip ? ip : 'unknown';
		this.maybeSweep();
		const underRate = this.newConnections.allow(key);
		if (!underRate) return {ok: false, reason: 'rate'};
		if (this.limits.maxConnections > 0 && openCount >= this.limits.maxConnections) {
			return {ok: false, reason: 'concurrent'};
		}
		return {ok: true};
	}
	allowChallenge(ip) {
		if (isLocalIp(ip)) return true;
		const key = typeof ip === 'string' && ip ? ip : 'unknown';
		this.maybeSweep();
		return this.challenges.allow(key);
	}
	// One slot per /arenaregister that gets as far as making an account.
	allowRegistration(ip) {
		if (isLocalIp(ip)) return true;
		const key = typeof ip === 'string' && ip ? ip : 'unknown';
		this.maybeSweep();
		return this.registrations.allow(key);
	}
	maybeSweep() {
		this.ops++;
		if (this.ops % 1000 !== 0) return;
		const now = this.now();
		this.newConnections.sweep(now);
		this.challenges.sweep(now);
		this.registrations.sweep(now);
	}
}

function createGuard(env, now, accounts) {
	return new Guard(env || {}, now, accounts);
}

module.exports = {
	DEFAULT_LIMITS,
	DEFAULT_RESERVED,
	createGuard,
	filterName,
	holderIsLive,
	isLocalIp,
	isProofToken,
	isReserved,
	loginProof,
	nameStatus,
	reclaimAddress,
	limitsFromEnv,
	parseList,
	remoteNames,
	remoteSecrets,
	reservedSet,
	toId,
	verifyLogin,
};
