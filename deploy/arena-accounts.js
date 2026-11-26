'use strict';

// Challenger accounts for the hosted Arena (deploy/README.md, "Accounts"). A challenger
// who is logged in under a free name runs /arenaregister <human|cpu|llm>. The server
// makes a random token, shows it to that user once, and keeps only its SHA-256 and the
// league the user declared. From then on the name is taken: logging in as it needs
// /trn <name>,0,arenatoken:<token>. deploy/showdown-config.js wires this into the
// server; the decisions here are plain functions and a small store, so tests run them
// without one. arena/accounts.py reads the same file (the bots stamp each result with
// the challenger's league) and deletes accounts for the maintainer.

const crypto = require('crypto');
const fs = require('fs');
const {toId} = require('./arena-guard');

// What each league means is on the front page. The league is only what the challenger
// said: nothing checks that a "cpu" account is not an LLM.
const LEAGUES = Object.freeze(['human', 'cpu', 'llm']);
const TOKEN_PREFIX = 'arenatoken:';
const STORE_VERSION = 1;
const DEFAULT_MAX_ACCOUNTS = 5000;
const MAX_NAME_LENGTH = 18;

function hashToken(token) {
	return crypto.createHash('sha256').update(String(token)).digest('hex');
}

function isAccountToken(token) {
	return typeof token === 'string' && token.startsWith(TOKEN_PREFIX);
}

function tokenFrom(token) {
	return isAccountToken(token) ? token.slice(TOKEN_PREFIX.length) : '';
}

function isoSeconds(ms) {
	return new Date(ms).toISOString().slice(0, 19) + '+00:00';
}

// userid -> account, from the file's text. A missing, broken or unknown-version file is
// an empty store, and a row that is not well formed is dropped.
function parseStore(text) {
	const accounts = new Map();
	let doc;
	try {
		doc = JSON.parse(text);
	} catch (err) {
		return accounts;
	}
	if (!doc || typeof doc !== 'object' || doc.version !== STORE_VERSION || !doc.accounts || typeof doc.accounts !== 'object') {
		return accounts;
	}
	for (const [id, row] of Object.entries(doc.accounts)) {
		if (!row || typeof row !== 'object') continue;
		if (toId(id) !== id || !LEAGUES.includes(row.league) || !/^[0-9a-f]{64}$/.test(row.tokenHash || '')) continue;
		accounts.set(id, {
			name: typeof row.name === 'string' ? row.name : id,
			league: row.league,
			tokenHash: row.tokenHash,
			created: typeof row.created === 'string' ? row.created : '',
		});
	}
	return accounts;
}

class Accounts {
	// file '' or undefined turns accounts off: nothing registers and no name is taken.
	constructor(options) {
		const opts = options || {};
		this.file = opts.file || '';
		this.fs = opts.fs || fs;
		this.now = opts.now || Date.now;
		this.randomBytes = opts.randomBytes || crypto.randomBytes;
		this.maxAccounts = opts.maxAccounts > 0 ? opts.maxAccounts : DEFAULT_MAX_ACCOUNTS;
		this.accounts = new Map();
		this.stamp = null;
	}

	get enabled() {
		return !!this.file;
	}

	// Re-reads the file when it changed on disk, so a deletion by the maintainer
	// (python -m arena.accounts delete) takes effect without a restart.
	reload() {
		if (!this.enabled) return;
		let stamp = '';
		try {
			const stat = this.fs.statSync(this.file);
			stamp = `${stat.mtimeMs}:${stat.size}`;
		} catch (err) {
			this.accounts = new Map();
			this.stamp = '';
			return;
		}
		if (stamp === this.stamp) return;
		try {
			this.accounts = parseStore(this.fs.readFileSync(this.file, 'utf8'));
		} catch (err) {
			this.accounts = new Map();
		}
		this.stamp = stamp;
	}

	get(name) {
		this.reload();
		return this.accounts.get(toId(name)) || null;
	}

	has(name) {
		return this.get(name) !== null;
	}

	// 'human' | 'cpu' | 'llm', or null for a name with no account.
	leagueOf(name) {
		const account = this.get(name);
		return account ? account.league : null;
	}

	// Does this login token (arenatoken:<token>) belong to the name's account?
	verify(name, loginToken) {
		const secret = tokenFrom(loginToken);
		const account = secret ? this.get(name) : null;
		if (!account) return false;
		const expected = Buffer.from(account.tokenHash);
		const given = Buffer.from(hashToken(secret));
		return given.length === expected.length && crypto.timingSafeEqual(given, expected);
	}

	// {ok: true, token} once, or {ok: false, reason}. Reserved names and per-IP limits are
	// the caller's checks (createCommands). The token is not stored, only its hash.
	register(name, league) {
		if (!this.enabled) return {ok: false, reason: 'off'};
		const id = toId(name);
		if (!id || id.length > MAX_NAME_LENGTH) return {ok: false, reason: 'name'};
		if (!LEAGUES.includes(league)) return {ok: false, reason: 'league'};
		this.reload();
		if (this.accounts.has(id)) return {ok: false, reason: 'taken'};
		if (this.accounts.size >= this.maxAccounts) return {ok: false, reason: 'full'};
		const token = this.randomBytes(32).toString('base64url');
		this.accounts.set(id, {
			name: String(name),
			league,
			tokenHash: hashToken(token),
			created: isoSeconds(this.now()),
		});
		try {
			this.save();
		} catch (err) {
			this.accounts.delete(id);
			return {ok: false, reason: 'write', error: err};
		}
		return {ok: true, token};
	}

	// Writes the whole store to a temporary file and renames it over the old one, so a reader
	// sees the old file or the new one, never half of one.
	save() {
		const doc = {version: STORE_VERSION, accounts: {}};
		for (const [id, account] of this.accounts) doc.accounts[id] = account;
		const tmp = `${this.file}.${process.pid}.tmp`;
		this.fs.writeFileSync(tmp, JSON.stringify(doc, null, 1) + '\n', {mode: 0o600});
		this.fs.renameSync(tmp, this.file);
		const stat = this.fs.statSync(this.file);
		this.stamp = `${stat.mtimeMs}:${stat.size}`;
	}
}

function createAccounts(options) {
	return new Accounts(options);
}

const LEAGUE_LABELS = Object.freeze({human: 'Human', cpu: 'CPU League', llm: 'LLM League'});

const REGISTER_HELP = 'Send /arenaregister human, /arenaregister cpu or /arenaregister llm.';

const REGISTER_ERRORS = Object.freeze({
	off: 'Accounts are not turned on for this server.',
	name: 'Choose a name first, then register it.',
	league: REGISTER_HELP,
	taken: 'This name is already registered. If it is yours, log in with your token. ' +
		'If you lost the token, ask the maintainer to delete the account.',
	full: 'This server has no room for more accounts.',
	write: 'The account could not be saved. Try again later.',
});

function loginCommand(name, token) {
	return `/trn ${name},0,${TOKEN_PREFIX}${token}`;
}

// What the user reads in the popup after /arenaregister. The only place the token appears.
function registeredMessage(name, league, token) {
	return [
		`Registered ${name} as ${LEAGUE_LABELS[league]}.`,
		'',
		'Your token is below. It is shown once and we keep only a hash of it, so save it now.',
		'',
		token,
		'',
		'To log in as this name later, send this in any chat box:',
		loginCommand(name, token),
		'',
		'The league is what you said it is. Nothing checks it.',
	].join('\n');
}

// The /arenaregister command. ctx has accounts, guard (isReserved, allowRegistration) and log.
function createCommands(ctx) {
	return {
		arenaregister(target, room, user, connection) {
			if (!ctx.accounts.enabled) return this.errorReply(REGISTER_ERRORS.off);
			if (!user || !user.named) return this.errorReply(REGISTER_ERRORS.name);
			const league = toId(target);
			if (!LEAGUES.includes(league)) return this.errorReply(REGISTER_ERRORS.league);
			const id = user.id;
			if (ctx.guard.isReserved(id)) return this.errorReply('This name is reserved and cannot be registered.');
			if (ctx.accounts.has(id)) return this.errorReply(REGISTER_ERRORS.taken);
			const ip = connection && typeof connection.ip === 'string' ? connection.ip :
				typeof user.latestIp === 'string' ? user.latestIp : undefined;
			if (!ctx.guard.allowRegistration(ip)) {
				ctx.log(`[arena-accounts] registration limit for ${ip || '?'}`);
				return this.errorReply('Too many registrations from your network. Try again tomorrow.');
			}
			const result = ctx.accounts.register(user.name, league);
			if (!result.ok) {
				if (result.reason === 'write') {
					ctx.log(`[arena-accounts] could not save ${ctx.accounts.file}: ${result.error && result.error.message || result.error}`);
				}
				return this.errorReply(REGISTER_ERRORS[result.reason] || REGISTER_ERRORS.write);
			}
			ctx.log(`[arena-accounts] registered ${id} as ${league}`);
			return this.popupReply(registeredMessage(user.name, league, result.token));
		},
	};
}

module.exports = {
	DEFAULT_MAX_ACCOUNTS,
	LEAGUES,
	LEAGUE_LABELS,
	STORE_VERSION,
	TOKEN_PREFIX,
	createAccounts,
	createCommands,
	hashToken,
	isAccountToken,
	loginCommand,
	parseStore,
	tokenFrom,
};
