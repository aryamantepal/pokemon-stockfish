// Showdown config for the hosted Arena. Showdown fills in everything else from
// config-example.js. On top of its defaults:
// - trust Caddy (on this machine) to pass on each player's IP in X-Forwarded-For
//   (Caddy sets that from CF-Connecting-IP; see deploy/Caddyfile),
// - reserve bot names and ARENA_RESERVED_NAMES for connections from this machine,
// - let a disconnected name be taken again immediately (Showdown would keep it
//   for about an hour, and only give it back to the same address),
// - limit how many connections and challenges one IP can open.
// --no-security (see showdown.service) disables Showdown's own throttles, which
// is why the limits live here. Numbers and the name list are in deploy/arena.env;
// deploy/arena-guard.js is the part tests run on their own. See deploy/README.md.
const guardLib = require('./arena-guard');

exports.proxyip = ['127.0.0.1'];

const guard = guardLib.createGuard(process.env);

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
	const filtered = guard.filterName(name, ip);
	if (filtered === '' && name) {
		console.log(`[arena-guard] reserved name rejected: ${guardLib.toId(name)} from ${ip || '?'}`);
		try {
			user.popup(`The name "${name}" is reserved.`);
		} catch (err) {
			// The connection can already be gone; the rename is still rejected.
		}
		return filtered;
	}
	if (filtered) releaseDisconnectedName(filtered, user);
	return filtered;
};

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
