"""Finishes the ArceusRollout arm (#140) on 1 worker, then replays the battles listed in replay-battles.txt.

    PYTHONPATH=. LANGFUSE_HOST= SHOWDOWN_DIR=... python results/leaf-rollout/finish.py

Takes over from resume.py, with the same battles, settings and load log. resume.py had a fault: when a decision overran
its clock and was still running as the next battle began, the agent forfeited that battle without a move, and so on for
each battle until the old call returned. This restarts the worker, and with it both agents' processes, after any battle in
which ArceusRollout missed its clock or never moved, so a stuck call can't reach the next battle.

The replays go to treatment-replay.jsonl; the original records stay in part 2. A replay in which ArceusRollout never
moves is logged and played again, three attempts at most.
"""

import json
import logging
import multiprocessing
import sys
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from resume import CONFIG, MATCHES, PART2, SCHEDULE, S, event, now, played, sample_load  # noqa: E402

from arena.local import _init_worker, _play_index  # noqa: E402
from arena.runner import validate_fallback_fields  # noqa: E402

REPLAY, REPLAY_LIST = S / "treatment-replay.jsonl", S / "replay-battles.txt"


class Worker:
    """One worker process, started again on demand after ``stop``."""

    def __init__(self):
        self.executor = None

    def play(self, number: int):
        """The battle's record, or None if the runner dropped it. Stops the worker after a missed clock or no moves."""
        if self.executor is None:
            self.executor = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"),
                                                initializer=_init_worker, initargs=(CONFIG,))
        result = self.executor.submit(_play_index, number - 1).result()
        if result is None or result.stalled:
            event(f"battle {number} dropped by the runner ({'stalled' if result else 'failed'})")
            self.stop()
            return None
        record = result.record
        validate_fallback_fields(record, f"battle {number}")
        if record["timeouts"] or no_move(record):
            event(f"battle {number}: {record['timeouts']} timeouts{', no move made' if no_move(record) else ''}; new worker")
            self.stop()
        return record

    def stop(self) -> None:
        if self.executor is not None:
            self.executor.shutdown()
            self.executor = None


def no_move(record: dict) -> bool:
    return record["latency_max_ms"] == 0


def append(path: Path, row: dict) -> None:
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    todo = [n for n in range(1, MATCHES + 1) if n not in played()]
    threading.Thread(target=sample_load, daemon=True).start()
    worker = Worker()
    event(f"finish.py start: {len(todo)} battles left, 1 worker")
    for number in todo:
        started = now()
        record = worker.play(number)
        if record is not None:
            append(PART2, record)
            append(SCHEDULE, {"battle": number, "workers": 1, "started": started, "finished": now()})
    event(f"end: {len(played())} of {MATCHES} battles recorded")
    done = {json.loads(line)["battle_id"] for line in open(REPLAY)} if REPLAY.exists() else set()
    replays = [n for n in map(int, REPLAY_LIST.read_text().split()) if f"battle-gen9randombattle-{n}" not in done]
    event(f"replay start: {len(replays)} battles")
    for number in replays:
        for _ in range(3):
            started = now()
            record = worker.play(number)
            if record is not None and not no_move(record):
                append(REPLAY, record)
                append(SCHEDULE, {"battle": number, "workers": 1, "started": started, "finished": now(), "replay": True})
                break
    event("replay end")
    worker.stop()


if __name__ == "__main__":
    main()
