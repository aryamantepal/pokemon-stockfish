"""Finishes the paused ArceusRollout arm (#140): battles 121 to 500 of seed 216600, 2 workers, dropping to 1 if the machine is busy.

    PYTHONPATH=. LANGFUSE_HOST= SHOWDOWN_DIR=... python results/leaf-rollout/resume.py

Plays the battles `arena.run --engine local --seed 216600 --timeout 10 --first-battle 121 --matches 380` plays, with the same
worker code (`arena.local`). The CLI can't change its worker count mid-run, so this hands out one battle per free worker.
The 1-minute load average is logged every minute. Once it has been above 8 for more than 5 minutes, no new battle
starts until the current ones finish, and the rest run on 1 worker. It never goes back to 2.
Battles already in part 1 or part 2 are skipped, so it can be started again after a stop.
"""

import json
import logging
import multiprocessing
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path

from arena.local import _init_worker, _play_index
from arena.runner import validate_fallback_fields

S = Path(__file__).parent
PART1, PART2, SCHEDULE = S / "treatment-part1.jsonl", S / "treatment-part2.jsonl", S / "schedule-part2.jsonl"
LOADS, EVENTS = S / "loadavg-part2.txt", S / "events-part2.txt"
MATCHES, LIMIT, LIMIT_S = 500, 8.0, 300.0
CONFIG = dict(
    challenger="agents/arceus_rollout/agent.py", benchmark="v1-search", battle_format="gen9randombattle", seed=216600,
    timeout_seconds=10.0, reset_timeout_seconds=10.0, battle_timeout_seconds=600.0, challenger_team=None,
    benchmark_team=None, decision_log=None, log_sides=("challenger",), run=None, strict_fallbacks=False,
)
busy = threading.Event()


def now() -> str:
    return datetime.now(timezone.utc).strftime("%FT%TZ")


def event(text: str) -> None:
    with open(EVENTS, "a") as f:
        f.write(f"{now()} {text}\n")
    print(now(), text, flush=True)


def sample_load() -> None:
    above_since = None
    while True:
        one, five, fifteen = os.getloadavg()
        with open(LOADS, "a") as f:
            f.write(f"{now()} {{ {one:.2f} {five:.2f} {fifteen:.2f} }}\n")
        if one <= LIMIT:
            above_since = None
        elif above_since is None:
            above_since = time.time()
        elif time.time() - above_since > LIMIT_S and not busy.is_set():
            event(f"load above {LIMIT:g} for {time.time() - above_since:.0f} s (now {one:.2f})")
            busy.set()
        time.sleep(60)


def played() -> set:
    return {int(json.loads(line)["battle_id"].rsplit("-", 1)[1]) for p in (PART1, PART2) if p.exists()
            for line in open(p) if line.strip()}


def play(todo: list, workers: int) -> None:
    """Plays battles off the front of ``todo``, one per worker at a time. Returns early once the load says to drop to 1."""
    executor = ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"),
                                   initializer=_init_worker, initargs=(CONFIG,))
    running: dict = {}
    while running or todo:
        while todo and len(running) < workers and not (busy.is_set() and workers > 1):
            number = todo.pop(0)
            running[executor.submit(_play_index, number - 1)] = (number, now())
        if not running:
            break
        for future in wait(running, return_when=FIRST_COMPLETED).done:
            number, started = running.pop(future)
            result = future.result()
            if result is None or result.stalled:
                event(f"battle {number} dropped by the runner ({'stalled' if result else 'failed'})")
                continue
            validate_fallback_fields(result.record, f"battle {number}")
            with open(PART2, "a") as f:
                f.write(json.dumps(result.record) + "\n")
            with open(SCHEDULE, "a") as f:
                f.write(json.dumps({"battle": number, "workers": workers, "started": started, "finished": now()}) + "\n")
    executor.shutdown()


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    todo = [n for n in range(1, MATCHES + 1) if n not in played()]
    threading.Thread(target=sample_load, daemon=True).start()
    event(f"start: {len(todo)} battles left ({todo[0]} to {todo[-1]}), 2 workers")
    play(todo, 2)
    if todo:
        event(f"switched to 1 worker: {len(todo)} battles left, next is {todo[0]}")
        play(todo, 1)
    event(f"end: {len(played())} of {MATCHES} battles recorded")


if __name__ == "__main__":
    main()
