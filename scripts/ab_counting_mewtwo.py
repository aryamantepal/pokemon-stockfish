"""Mewtwo (SearchBot, stock settings) that logs, per decision, the engine steps it got through and the time it took."""
import json
import os
import time

from agents.v1_search.agent import SearchBot


class CountingMewtwo(SearchBot):
    def __init__(self):
        super().__init__(name="Mewtwo")
        self.log_path = os.environ["AB_LOG"]
        self.steps = 0
        self.rounds = 0

    @property
    def engine(self):
        eng = super().engine
        if hasattr(eng, "step_many") and not getattr(eng, "_counting", False):
            inner = eng.step_many

            def step_many(s1, s2, pairs, **kw):
                self.steps += len(pairs)
                self.rounds += 1
                return inner(s1, s2, pairs, **kw)

            eng.step_many = step_many
            eng._counting = True
        return eng

    def choose_action(self, state):
        s0, r0, t0 = self.steps, self.rounds, time.perf_counter()
        action = super().choose_action(state)
        with open(self.log_path, "a") as f:
            f.write(json.dumps({"steps": self.steps - s0, "rounds": self.rounds - r0, "ms": (time.perf_counter() - t0) * 1000,
                                "cpu_load": os.getloadavg()[0], "pid": os.getpid()}) + "\n")
        return action
