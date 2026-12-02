"""Counts engine steps per decision for the A/B arms. Mixed into the arm agents; not part of the product code.

Each decision appends ``{"agent", "pid", "steps", "ms"}`` to the file named by ``EVAL_AB_STEPS``. A step is one (our action,
their reply) pair played by the lookahead engine, on Showdown's simulator or on the fast-sim fallback.
"""
import json
import os
import time


def _count(engine, tally):
    if getattr(engine, "_eval_ab_counted", False):
        return engine
    step, step_many = engine.step, getattr(engine, "step_many", None)

    def counted_step(*args, **kwargs):
        tally["steps"] += 1
        return step(*args, **kwargs)

    engine.step = counted_step
    if step_many is not None:
        def counted_step_many(s1, s2, pairs, *args, **kwargs):
            tally["steps"] += len(pairs)
            return step_many(s1, s2, pairs, *args, **kwargs)

        engine.step_many = counted_step_many
    engine._eval_ab_counted = True
    return engine


class Counted:
    """Put before the agent class: ``class Arm(Counted, SearchBot)``."""

    @property
    def engine(self):
        tally = self.__dict__.setdefault("_tally", {"steps": 0})
        _count(self.fallback, tally)
        return _count(super().engine, tally)

    def choose_action(self, state):
        tally = self.__dict__.setdefault("_tally", {"steps": 0})
        self.engine  # wraps the engines before they are used
        tally["steps"] = 0
        start = time.perf_counter()
        action = super().choose_action(state)
        path = os.environ.get("EVAL_AB_STEPS")
        if path and len(state.get_legal_actions()) > 1:
            with open(path, "a") as f:
                f.write(json.dumps({"agent": self.name, "pid": os.getpid(), "steps": tally["steps"], "ms": round((time.perf_counter() - start) * 1000, 1)}) + "\n")
        return action
