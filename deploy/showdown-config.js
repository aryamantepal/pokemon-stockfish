// Showdown config for the hosted Arena. Showdown fills in everything else from
// config-example.js. On top of its defaults:
// - trust Caddy (on this machine) to pass on each player's IP in X-Forwarded-For,
// - reserve our bots' names (ARENA_BOTS) for connections from this machine:
//   with --no-security anyone could otherwise log in as a bot.
exports.proxyip = ['127.0.0.1'];

const toId = name => name.toLowerCase().replace(/[^a-z0-9]+/g, '');
const bots = new Set((process.env.ARENA_BOTS || '').split(/\s+/).filter(Boolean).map(toId));
// A connection from this machine without X-Forwarded-For (our bots) gets an empty
// IP from Showdown's proxy handling. Remote players can't get one: Caddy always
// sets X-Forwarded-For to their real address (deploy/Caddyfile).
const isLocal = ip => ip === '' || ip === '127.0.0.1';
exports.namefilter = (name, user) => bots.has(toId(name)) && !isLocal(user.latestIp) ? '' : name;
