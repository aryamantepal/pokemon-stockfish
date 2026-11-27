"""One fixed-team battle on a trainer format through the local runner (a smoke test, not a measurement).

    PYTHONPATH=. python results/fast-runner-2026-11-26/trainer_smoke.py
"""

import os

os.environ["LANGFUSE_HOST"] = ""

from arena.local import run_local_tournament  # noqa: E402
from arena.trainers import trainer_formats, trainer_team  # noqa: E402


def main() -> None:
    fmt = sorted(f for f in trainer_formats() if f.endswith("lv50"))[0]
    team = trainer_team(fmt)
    stats = run_local_tournament("v0-heuristic", "random", matches=4, battle_format=fmt, workers=2,
                                 challenger_team=team, benchmark_team=team)
    print(fmt, f"{stats.challenger_wins}/{stats.total_matches} won, {stats.avg_turns:.1f} turns, "
          f"{stats.challenger_errors} errors, {stats.challenger_invalid_actions} illegal actions")


if __name__ == "__main__":  # the workers are spawned, so the script must be importable
    main()
