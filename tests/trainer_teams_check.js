'use strict';

// Reads {format id: team export} as JSON on stdin and prints, per format, the problems Showdown's
// own team validator finds (an empty list when the team is legal in that format).
// usage: node trainer_teams_check.js <path to the Showdown checkout>
const path = require('path');

const showdown = path.resolve(process.argv[2]);
const {Dex, Teams, TeamValidator} = require(path.join(showdown, 'dist', 'sim'));
Dex.includeFormats();

let input = '';
process.stdin.on('data', chunk => { input += chunk; });
process.stdin.on('end', () => {
	const out = {};
	for (const [formatid, text] of Object.entries(JSON.parse(input))) {
		const format = Dex.formats.get(formatid);
		if (!format.exists) {
			out[formatid] = [`format ${formatid} does not exist`];
			continue;
		}
		const team = Teams.import(text);
		out[formatid] = TeamValidator.get(formatid).validateTeam(team) || [];
	}
	console.log(JSON.stringify(out));
});
