// Showdown config for the hosted Arena. Showdown fills in everything else from
// config-example.js. On top of its defaults:
// - trust Caddy (on this machine) to pass on each player's IP in X-Forwarded-For
//   (Caddy sets that from CF-Connecting-IP; see deploy/Caddyfile),
// - reserve bot names, ARENA_REMOTE_AGENTS and ARENA_RESERVED_NAMES for connections from
//   this machine. A remote agent (PokeChamp, on another machine) logs in with a proof of
//   its secret in /trn instead; deploy/arena-guard.js checks it,
// - record the remote agents' battle results and keep a presence file for the front
//   page (deploy/arena-remote.js),
// - let a challenger register the name they are using (/arenaregister, deploy/arena-accounts.js).
//   A registered name needs its token to log in, and its league goes on the results,
// - let a disconnected name be taken again immediately (Showdown would keep it
//   for about an hour, and only give it back to the same address),
// - limit how many connections and challenges one IP can open.
// --no-security (see showdown.service) disables Showdown's own throttles, which
// is why the limits live here. Numbers and the name list are in deploy/arena.env;
// deploy/arena-guard.js is the part tests run on their own. See deploy/README.md.
const fs = require('fs');
const guardLib = require('./arena-guard');
const remoteLib = require('./arena-remote');
const accountsLib = require('./arena-accounts');

exports.proxyip = ['127.0.0.1'];

// ARENA_ACCOUNTS_FILE unset turns accounts off (a local test server): no name is taken
// and /arenaregister says so.
const accounts = accountsLib.createAccounts({
	file: process.env.ARENA_ACCOUNTS_FILE || '',
	maxAccounts: Number(process.env.ARENA_MAX_ACCOUNTS),
	fs,
	now: Date.now,
});
const guard = guardLib.createGuard(process.env, Date.now, accounts);

// Showdown's globals, looked up when a command runs: this file loads before them.
const remote = remoteLib.createRemote({
	guard,
	env: process.env,
	resultsDir: process.env.ARENA_RESULTS_DIR || '/srv/arena/results',
	accounts,
	now: Date.now,
	log: console.log,
	fs,
	get Users() {
		return Users;
	},
});
exports.commands = Object.assign(
	{}, remote.commands, accountsLib.createCommands({accounts, guard, log: console.log})
);
exports.handlers = remote.handlers;

const CONNECTION_POPUP = {
	concurrent: 'Too many connections are open from your network. Close a tab and try again.',
	rate: 'Too many connections from your network. Wait a few minutes and try again.',
};
const CHALLENGE_POPUP = 'Too many challenges from your network. Wait a few minutes. ' +
	'One browser and one agent playing back to back is within the limit.';

// Showdown merges an unregistered login into a disconnected user only when
// the two latestIp strings are equal. Copying the new address across makes
// that merge happen for a name nobody is connected as. namefilter rejects a
// reserved name before calling this, so a disconnected bot is not handed to
// a remote login.
function releaseDisconnectedName(name, user) {
	if (typeof Users === 'undefined' || !Users.users || typeof Users.users.get !== 'function') return;
	const id = guardLib.toId(name);
	if (!id) return;
	let holder;
	try {
		holder = Users.users.get(id);
	} catch (err) {
		return;
	}
	if (!holder || holder === user) return;
	const ip = user && typeof user.latestIp === 'string' ? user.latestIp : '';
	const reclaim = guardLib.reclaimAddress(holder, ip);
	if (reclaim === null) return;
	const previous = typeof holder.latestIp === 'string' ? holder.latestIp : '';
	try {
		holder.latestIp = reclaim;
	} catch (err) {
		return;
	}
	console.log(
		`[arena-guard] disconnected name ${id} released ` +
		`(held from ${previous || '?'}, new login from ${reclaim || '?'})`
	);
}

exports.namefilter = (name, user) => {
	const ip = user && typeof user.latestIp === 'string' ? user.latestIp : undefined;
	const id = guardLib.toId(name);
	// Set by the login wrapper below while it renames a user who proved the name's secret
	const proven = !!user && !!user.arenaProven && user.arenaProven === id;
	const holdsName = !!user && user.id === id;
	const status = guard.nameStatus(name, ip, proven, holdsName);
	if (status && name) {
		console.log(`[arena-guard] ${status} name rejected: ${id} from ${ip || '?'}`);
		try {
			user.popup(status === 'registered' ?
				`The name "${name}" is registered. To use it, send this in any chat box: ` +
					`/trn ${name},0,${accountsLib.TOKEN_PREFIX}<your token>` :
				`The name "${name}" is reserved.`);
		} catch (err) {
			// The connection can already be gone; the rename is still rejected.
		}
		return '';
	}
	if (name) releaseDisconnectedName(name, user);
	return name;
};

// A remote agent logs in with /trn Name,0,arena:<proof> (arena-guard.js loginProof),
// where Showdown expects a login-server assertion. A challenger with an account logs in
// with /trn Name,0,arenatoken:<token> (arena-accounts.js). Under --no-security an empty
// token is accepted for any unreserved name, so a verified proof or token is swapped for
// an empty token and tells the namefilter above to let the name through. A bad one is
// refused here. A login with neither reaches the namefilter and is refused as reserved
// or registered. A valid one also takes the name over from an older connection of the same
// holder, such as a laptop that slept and that the server has not noticed is gone.
function installLogins() {
	if (typeof Users === 'undefined' || !Users.User || Users.User.prototype.rename.__arenaGuard) return;
	const rename = Users.User.prototype.rename;

	function wrappedRename(name, token, newlyRegistered, connection) {
		const remoteLogin = guardLib.isProofToken(token);
		if (!remoteLogin && !accountsLib.isAccountToken(token)) {
			return rename.call(this, name, token, newlyRegistered, connection);
		}
		const id = guardLib.toId(name);
		const valid = remoteLogin ?
			guard.verifyLogin(name, token, connection && connection.challenge) :
			guard.verifyAccount(name, token);
		if (!valid) {
			console.log(`[arena-guard] ${remoteLogin ? 'login proof' : 'account token'} refused for ${id || '?'} from ${connection && connection.ip || '?'}`);
			this.send(`|nametaken|${name}|${remoteLogin ?
				'The secret for this name is missing or wrong.' :
				'No account matches this name and token.'}`);
			return false;
		}
		const holder = Users.users.get(id);
		if (holder && holder !== this && guardLib.holderIsLive(holder)) {
			console.log(`[arena-guard] ${id} logged in again; dropping its older connection`);
			holder.disconnectAll();
		}
		this.arenaProven = id;
		let renamed;
		try {
			renamed = rename.call(this, name, '', newlyRegistered, connection);
		} finally {
			this.arenaProven = undefined;
		}
		return Promise.resolve(renamed).then(result => {
			const user = Users.users.get(id);
			if (user && remoteLogin) remote.touch(user);
			return result;
		});
	}
	wrappedRename.__arenaGuard = true;
	Users.User.prototype.rename = wrappedRename;
}

function openConnections(ip) {
	let n = 0;
	if (!Users.connections) return 0;
	for (const connection of Users.connections.values()) {
		if (connection && connection.ip === ip) n++;
	}
	return n;
}

function installConnectionLimit() {
	if (typeof Users === 'undefined' || !Users.socketConnect || Users.socketConnect.__arenaGuard) return;
	const connect = Users.socketConnect;

	function wrappedConnect(worker, workerid, socketid, ip, protocol) {
		const decision = guard.claimConnection(ip, openConnections(ip));
		const result = connect.call(this, worker, workerid, socketid, ip, protocol);
		if (!decision.ok) {
			const id = `${workerid}-${socketid}`;
			const connection = Users.connections.get(id);
			console.log(`[arena-guard] ${decision.reason} connection limit for ${ip || '?'}`);
			if (connection) {
				connection.popup(CONNECTION_POPUP[decision.reason] || CONNECTION_POPUP.rate);
				connection.destroy();
			}
		}
		return result;
	}
	wrappedConnect.__arenaGuard = true;
	Users.socketConnect = wrappedConnect;
}

function installChallengeLimit() {
	if (typeof Chat === 'undefined' || !Chat.commands || typeof Chat.commands.challenge !== 'function') return;
	if (Chat.commands.challenge.__arenaGuard) return;
	const challenge = Chat.commands.challenge;

	function wrapped(target, room, user, connection) {
		const ip = connection && typeof connection.ip === 'string' ? connection.ip :
			user && typeof user.latestIp === 'string' ? user.latestIp :
			undefined;
		if (!guard.allowChallenge(ip)) {
			console.log(`[arena-guard] challenge limit for ${ip || '?'}`);
			this.popupReply(CHALLENGE_POPUP);
			return false;
		}
		return challenge.call(this, target, room, user, connection);
	}
	for (const key of Object.keys(challenge)) wrapped[key] = challenge[key];
	wrapped.__arenaGuard = true;
	Chat.commands.challenge = wrapped;
}

exports.startuphook = function () {
	const limits = guard.limits;
	const names = [...guard.reserved].sort().join(' ');
	console.log(
		`[arena-guard] reserved: ${names || '(none)'}\n` +
		`[arena-guard] per IP: ${limits.maxConnections} open connections, ` +
		`${limits.maxNewConnections} new / ${limits.connectionWindowMs / 1000}s, ` +
		`${limits.maxChallenges} challenges / ${limits.challengeWindowMs / 1000}s ` +
		'(0 means unlimited). Connections from this machine are exempt.'
	);
	console.log(`[arena-guard] remote agents with a secret: ${[...guard.secrets.keys()].sort().join(' ') || '(none)'}`);
	console.log(`[arena-guard] accounts: ${accounts.enabled ? accounts.file : 'off (ARENA_ACCOUNTS_FILE is not set)'}; ` +
		`${limits.maxRegistrations} registrations / ${limits.registrationWindowMs / 1000}s per IP`);
	try {
		installLogins();
	} catch (err) {
		console.error('[arena-guard] logins were not installed: ' + (err && err.stack || err));
	}
	try {
		const timer = setInterval(remote.sweep, Number(process.env.ARENA_PRESENCE_SEC) * 1000 || remote.SWEEP_MS);
		if (timer.unref) timer.unref();
		remote.sweep();
	} catch (err) {
		console.error('[arena-remote] presence was not started: ' + (err && err.stack || err));
	}
	try {
		installConnectionLimit();
	} catch (err) {
		console.error('[arena-guard] connection limit was not installed: ' + (err && err.stack || err));
	}
	try {
		if (typeof Chat !== 'undefined' && Chat.loadPlugins) Chat.loadPlugins();
		installChallengeLimit();
	} catch (err) {
		console.error('[arena-guard] challenge limit was not installed: ' + (err && err.stack || err));
	}
};
