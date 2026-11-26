"""How well ``ShowdownSimEngine.sample_sets`` uses what is revealed about an opponent Pokémon (#140).

Draws true random-battle sets from Showdown's generator, reveals some of each (moves, ability, item, Tera
type), asks the sampler to fill in the rest, and reports:

- ``role-consistent``: the revealed and filled-in moves all fit one role of the species' random-battle table
  whose abilities and Tera types include the revealed ones. A sampler that obeys the evidence scores 100%.
- ``filler in true set``: the share of filled-in moves the true set really has.

    python scripts/check_set_sampler.py --scenarios 2000
    python scripts/check_set_sampler.py --helper /path/to/older/showdown_sim.js   # compare another sampler
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pkmn_engine import showdown_sim  # noqa: E402
from pkmn_engine.state import MoveInfo, PokemonState  # noqa: E402

TRUTH_JS = """
const path = require('path');
const {Teams} = require(path.join(process.argv[1], 'dist/sim/teams'));
const {toID} = require(path.join(process.argv[1], 'dist/sim/dex'));
const g = Teams.getGenerator('gen9randombattle', '7,7,7,7');
const species = Object.keys(g.randomSets);
for (let i = 0; i < +process.argv[2]; i++) {
  const s = g.randomSet(species[(i * 7919) % species.length]);
  console.log(JSON.stringify({species: s.species, level: s.level, moves: s.moves.map(toID), ability: toID(s.ability), item: toID(s.item), tera: toID(s.teraType)}));
}
"""


def toid(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def true_sets(n: int) -> list:
    out = subprocess.run(["node", "-e", TRUTH_JS, str(showdown_sim.SHOWDOWN_DIR), str(n)], capture_output=True, text=True, check=True)
    return [json.loads(line) for line in out.stdout.splitlines()]


def role_table() -> dict:
    raw = json.loads((showdown_sim.SHOWDOWN_DIR / "data/random-battles/gen9/sets.json").read_text())
    return {k: [(
        {toid(m) for m in r["movepool"]}, {toid(a) for a in r["abilities"]}, {toid(t) for t in r["teraTypes"]},
    ) for r in v["sets"]] for k, v in raw.items()}


def move(mid: str) -> MoveInfo:
    return MoveInfo(id=mid, name=mid, type="normal", base_power=0, accuracy=1.0, category="physical")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--helper", help="a showdown_sim.js to run instead of this checkout's")
    args = parser.parse_args()
    if args.helper:
        showdown_sim.HELPER = Path(args.helper)
    rng = random.Random(args.seed)
    roles = role_table()
    truths = true_sets(args.scenarios)

    tally = {}
    with showdown_sim.ShowdownSimEngine(seed=args.seed) as engine:
        for label, reveal in (("moves only", dict()), ("moves, ability", dict(ability=1)), ("moves, item", dict(item=1)),
                              ("moves, Tera type", dict(tera=1)), ("moves, item, ability, Tera type", dict(ability=1, item=1, tera=1))):
            consistent = filler = hits = 0
            for t in truths:
                shown = rng.randint(1, min(3, len(t["moves"]) - 1)) if len(t["moves"]) > 1 else 1
                revealed = rng.sample(t["moves"], shown)
                mon = PokemonState(
                    species=t["species"], types=("normal",), current_hp=300, max_hp=300, level=t["level"],
                    moves=[move(m) for m in revealed],
                    ability=t["ability"] if reveal.get("ability") else None,
                    item=t["item"] if reveal.get("item") else "unknown_item",
                    tera_type=t["tera"] if reveal.get("tera") else None,
                )
                [drawn] = engine.sample_sets([mon])
                fill = [m.id for m in drawn.moves]
                everything = set(revealed) | set(fill)
                key = toid(t["species"])
                rows = roles.get(key) or roles.get(toid(t["species"].split("-")[0]), [])
                consistent += any(
                    everything <= pool and (not mon.ability or toid(mon.ability) in ab) and (not mon.tera_type or mon.tera_type in te)
                    for pool, ab, te in rows
                )
                filler += len(fill)
                hits += sum(m in t["moves"] for m in fill)
            tally[label] = (consistent, filler, hits)
            print(f"{label:34} role-consistent {consistent / len(truths):6.1%}   filler in true set {hits / max(1, filler):6.1%}")
        try:
            print("sampler counters:", json.dumps(engine.sampler_stats()["sample"]))
        except RuntimeError:  # an older helper keeps none
            pass


if __name__ == "__main__":
    main()
