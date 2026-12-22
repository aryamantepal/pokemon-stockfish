"""Decision models: one call that scores a fixed set of options and returns a probability for each.

``DecisionClient`` is an ``LLMClient`` with ``decide`` in place of ``chat``, so the price table, the shared dollar cap,
the per-battle log and the usage counts are the same ones the LLM agents use. Two providers:

* ``typesafe``: Jev, ``POST /v1/systemone`` (https://docs.typesafe.ai/api/system-one, read 2026-12-21).
* ``gemini``: Gemini Decision 1 and 2, through ``google-genai``'s ``client.decisions.create``
  (https://aistudio.google.com/docs/decisions-api, read 2026-12-21). The API sorts option keys alphabetically and
  its reply does not name the model that answered. Jev's docs don't say whether the order of options matters.
"""

from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from arena.llm import (
    BudgetExhausted, ChatResult, LLMClient, LLMConfigError, LLMError, TransientError, Transport, _iso_now, urllib_transport,
)

QUESTION = "action"
MAX_BACKOFF_S = 30.0


class IllegalChoice(LLMError):
    """The model put its highest probability on an option it was not offered."""

    def __init__(self, choice: str, probabilities: Dict[str, float]):
        super().__init__(f"the model picked {choice!r}, which was not offered")
        self.choice, self.probabilities = choice, probabilities


@dataclass(frozen=True)
class Decision:
    choice: str  # the option with the highest probability; the alphabetically first one on a tie
    probabilities: Dict[str, float]
    confidence: Optional[float]
    model: Optional[str]  # the model ID the reply names; None when it names none (Gemini)
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: float  # retries included
    errors: List[str] = field(default_factory=list)  # one per failed attempt before the one that answered


class GeminiTransport:
    """The ``Transport`` for ``gemini``: one ``decisions.create`` call through the official SDK, as a plain dict.
    The SDK's own retries are off because ``DecisionClient`` retries and logs each failure itself."""

    def __init__(self, api_key: str, base_url: str, client: Any = None):
        self._api_key, self._base_url, self._client = api_key, base_url, client

    def _sdk(self) -> Any:
        if self._client is None:
            from google import genai  # imported here so the other providers work without the SDK
            from google.genai import types

            self._client = genai.Client(api_key=self._api_key, vertexai=False, http_options=types.HttpOptions(
                api_version="v1beta", base_url=self._base_url, retry_options=types.HttpRetryOptions(attempts=1)))
        return self._client

    def __call__(self, url: str, headers: Mapping[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        try:
            reply = self._sdk().decisions.create(**payload, timeout=timeout)
        except Exception as e:  # the SDK's error classes are private; every one with an HTTP status carries it
            status = getattr(e, "status_code", None) or getattr(e, "code", None)
            detail = f"gemini: {type(e).__name__}: {str(e)[:300]}"
            network = "Connect" in type(e).__name__ or "Timeout" in type(e).__name__
            retry = status in (408, 429) or status >= 500 if isinstance(status, int) else network
            raise (TransientError if retry else LLMError)(detail) from None
        data: dict[str, Any] = reply if isinstance(reply, dict) else reply.model_dump(mode="json")
        return data


class DecisionClient(LLMClient):
    def __init__(self, provider: str, model: str, agent: str, transport: Optional[Transport] = None,
                 timeout: float = 30.0, retries: int = 6, **kwargs: Any):
        if provider not in ("typesafe", "gemini"):
            raise LLMConfigError(f"{provider!r} has no decision models; choose typesafe or gemini")
        super().__init__(provider, model, agent, transport=transport or urllib_transport, timeout=timeout,
                         retries=retries, **kwargs)
        if transport is None and provider == "gemini":
            try:
                import google.genai  # noqa: F401
            except ImportError:
                raise LLMConfigError("the gemini provider needs the SDK: pip install google-genai") from None
            self.transport = GeminiTransport(self._key, self.base_url)

        self.last_errors: List[str] = []  # the failed attempts of the latest ``decide``, also when it raised

    def chat(self, *args: Any, **kwargs: Any) -> ChatResult:
        raise LLMError(f"{self.model} is a decision model: call decide, not chat")

    def payload(self, state: str, instructions: str, options: Mapping[str, str]) -> Dict[str, Any]:
        """The request body. ``options`` maps each key to its description, "" for none."""
        gemini = self.provider == "gemini"
        criteria = {key: options[key] or ("" if gemini else None) for key in sorted(options)}
        return {"model": self.model, "input" if gemini else "state": state,
                "questions": {QUESTION: {"type": "choice", "instructions": instructions, "criteria": criteria}}}

    def decide(self, state: str, instructions: str, options: Mapping[str, str], meta: Optional[dict[str, Any]] = None) -> Decision:
        """Scores ``options``. Raises ``BudgetExhausted`` before calling when the cap is reached, ``IllegalChoice``
        when the pick was not offered, and ``LLMError`` when the call fails or the reply can't be read. Every call
        that was made is logged, and paid for in the budget, whatever the reply says."""
        errors = self.last_errors = []
        if self.budget.exhausted():
            raise BudgetExhausted(f"{self.budget.label} used up: ${self.budget.spent_usd:.2f} of ${self.budget.max_usd:.2f}")
        payload = self.payload(state, instructions, options)
        start, started = _iso_now(), time.monotonic()
        record: Dict[str, Any] = {
            "time": start, "start": start, "agent": self.agent, "provider": self.provider, "model": self.model,
            "battle": self._battle, "messages": payload, "meta": meta or {}, "response": None, "errors": errors,
        }
        try:
            data = self._attempts(payload, errors)
        except LLMError as e:
            record["error"] = str(e)
            self._record(record, started)
            raise
        tokens_in, tokens_out = self._tokens(data, payload)
        cost = self.price.cost(tokens_in, tokens_out)
        self.budget.add(cost, tokens_in + tokens_out)
        record.update(response=data, prompt_tokens=tokens_in, completion_tokens=tokens_out, cost_usd=cost)
        try:
            probabilities, confidence = self._read(data, options)
        except LLMError as e:
            record["error"] = str(e)
            raise
        finally:
            latency = self._record(record, started)
        choice = min(probabilities, key=lambda key: (-probabilities[key], key))
        model = data.get("model")
        return Decision(choice, probabilities, confidence, model if isinstance(model, str) else None,
                        tokens_in, tokens_out, cost, latency, errors)

    def _attempts(self, payload: Dict[str, Any], errors: List[str]) -> Dict[str, Any]:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"}
        while True:
            try:
                data = self.transport(f"{self.base_url}/systemone", headers, payload, self.timeout)
            except LLMError as e:
                errors.append(str(e))
                if not isinstance(e, TransientError) or len(errors) > self.retries:
                    raise
                self._sleep(min(MAX_BACKOFF_S, 2.0 ** len(errors)) * random.uniform(0.75, 1.0))
                continue
            if not isinstance(data, dict):
                raise LLMError(f"{self.provider} did not answer with a JSON object")
            return data

    @staticmethod
    def _tokens(data: Dict[str, Any], payload: Dict[str, Any]) -> tuple[int, int]:
        """Billed input and output tokens. A reply without them is counted from the request's length, not as free."""
        usage = data.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        found = [usage.get("input_tokens", usage.get("total_input_tokens")),
                 usage.get("output_tokens", usage.get("total_output_tokens"))]
        tokens_in, tokens_out = (n if type(n) is int and n >= 0 else None for n in found)
        return tokens_in if tokens_in is not None else len(json.dumps(payload)) // 3, tokens_out or 0

    @staticmethod
    def _read(data: Dict[str, Any], options: Mapping[str, str]) -> tuple[Dict[str, float], Optional[float]]:
        """The probability of every option and the confidence. No bounds are assumed beyond finite numbers."""
        try:
            answer = data["answers"][QUESTION]
            probabilities = {str(key): float(p) for key, p in answer["probabilities"].items()}
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise LLMError(f"unreadable decision: {e!r}") from None
        if not probabilities or not all(math.isfinite(p) for p in probabilities.values()):
            raise LLMError("unreadable decision: no finite probabilities")
        best = min(probabilities, key=lambda key: (-probabilities[key], key))
        if best not in options:
            raise IllegalChoice(best, probabilities)
        if set(probabilities) != set(options):
            raise LLMError("the reply does not score exactly the options offered")
        confidence = answer.get("confidence")
        return probabilities, float(confidence) if isinstance(confidence, (int, float)) else None
