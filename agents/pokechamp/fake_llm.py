"""A stand-in for ``LLMClient`` that costs nothing: scripted replies, and a record of every call.

    llm = FakeLLM(["1. earthquake\n2. switch garchomp", "0.7"])   # replies in order
    llm = FakeLLM(lambda messages: "0.5")                          # or computed from the prompt
    ...
    len(llm.calls)        # how many LLM calls a decision made
    llm.calls[0].meta     # the ``meta`` you passed to ``chat`` (e.g. {"role": "propose"})
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Mapping, Sequence, Union

from arena.llm import ChatResult, LLMError

Reply = Union[str, Exception]


@dataclass
class Call:
    messages: List[Mapping[str, str]]
    meta: dict = field(default_factory=dict)


class FakeLLM:
    """Same ``chat`` / ``budget_exhausted`` / ``start_battle`` surface as ``LLMClient``."""

    def __init__(self, replies: Union[Sequence[Reply], Callable[[List[Mapping[str, str]]], Reply]] = ()):
        self._script = replies if callable(replies) else list(replies)
        self.calls: List[Call] = []
        self.events: List[dict] = []  # what ``log_event`` was given: {"event": ..., **data}
        self.budget_exhausted = False

    def start_battle(self, battle_id: str) -> None:
        pass

    def log_event(self, event: str, data: dict, battle_id=None) -> None:
        self.events.append({"event": event, **data})

    def chat(self, messages, *, meta=None, **_ignored) -> ChatResult:
        messages = list(messages)
        self.calls.append(Call(messages, dict(meta or {})))
        if callable(self._script):
            reply = self._script(messages)
        elif self._script:
            reply = self._script.pop(0)
        else:
            raise LLMError("FakeLLM ran out of scripted replies")
        if isinstance(reply, Exception):
            raise reply
        return ChatResult(reply, 0, 0, 0.0, 0.0, "fake")
