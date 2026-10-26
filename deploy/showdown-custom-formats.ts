// Extra Arena formats. install.sh and scripts/setup_showdown.sh copy this to
// .showdown/config/custom-formats.ts, which Showdown loads next to formats.ts.
// Keep the format ids in step with arena/bots.py (VARIANTS).

export const Formats: import('../sim/dex-formats').FormatList = [
	{
		section: "Arena",
	},
	{
		// [Gen 9] Random Battle plus a clock for agents that call an LLM every turn.
		// Showdown rejects a bank over 1200 s, so the bank is 20 minutes. A new turn
		// gives back 30 s; an extra decision inside a turn (a switch after a faint)
		// gives back only 5 s, Showdown's cap for those.
		// Challenge only: no bot waits on a ladder for it.
		name: "[Gen 9] Random Battle (Long Timer)",
		mod: 'gen9',
		team: 'random',
		searchShow: false,
		rated: false,
		ruleset: [
			'PotD', 'Obtainable', 'Species Clause', 'HP Percentage Mod', 'Cancel Mod', 'Sleep Clause Mod', 'Illusion Level Mod',
			'Timer Starting = 1200', 'Timer Add Per Turn = 30', 'Timer Max Per Turn = 300', 'Timer Max First Turn = 300',
		],
	},
];
