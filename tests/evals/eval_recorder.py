"""Collects one ``Record`` per check. Used by ``conftest.py`` (the session recorder) and by the harness tests."""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

import pytest

from arena.llm import LLMError
from eval_backends import Out
from eval_report import Record


class EvalRecorder:
    """Collects one ``Record`` per check and writes the report at the end of the session."""

    def __init__(self, backend, strict: bool, repeats: int):
        self.backend, self.strict, self.repeats = backend, strict, repeats
        self.records: List[Record] = []

    def check(self, tag: str, kind: str, case_id: str, assertion: Callable[[], None], outs: Sequence[Out] = (),
              chance: Optional[float] = None, size: Optional[int] = None) -> bool:
        """Runs a custom assertion on the role's output and records the result with the cost of ``outs``."""
        try:
            assertion()
            passed, message = True, ""
        except AssertionError as e:
            passed, message = False, str(e)
        self.records.append(Record(
            tag=tag, kind=kind, case_id=case_id, passed=passed, message=message,
            calls=sum(o.usage.calls for o in outs), prompt_tokens=sum(o.usage.prompt_tokens for o in outs),
            completion_tokens=sum(o.usage.completion_tokens for o in outs), cost_usd=sum(o.usage.cost_usd for o in outs),
            latency_s=sum(o.usage.latency_s for o in outs), chance=chance, size=size,
            raw=[t for o in outs for t in o.raw]))
        if self.strict and not passed:
            pytest.fail(f"{tag}/{kind} {case_id}: {message}")
        return passed

    def call(self, tag: str, kind: str, case_id: str, role: Callable[[], Out]) -> Optional[Out]:
        """Makes the role call. A failed model call (``LLMError``) is recorded as an error, not a wrong answer."""
        try:
            return role()
        except LLMError as e:
            self.records.append(Record(tag=tag, kind=kind, case_id=case_id, passed=False, message=f"model call failed: {e}", error=True))
            return None
