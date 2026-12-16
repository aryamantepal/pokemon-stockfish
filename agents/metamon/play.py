"""Play a Metamon checkpoint against a hosted Arena bot, in ``gen9randombattle`` or ``gen9ou``.

Run it with the Metamon venv's Python (``agents/metamon/setup.sh`` builds it), not the repo's::

    ~/.cache/metamon-eval/venv/bin/python -I agents/metamon/play.py --opponent Mewtwo --battles 20
    ~/.cache/metamon-eval/venv/bin/python -I agents/metamon/play.py --format gen9ou \
        --team-dir arena/teams/gen9ou --opponent MewtwoOU --battles 100

Metamon builds its observation from the raw Showdown protocol with its own replay parser, so it
cannot be a ``BaseAgent`` (which gets a ``BattleState``). This is what a public Arena submission
does: log in on the server and challenge a bot over the websocket.

Metamon was trained on ``gen9ou``, so ``--format gen9ou`` is the game it knows: a team it brings, and
a team preview. ``--team-dir`` is a directory of Showdown exports (``*.txt``); it plays one at random
for each battle, and the served bot (``python -m arena.serve --format gen9ou``) does the same from its
own pool. The default, ``gen9randombattle``, uses ``FORMAT_ALIASES``, Metamon's hook for playing another
ruleset as one it knows: the agent is told it plays ``gen9ou`` while Showdown runs the random battle (no
team preview, a random team the agent has not seen before).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_CACHE = Path.home() / ".cache" / "metamon-eval" / "cache"
os.environ.setdefault("METAMON_CACHE_DIR", str(DEFAULT_CACHE))

import metamon.config  # noqa: E402

RANDOM_FORMAT = "gen9randombattle"
metamon.config.FORMAT_ALIASES[RANDOM_FORMAT] = "gen9ou"

import torch  # noqa: E402
import metamon.env.wrappers as _wrappers  # noqa: E402
from metamon.env import TeamSet  # noqa: E402
from metamon.env.metamon_player import PokeAgentPlayer  # noqa: E402
from metamon.rl.evaluate.__main__ import pretrained_vs_challenge  # noqa: E402
from metamon.rl.pretrained import get_pretrained_model  # noqa: E402


# metamon/env/wrappers.py at 0a00a759 uses PokeAgentPlayer without importing it, which breaks the
# "pokeagent" backend that Minikazam and the Abra/Kadabra line use.
_wrappers.PokeAgentPlayer = PokeAgentPlayer


FORWARD_SECONDS: List[float] = []


def _time_forward() -> None:
    """Record how long each policy forward pass takes (the network only; not the observation build)."""
    from amago.agent import Agent

    original = Agent.get_actions

    def timed(self: Any, *a: Any, **k: Any) -> Any:
        t0 = time.perf_counter()
        out = original(self, *a, **k)
        FORWARD_SECONDS.append(time.perf_counter() - t0)
        return out

    Agent.get_actions = timed


def _swap_flash_attention(model: Any) -> None:
    """Replace flash-attn's ``window_size=(32, 0)`` with the equivalent flex-attention sliding window."""
    from amago.nets.transformer import SlidingWindowFlexAttention

    overrides = dict(model.gin_overrides or {})
    for key in [k for k in overrides if k.endswith("FlashAttention.window_size")]:
        overrides.pop(key)
    overrides["amago.nets.traj_encoders.TformerTrajEncoder.attention_type"] = SlidingWindowFlexAttention
    overrides["amago.nets.transformer.SlidingWindowFlexAttention.window_size"] = 32
    model.gin_overrides = overrides


class DirTeams(TeamSet):  # type: ignore[misc]
    """A random team from ``*.txt`` Showdown exports in a directory, for each battle.

    Metamon's own ``TeamSet`` wants its downloaded layout (``<format>/*.<format>_team``); this reads
    plain files, so our team files work as they are. ``used`` lists the file stem of each team yielded.
    """

    def __init__(self, team_dir: str, battle_format: str = "gen9ou") -> None:
        self.team_file_dir = team_dir
        self.battle_format = battle_format
        self.team_files = sorted(str(p) for p in Path(team_dir).glob("*.txt"))
        if not self.team_files:
            raise SystemExit(f"no team files (*.txt) in {team_dir}")
        self._most_recent_team_file = None
        self.used: List[str] = []

    def yield_team(self) -> str:
        team: str = super().yield_team()
        if self._most_recent_team_file is not None:
            self.used.append(Path(self._most_recent_team_file).stem)
        return team


class NoTeam(TeamSet):  # type: ignore[misc]
    """Random Battle gives each side a team; send none (poke-env sends ``/utm null``)."""

    def __init__(self) -> None:
        self.battle_format = "gen9ou"
        self._most_recent_team_file = None

    def yield_team(self) -> str:
        return ""


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--format", default=RANDOM_FORMAT, choices=[RANDOM_FORMAT, "gen9ou"],
                   help="gen9randombattle (aliased to gen9ou for Metamon) or gen9ou with --team-dir")
    p.add_argument("--team-dir", default=None, help="gen9ou: directory of Showdown team exports (*.txt), one picked per battle")
    p.add_argument("--model", default="Minikazam", help="Metamon pretrained model name (metamon/rl/pretrained.py)")
    p.add_argument("--checkpoint", type=int, default=None, help="Epoch; default is the model's own")
    p.add_argument("--opponent", default="Mewtwo", help="Showdown username of a served bot")
    p.add_argument("--username", default="MetamonBot")
    p.add_argument("--port", type=int, default=8000, help="Port of the local Showdown server (Metamon assumes 8000)")
    p.add_argument("--battles", type=int, default=20)
    p.add_argument("--temperature", type=float, default=1.0, help="Action sampling temperature (1.0 = Metamon's default)")
    p.add_argument("--threads", type=int, default=1, help="torch CPU threads (the CPU League gives 2 vCPU)")
    p.add_argument("--cpu-attention", action="store_true",
                   help="Transformer models ask for flash-attn (CUDA only): run the same sliding window with torch flex attention")
    p.add_argument("--out", default=None, help="Write the result dict and wall time as JSON here")
    args = p.parse_args()
    if args.format == "gen9ou" and not args.team_dir:
        p.error("--format gen9ou needs --team-dir")
    team_set = DirTeams(args.team_dir) if args.format == "gen9ou" else NoTeam()

    if args.port != 8000:
        from poke_env.ps_client.server_configuration import ServerConfiguration

        _wrappers.LocalhostServerConfiguration = ServerConfiguration(
            f"ws://localhost:{args.port}/showdown/websocket", "https://play.pokemonshowdown.com/action.php?")
    torch.set_num_threads(args.threads)
    _time_forward()
    model = get_pretrained_model(args.model)
    if args.cpu_attention:
        _swap_flash_attention(model)
    save_dir = Path(args.out).with_suffix("") if args.out else None
    start = time.time()
    results: Dict[str, List[Dict[str, Any]]] = pretrained_vs_challenge(
        pretrained_model=model,
        username=args.username,
        opponent_username=args.opponent,
        role="challenger",
        battle_format=args.format,
        team_set=team_set,
        total_battles=args.battles,
        checkpoint=args.checkpoint,
        battle_backend=model.battle_backend,
        action_temperature=args.temperature,
        save_results_to=str(save_dir) if save_dir else None,
    )
    elapsed = time.time() - start
    fwd = sorted(FORWARD_SECONDS)
    latency = {
        "decisions": len(fwd),
        "forward_ms_mean": 1000 * sum(fwd) / max(len(fwd), 1),
        "forward_ms_p99": 1000 * fwd[int(0.99 * (len(fwd) - 1))] if fwd else None,
        "forward_ms_max": 1000 * fwd[-1] if fwd else None,
        "wall_ms_per_decision": 1000 * elapsed / max(len(fwd), 1),
    }
    teams = getattr(team_set, "used", None)
    out = json.dumps({"results": results, "seconds": elapsed, "latency": latency, "teams": teams}, default=str)
    print(out)
    if args.out:
        Path(args.out).write_text(out)


if __name__ == "__main__":
    main()
