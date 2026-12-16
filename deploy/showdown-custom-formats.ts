// Extra Arena formats. install.sh and scripts/setup_showdown.sh copy this to
// .showdown/config/custom-formats.ts, which Showdown loads next to formats.ts.
// Keep the format ids in step with arena/bots.py (VARIANTS). gen9ou, the format of the OU copies, is
// Showdown's own and needs nothing here.

// Trainer battles: the player brings any six and a hosted bot plays the trainer's team from
// pkmn_engine/data/bosses/<lineup>.json. One format per lineup and level rule. The id is
// gen9trainer + the lineup id without hyphens + lv50 or lv100 (arena/trainers.py builds the same
// ids, and tests/test_custom_formats.py checks this list against the JSON files).
// The lineups use Pokémon and moves that Gen 9 formats ban (Pidgeot and Alakazam are not in
// Scarlet/Violet), so, as in Custom Game, nothing checks that a set is obtainable. Species Clause
// (Lance has three Dragonite) and OHKO Clause (Blue's Rhydon has Horn Drill) are left out too.
const TRAINERS: [lineup: string, name: string][] = [
	['blue-rb', 'Blue (RB)'],
	['cynthia-platinum', 'Cynthia (Platinum)'],
	['geeta-sv', 'Geeta (SV)'],
	['lance-crystal', 'Lance (Crystal)'],
	['leon-swsh', 'Leon (SwSh)'],
	['red-crystal', 'Red (Crystal)'],
	['red-hgss', 'Red (HGSS)'],
	['steven-oras', 'Steven (ORAS)'],
];
const TRAINER_LEVEL_RULES: [rules: string[], suffix: string][] = [
	[[], ''],
	[['Adjust Level = 50'], ' (Lv. 50)'],
	[['Adjust Level = 100'], ' (Lv. 100)'],
];
const trainerFormats: import('../sim/dex-formats').FormatList = [];
for (const [, name] of TRAINERS) {
	for (const [levelRules, suffix] of TRAINER_LEVEL_RULES) {
		trainerFormats.push({
			name: `[Gen 9] Trainer ${name}${suffix}`,
			mod: 'gen9',
			searchShow: false,
			rated: false,
			ruleset: [
				'Team Preview', 'HP Percentage Mod', 'Cancel Mod', 'Sleep Clause Mod', 'Endless Battle Clause',
				'Max Level = 100', 'Default Level = 100', ...levelRules,
			],
		});
	}
}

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
	...trainerFormats,
];
