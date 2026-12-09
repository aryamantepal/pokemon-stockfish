"""Turns battle replays, usually our bot's losses on the Arena, into eval cases. Free: no model, no paid API.

    export SHOWDOWN_DIR=.showdown LANGFUSE_HOST=
    PYTHONPATH=$PWD python tests/evals/replays_to_fixtures.py DIR_OR_FILE... --player Arceus [--append] [--copy-sources]

``--player`` is a substring of our bot's name in the log's ``|player|`` lines (``Arceus`` matches ``Arceus`` and
``ArceusLong``). Without it, the loser of each replay is "us". Only replays our side lost are used for loss cases.

Per lost battle the script writes, to ``fixtures/replay_fixtures.pkl`` and ``fixtures/replay_truth.json``:

* ``replays`` / ``loss-turn``: the ``--per-loss`` turns where our side lost the most material more than the opponent
  did. Truth: the action the bot played there. It is a candidate, not a verdict: the turn is picked by a rule, and
  nobody has checked that another action was better. Cases are written with ``right: null``. The check is then "the
  first candidate is not the played action" (``unreviewed``). Set ``right`` to a list of action keys such as
  ``["move:earthquake"]`` in ``replay_truth.json`` once someone has looked at the replay, and the case is scored as
  "the first candidate is one of those" instead.
* ``replays`` / ``predict``: turns of the same battles where what the opponent did is a move or switch the
  opponent's view lists. Truth: what it did.
* ``tera`` / ``predict-tera``: every turn the opponent Terastallized (truth: the move, with Tera) and the first turn
  in each battle it could have and did not (truth: the move, without Tera).

Where the replays come from: the hosted Arena writes replays through ``arena.serve --replays`` and
``arena.replay.render_replay_html`` (the same HTML as Showdown's download button). This script takes any such file
or a directory of them, and any raw protocol log. See ``replay_fixtures.py`` for what a replay cannot give.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import pickle
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.environ["LANGFUSE_HOST"] = ""
os.environ["LANGFUSE_BASE_URL"] = ""

import replay_fixtures as rf  # noqa: E402
from eval_metrics import collapse_keys  # noqa: E402

FIXTURES = HERE / "fixtures"
POSITIONS = FIXTURES / "replay_fixtures.pkl"
TRUTH = FIXTURES / "replay_truth.json"
SOURCES = FIXTURES / "sample_games"
MIN_SWING = 0.4  # a loss-turn must cost us at least this much material more than it cost them (1.0 is one Pokémon)


def find_replays(paths: List[str]) -> List[Path]:
    out: List[Path] = []
    for p in map(Path, paths):
        out += sorted(p.glob("*.html")) + sorted(p.glob("*.log")) if p.is_dir() else [p]
    return out


def our_side(parsed: rf.ParsedBattle, player: Optional[str]) -> Optional[str]:
    """The side that is ours and lost, or None when this replay is not one of our losses."""
    if parsed.winner is None:
        return None
    loser = "p2" if parsed.winner == "p1" else "p1"
    if player is None:
        return loser
    mine = [s for s, n in parsed.players.items() if player.lower() in n.lower()]
    return loser if loser in mine and len(mine) == 1 else None


def cases_from(parsed: rf.ParsedBattle, us: str, stem: str, engine, per_loss: int, predict_per_loss: int,
               skipped: Dict[str, int]) -> Tuple[Dict[str, dict], Dict[str, dict]]:
    from agents.pokechamp import search

    positions: Dict[str, dict] = {}
    truth: Dict[str, dict] = {}
    all_turns = rf.turns(parsed, us, engine)

    def view(t: rf.Turn):
        return search.opponent_view(t.state, engine)

    # loss-turns: where we lost the most material compared with them, on a turn where we chose a legal action
    ranked = sorted((t for t in all_turns if t.ours is not None and t.swing >= MIN_SWING), key=lambda t: -t.swing)
    for t in ranked[:per_loss]:
        if t.ours.key not in {f"{a.type.value}:{a.choice}" for a in t.state.get_legal_actions()}:
            skipped["played action not legal in the rebuilt position"] += 1
            continue
        cid = f"loss-{stem}-t{t.turn}"
        positions[cid] = {"state": t.state, "opp_state": view(t)}
        truth[cid] = {"tag": "replays", "role": "loss-turn", "source": f"{stem}#t{t.turn}", "played": t.ours.key,
                      "played_tera": t.ours.tera, "swing": round(t.swing, 2), "right": None,
                      "n_actions": len(collapse_keys(t.state.get_legal_actions()))}

    # predict: the opponent's choice, spread over the battle
    usable: List[Tuple[rf.Turn, object]] = []
    for t in all_turns:
        if t.theirs is None:
            continue
        opp_state = view(t)
        keys = {f"{a.type.value}:{a.choice}" for a in opp_state.get_legal_actions()}
        if t.theirs.key not in keys:
            skipped["opponent's choice not in its view (an unrevealed move or a skipped turn)"] += 1
            continue
        usable.append((t, opp_state))
    step = max(1, len(usable) // max(1, predict_per_loss))
    chosen = {id(t) for t, _ in usable[::step][:predict_per_loss]}
    for t, opp_state in usable:
        if id(t) in chosen:
            cid = f"rpred-{stem}-t{t.turn}"
            positions[cid] = {"state": t.state, "opp_state": opp_state}
            truth[cid] = {"tag": "replays", "role": "predict", "source": f"{stem}#t{t.turn}", "actual": t.theirs.key,
                          "n_opp_actions": len(collapse_keys(opp_state.get_legal_actions()))}

    # Tera: every turn the opponent Terastallized, and the first turn it could have and did not. The opponent's view
    # as the search builds it never offers Terastallization (can_terastallize is False), so these positions turn it
    # on: they ask whether a role can name the move and the Tera, not what the shipped search does.
    free_taken = False
    for t, opp_state in usable:
        if not t.opp_can_tera or (not t.theirs.tera and free_taken):
            continue
        free_taken = free_taken or not t.theirs.tera
        opp_state = copy.deepcopy(opp_state)
        opp_state.can_terastallize = True
        keys = {(f"{a.type.value}:{a.choice}", a.terastallize) for a in opp_state.get_legal_actions()}
        if (t.theirs.key, t.theirs.tera) not in keys:
            skipped["opponent's choice not in its view (an unrevealed move or a skipped turn)"] += 1
            continue
        cid = f"tera-pred-{stem}-t{t.turn}"
        positions[cid] = {"state": t.state, "opp_state": opp_state}
        truth[cid] = {"tag": "tera", "role": "predict-tera", "source": f"{stem}#t{t.turn}", "actual": t.theirs.key,
                      "actual_tera": t.theirs.tera, "n_opp_actions": len(collapse_keys(opp_state.get_legal_actions()))}
    return positions, truth


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="replay files or directories of them")
    ap.add_argument("--player", help="substring of our bot's name; default: the loser of each replay")
    ap.add_argument("--max-losses", type=int, default=8, help="use at most this many lost battles, spread over the list")
    ap.add_argument("--per-loss", type=int, default=2, help="loss-turn cases per lost battle")
    ap.add_argument("--predict-per-loss", type=int, default=3, help="predict cases per lost battle (Tera turns are extra)")
    ap.add_argument("--append", action="store_true", help="keep the cases already in replay_truth.json")
    ap.add_argument("--copy-sources", action="store_true", help=f"copy the replays used to {SOURCES.relative_to(ROOT)}")
    ap.add_argument("--dry-run", action="store_true", help="list the lost battles and stop")
    args = ap.parse_args()

    losses: List[Tuple[Path, rf.ParsedBattle, str]] = []
    for path in find_replays(args.paths):
        parsed = rf.parse(path.read_text(), path.stem)
        us = our_side(parsed, args.player)
        if us is not None:
            losses.append((path, parsed, us))
    print(f"{len(losses)} lost battles found")
    if len(losses) > args.max_losses:
        step = len(losses) / args.max_losses
        losses = [losses[int(i * step)] for i in range(args.max_losses)]
    for path, parsed, us in losses:
        print(f"  {path.name}: {parsed.players} winner {parsed.winner}, us {us}")
    if args.dry_run:
        return

    from pkmn_engine.showdown_sim import ShowdownSimEngine, available

    if not available():
        sys.exit("needs node and a built Showdown (scripts/setup_showdown.sh; set SHOWDOWN_DIR)")
    positions: Dict[str, dict] = {}
    truth: Dict[str, dict] = {}
    if args.append and TRUTH.exists():
        positions = pickle.load(open(POSITIONS, "rb"))
        truth = json.loads(TRUTH.read_text())
    skipped: Dict[str, int] = {k: 0 for k in (
        "played action not legal in the rebuilt position",
        "opponent's choice not in its view (an unrevealed move or a skipped turn)")}
    with ShowdownSimEngine(seed=1) as engine:
        for path, parsed, us in losses:
            p, t = cases_from(parsed, us, path.stem, engine, args.per_loss, args.predict_per_loss, skipped)
            positions.update(p)
            truth.update(t)
            if args.copy_sources:
                SOURCES.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, SOURCES / path.name)
    with open(POSITIONS, "wb") as f:
        pickle.dump(positions, f)
    TRUTH.write_text(json.dumps(truth, indent=1, sort_keys=True))
    counts: Dict[str, int] = {}
    for t in truth.values():
        k = f"{t['tag']}/{t['role']}"
        counts[k] = counts.get(k, 0) + 1
    print("cases:", counts)
    print("skipped:", skipped)


if __name__ == "__main__":
    main()
