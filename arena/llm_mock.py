"""A stand-in model for dry runs of LLM agents. It reads real prompts, counts their tokens and calls nothing.

``mock_client(provider, model, agent)`` is an ``LLMClient`` priced as that model whose transport is
``MockTransport``. Every call is logged and counted as usual, so a dry run's ``--results-jsonl`` has the
calls, tokens and dollars the real model would have used on the same prompts. Two things are estimates:

* Tokens. The mock counts characters and divides by ``TOKENIZERS``, the characters per token measured
  from earlier paid runs' logs (``logs/``, not committed). DeepSeek's comes from Porimon's own prompt
  (3,325 calls, 3.02 characters a prompt token). Mistral and Claude never saw that prompt, so their
  ratio to DeepSeek on PokeChamp's prompts scales DeepSeek's figure. Mistral Medium had 0.87 times
  DeepSeek's characters per token (2,652 calls against 3,701). Claude Opus 5.5 had 0.66 times (680
  calls), from the slope of tokens over characters, which leaves out the 144 tokens its JSON schema
  added to each call.
* The reply. It is ``{"thought": ..., "action": n}`` padded to ``REPLY_CHARS``, the mean length of
  DeepSeek chat's replies to Porimon (302 characters). Whoever drives the mock sets ``answer``, the
  action number, before each decision. ``agents.llm_player`` sets it to HeuristicBot's choice, so the
  mock plays like Alakazam and its battles last about as long as a real model's.

Not modelled: reasoning tokens, retries after an unusable answer, prompt caching and latency.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from arena.llm import DailyBudget, LLMClient, LLMConfigError, NullTracer

REPLY_CHARS = 302
DEFAULT_LOG_DIR = "logs/llm-mock"


@dataclass(frozen=True)
class Tokenizer:
    """Characters per token, for the prompt and for the reply."""

    prompt_chars: float
    reply_chars: float

    def prompt_tokens(self, chars: int) -> int:
        return math.ceil(chars / self.prompt_chars)

    def reply_tokens(self, chars: int) -> int:
        return math.ceil(chars / self.reply_chars)


TOKENIZERS: dict[str, Tokenizer] = {
    "deepseek": Tokenizer(3.02, 3.58),
    "mistral": Tokenizer(3.02 * 0.87, 3.58 * 0.87),
    "anthropic": Tokenizer(3.02 * 0.66, 3.58 * 0.66),
}

_FILLER = "Their active is faster and threatens a KO, so I take the safer line that keeps my win condition healthy. "


class MockTransport:
    """The ``Transport`` of a dry run. ``offline`` tells ``LLMClient`` not to read a key."""

    offline = True

    def __init__(self, tokenizer: Tokenizer, reply_chars: int = REPLY_CHARS):
        self.tokenizer = tokenizer
        self.reply_chars = reply_chars
        self.answer = 1  # the action number the next reply names
        self.calls = 0

    def reply(self) -> str:
        bare = len(json.dumps({"thought": "", "action": self.answer}))
        thought = (_FILLER * (self.reply_chars // len(_FILLER) + 1))[: max(0, self.reply_chars - bare)]
        return json.dumps({"thought": thought, "action": self.answer})

    def __call__(self, url: str, headers: Mapping[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        self.calls += 1
        prompt_chars = sum(len(m.get("content") or "") for m in payload["messages"])
        text = self.reply()
        return {"choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": self.tokenizer.prompt_tokens(prompt_chars),
                          "completion_tokens": self.tokenizer.reply_tokens(len(text))}}


def mock_client(provider: str, model: str, agent: str, env: Optional[Mapping[str, str]] = None) -> LLMClient:
    """An ``LLMClient`` priced as ``provider``/``model`` that never calls it.

    Logs go to ``ARENA_LLM_LOG_DIR`` (default ``logs/llm-mock``). The budget has no cap and its own file,
    so a dry run's projected dollars never count against a real agent's day. Tracing is off."""
    tokenizer = TOKENIZERS.get(provider)
    if tokenizer is None:
        raise LLMConfigError(f"no measured tokenizer for {provider!r}; the mock knows {sorted(TOKENIZERS)}")
    env = os.environ if env is None else env
    log_dir = Path(env.get("ARENA_LLM_LOG_DIR", "").strip() or DEFAULT_LOG_DIR)
    return LLMClient(provider, model, agent, env={}, log_dir=log_dir,
                     budget=DailyBudget(log_dir / "mock-budget.json", max_usd=0, max_tokens=0),
                     tracer=NullTracer(), transport=MockTransport(tokenizer), retries=0)
