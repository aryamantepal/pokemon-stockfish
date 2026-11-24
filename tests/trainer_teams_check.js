'use strict';

// Reads {key: team export} as JSON on stdin and prints, per key, the problems Showdown's own team
// validator finds (an empty list when the team is legal). A key is a format id, or "<format id>:<label>"
// to check several teams under one format.
// usage: node trainer_teams_check.js <path to the Showdown checkout>
const path = require('path');

const showdown = path.resolve(process.argv[2]);
const {Dex, Teams, TeamValidator} = require(path.join(showdown, 'dist', 'sim'));
Dex.includeFormats();

let input = '';
process.stdin.on('data', chunk => { input += chunk; });
process.stdin.on('end', () => {
	const out = {};
	for (const [key, text] of Object.entries(JSON.parse(input))) {
		const formatid = key.split(':')[0];
		const format = Dex.formats.get(formatid);
		if (!format.exists) {
			out[key] = [`format ${formatid} does not exist`];
			continue;
		}
		const team = Teams.import(text);
		out[key] = TeamValidator.get(formatid).validateTeam(team) || [];
	}
	console.log(JSON.stringify(out));
});
