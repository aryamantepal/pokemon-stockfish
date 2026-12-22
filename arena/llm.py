"""Plumbing for an agent that calls an LLM on every move (PokéChamp, PokéLLMon, ...).

An agent author gets four things:

* ``LLMClient``: one OpenAI-compatible ``chat`` call, configured from environment variables
  (``NVIDIA_API_KEY``, ``DEEPSEEK_API_KEY``, ``MISTRAL_API_KEY``, local Ollama; ``ANTHROPIC_API_KEY`` goes through the official SDK), that prices each
  call from ``PRICES`` and writes a per-battle JSONL log of prompts, responses, latency, tokens
  and cost.
* ``DailyBudget``: a token and dollar cap per day (``ARENA_LLM_DAILY_USD``, default $2, and
  ``ARENA_LLM_DAILY_TOKENS``). Free-tier models cost $0, so the token cap is what limits them.
  ``chat`` raises ``BudgetExhausted`` once the day's cap is reached. It is saved to disk, so
  restarting the agent does not reset it.
* ``LLMAgent``: a ``BaseAgent`` whose ``decide`` uses the client. When the budget is gone or a call
  fails, it plays the fallback agent (``HeuristicBot``) instead and sets ``fallback_used``.
  ``arena.remote`` tells the Arena server about that, and the server leaves those battles off the
  agent's board (``"fallback": true`` in its result line).
* Optional Langfuse tracing (``LANGFUSE_PUBLIC_KEY``, ``LANGFUSE_SECRET_KEY``, ``LANGFUSE_HOST``).
  With any of them unset nothing is sent.

Nothing here runs a model on the Arena server. The calls come from the agent's own machine.
"""

from __future__ import annotations

import base64
try:
    import fcntl  # file locks for a budget shared between processes; absent on Windows
except ImportError:
    fcntl = None
import hashlib
import json
import logging
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

DEFAULT_DAILY_USD = 2.0
DEFAULT_DAILY_TOKENS = 2_000_000
DEFAULT_LOG_DIR = "logs/llm"


class LLMError(Exception):
    """A call that didn't produce an answer. The agent plays its fallback for that decision."""


class BudgetExhausted(LLMError):
    """The day's token or dollar budget is used up."""


# Anthropic bills cached input at these multiples of the input price (5-minute cache writes and reads)
CACHE_WRITE, CACHE_READ = 1.25, 0.1


class LLMConfigError(ValueError):
    """Missing key, unknown provider or a model with no price. Raised at start-up, not mid-battle."""


@dataclass(frozen=True)
class Provider:
    name: str
    key_variable: Optional[str]  # None: no key needed (local Ollama)
    url_variable: str
    default_url: str
    free_tier: bool  # prices are $0 for every model; the token cap is what limits it


PROVIDERS: dict[str, Provider] = {
    "nvidia": Provider("nvidia", "NVIDIA_API_KEY", "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1", True),
    "deepseek": Provider("deepseek", "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "https://api.deepseek.com", False),
    "mistral": Provider("mistral", "MISTRAL_API_KEY", "MISTRAL_BASE_URL", "https://api.mistral.ai/v1", False),
    "ollama": Provider("ollama", None, "OLLAMA_BASE_URL", "http://localhost:11434/v1", True),
    # Not OpenAI-compatible: ``LLMClient`` sends it through the official SDK (``AnthropicTransport``)
    "anthropic": Provider("anthropic", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "https://api.anthropic.com", False),
    # The local Codex CLI on the maintainer's ChatGPT plan: no key and no per-call bill (``CodexTransport``)
    "codex": Provider("codex", None, "CODEX_BIN", "codex", True),
    # Decision models: they score fixed options instead of chatting, through ``arena.decisions.DecisionClient``
    "typesafe": Provider("typesafe", "TYPESAFE_API_KEY", "TYPESAFE_BASE_URL", "https://api.typesafe.ai/v1", False),
    # Has a free tier, but a key on a billed project pays, so the cap counts every call at the paid price
    "gemini": Provider("gemini", "GEMINI_API_KEY", "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com", False),
}


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input_per_m: float
    output_per_m: float

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (prompt_tokens * self.input_per_m + completion_tokens * self.output_per_m) / 1_000_000


FREE = Price(0.0, 0.0)

# Paid models, rounded up from the providers' public price lists (not checked live; verify
# before relying on the dollar cap, and pass ``price=`` to ``LLMClient`` for anything else).
# A paid model that isn't listed here and has no ``price=`` is refused, so the cap can't be
# bypassed by a model that costs more than $0.
PRICES: dict[tuple[str, str], Price] = {
    # Peak, uncached rates verified 2026-11-24; cached/off-peak calls cost less.
    ("deepseek", "deepseek-flash"): Price(0.30, 1.20),
    ("deepseek", "deepseek-chat"): Price(0.30, 1.10),
    ("deepseek", "deepseek-reasoner"): Price(0.60, 2.50),
    ("mistral", "mistral-small-latest"): Price(0.20, 0.60),
    ("mistral", "mistral-medium-latest"): Price(0.50, 2.50),
    ("mistral", "mistral-large-latest"): Price(2.00, 6.00),
    ("anthropic", "claude-haiku-5-5"): Price(0.10, 0.50),  # prompts up to 100k tokens
    ("anthropic", "claude-sonnet-5-5"): Price(2.00, 10.00),
    ("anthropic", "claude-opus-5-5"): Price(4.00, 20.00),
    # Decision models bill input only. Checked 2026-12-21. jev-1.16.0 is half price until 2026-12-31; this is the full price.
    ("typesafe", "jev-1.16.0"): Price(0.042, 0.0),
    ("typesafe", "jev-1.14.0"): Price(0.042, 0.0),
    ("gemini", "gemini-decision-1"): Price(0.10, 0.0),
    ("gemini", "gemini-decision-2"): Price(0.10, 0.0),
}


def price_from_env(env: Optional[Mapping[str, str]] = None) -> Optional[Price]:
    """``POKECHAMP_PRICE_IN`` / ``_OUT`` (USD per million tokens), overriding ``PRICES`` for a model it doesn't
    list. None when neither is set; both are needed when either is."""
    env = os.environ if env is None else env
    raw_in = env.get("POKECHAMP_PRICE_IN", "").strip()
    raw_out = env.get("POKECHAMP_PRICE_OUT", "").strip()
    if not raw_in and not raw_out:
        return None
    if not (raw_in and raw_out):
        missing = "POKECHAMP_PRICE_OUT" if raw_in else "POKECHAMP_PRICE_IN"
        raise LLMConfigError(f"{missing} is not set: set both POKECHAMP_PRICE_IN and POKECHAMP_PRICE_OUT, or neither")
    try:
        return Price(float(raw_in), float(raw_out))
    except ValueError:
        raise LLMConfigError(f"POKECHAMP_PRICE_IN/_OUT must be numbers, got {raw_in!r} / {raw_out!r}") from None


def price_for(provider: str, model: str) -> Price:
    """The price of ``model``; free-tier providers are $0 for any model."""
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise LLMConfigError(f"unknown provider {provider!r}; choose from {sorted(PROVIDERS)}")
    if spec.free_tier:
        return FREE
    try:
        return PRICES[(provider, model)]
    except KeyError:
        raise LLMConfigError(
            f"no price for {provider} model {model!r} in arena.llm.PRICES; add it or pass price= so the dollar cap works"
        ) from None


def _env_number(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise LLMConfigError(f"{name} must be a number, got {raw!r}") from None
    if value < 0:
        raise LLMConfigError(f"{name} must not be negative")
    return value


class DailyBudget:
    """Tokens and dollars spent today, saved in ``path`` so a restart keeps the count.

    A cap of 0 turns that limit off. The day is the machine's local date, and the count starts
    again at 0 on a new one. ``chat`` checks ``exhausted()`` before a call and ``add``s after it,
    so a call that crosses the cap finishes and the next one is refused.

    Several processes can share one file, such as parallel benchmark runs: ``add`` takes a file
    lock, adds to the total on disk and writes it back, and ``exhausted`` reads that total, so
    the cap covers them together."""

    label = "daily budget"

    def __init__(
        self, path: str | Path, max_usd: float = DEFAULT_DAILY_USD, max_tokens: int = DEFAULT_DAILY_TOKENS,
        today: Callable[[], date] = date.today,
    ):
        self.path = Path(path)
        self.max_usd = max_usd
        self.max_tokens = max_tokens
        self._today = today
        self._lock = threading.Lock()
        self._day = ""
        self._usd = 0.0
        self._tokens = 0
        self._load()

    @classmethod
    def from_env(cls, path: str | Path, env: Optional[Mapping[str, str]] = None) -> "DailyBudget":
        env = os.environ if env is None else env
        return cls(
            path,
            max_usd=_env_number(env, "ARENA_LLM_DAILY_USD", DEFAULT_DAILY_USD),
            max_tokens=int(_env_number(env, "ARENA_LLM_DAILY_TOKENS", DEFAULT_DAILY_TOKENS)),
        )

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._day, self._usd, self._tokens = str(data["date"]), float(data["usd"]), int(data["tokens"])
        except (OSError, ValueError, KeyError, TypeError):
            self._day, self._usd, self._tokens = "", 0.0, 0

    def _refresh(self) -> None:
        """Picks up what other processes have added today. Keeps the count in memory when the
        file can't be read, and never lowers it."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            day, usd, tokens = str(data["date"]), float(data["usd"]), int(data["tokens"])
        except (OSError, ValueError, KeyError, TypeError):
            day = None
        self._roll()
        if day == self._day:
            self._usd, self._tokens = max(self._usd, usd), max(self._tokens, tokens)

    def _roll(self) -> None:
        day = self._today().isoformat()
        if day != self._day:
            self._day, self._usd, self._tokens = day, 0.0, 0

    @property
    def spent_usd(self) -> float:
        with self._lock:
            self._roll()
            return self._usd

    @property
    def spent_tokens(self) -> int:
        with self._lock:
            self._roll()
            return self._tokens

    def _save_failed(self) -> None:
        """A daily budget goes on with the count in memory."""

    def exhausted(self) -> bool:
        with self._lock:
            self._refresh()
            return (self.max_usd > 0 and self._usd >= self.max_usd) or (self.max_tokens > 0 and self._tokens >= self.max_tokens)

    def add(self, usd: float, tokens: int) -> None:
        with self._lock:
            counted = False
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path.with_name(self.path.name + ".lock"), "a") as lock:
                    if fcntl is not None:
                        fcntl.flock(lock, fcntl.LOCK_EX)  # released when the file closes
                    self._refresh()
                    self._usd += usd
                    self._tokens += tokens
                    counted = True
                    # A temp name per process and thread: a shared one let two writers rename the same file.
                    tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                    tmp.write_text(json.dumps({"date": self._day, "usd": self._usd, "tokens": self._tokens}), encoding="utf-8")
                    os.replace(tmp, self.path)
            except OSError as e:  # the count stays in memory; a paid reply must not turn into a crash
                logger.error("Couldn't save the LLM budget in %s: %s", self.path, e)
                self._save_failed()
                if not counted:
                    self._roll()
                    self._usd += usd
                    self._tokens += tokens


class TotalBudget(DailyBudget):
    """A dollar cap that never resets, shared by every process and run that uses the same file.

    ``ARENA_LLM_TOTAL_USD`` and ``ARENA_LLM_TOTAL_PATH`` make every ``LLMClient`` use one in place of its own daily
    budget, so a cap can cover both seats of a battle, all workers and later runs. Unlike ``DailyBudget`` it refuses
    calls when the file can't be read or written, since the spending of the other processes is then unknown. A call
    already under way when the cap is reached still finishes, so the total can pass the cap by one call per process."""

    label = "total budget"

    def __init__(self, path: str | Path, max_usd: float):
        if max_usd <= 0:
            raise LLMConfigError("a total budget needs a cap above 0")
        super().__init__(path, max_usd=max_usd, max_tokens=0)

    @classmethod
    def from_total_env(cls, env: Mapping[str, str]) -> Optional["TotalBudget"]:
        cap, path = env.get("ARENA_LLM_TOTAL_USD", "").strip(), env.get("ARENA_LLM_TOTAL_PATH", "").strip()
        if not cap and not path:
            return None
        if not (cap and path):
            raise LLMConfigError("set both ARENA_LLM_TOTAL_USD and ARENA_LLM_TOTAL_PATH, or neither")
        return cls(path, _env_number(env, "ARENA_LLM_TOTAL_USD", 0.0))

    def _roll(self) -> None:
        self._day = "total"

    def _load(self) -> None:
        self._broken = self._unreadable()

    def _unreadable(self) -> bool:
        try:
            self._refresh()
            return False
        except OSError as e:
            logger.error("%s; no more calls are allowed on it", e)
            return True

    def _refresh(self) -> None:
        """Raises ``OSError`` when the file is damaged or has gone, so ``add`` never writes over it."""
        self._roll()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data["date"] != "total":
                raise ValueError("a daily budget's file")
            usd, tokens = float(data["usd"]), int(data["tokens"])
        except FileNotFoundError:
            if self._usd > 0:
                raise OSError(f"the total LLM budget {self.path} has gone") from None
            return
        except (ValueError, KeyError, TypeError) as e:
            raise OSError(f"the total LLM budget {self.path} can't be read: {e!r}") from None
        self._usd, self._tokens = max(self._usd, usd), max(self._tokens, tokens)

    def exhausted(self) -> bool:
        with self._lock:
            self._broken = self._broken or self._unreadable()
            return self._broken or self._usd >= self.max_usd

    def _save_failed(self) -> None:
        self._broken = True


@dataclass(frozen=True)
class ChatResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: float
    model: str


Transport = Callable[[str, Mapping[str, str], dict, float], dict]


class TransientError(LLMError):
    """A 429, a 5xx or a timeout: worth one more try."""


def urllib_transport(url: str, headers: Mapping[str, str], payload: dict, timeout: float) -> dict:
    """POSTs JSON and returns the decoded JSON reply. Raises ``LLMError``; the message never holds a header."""
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=dict(headers), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        error = TransientError if e.code == 429 or e.code >= 500 else LLMError
        raise error(f"HTTP {e.code} from {url}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise TransientError(f"could not reach {url}: {e}") from None
    except ValueError as e:
        raise LLMError(f"{url} did not answer with JSON: {e}") from None


class AnthropicTransport:
    """The ``Transport`` for the ``anthropic`` provider: one ``messages.create`` call through the official SDK,
    with the request and reply converted to and from the OpenAI chat shape ``LLMClient.chat`` uses.

    System messages go to ``system``. ``max_tokens`` is required by the API (``DEFAULT_MAX_TOKENS`` when the
    caller sets none). ``temperature`` is dropped: the API rejects it on these models. Other ``extra`` keys,
    such as ``thinking``, pass through. ``client`` is only for tests; the SDK's own retries are off because
    ``LLMClient`` retries ``TransientError`` itself."""

    DEFAULT_MAX_TOKENS = 64

    def __init__(self, api_key: str, base_url: str = "https://api.anthropic.com", client: Any = None):
        self._api_key, self._base_url, self._client = api_key, base_url, client

    def _sdk(self) -> Any:
        if self._client is None:
            import anthropic  # imported here so the other providers work without the SDK

            self._client = anthropic.Anthropic(api_key=self._api_key, base_url=self._base_url, max_retries=0)
        return self._client

    def __call__(self, url: str, headers: Mapping[str, str], payload: dict, timeout: float) -> dict:
        try:
            import anthropic
        except ImportError:  # LLMClient checks at construction; this covers a transport built on its own
            raise LLMError("the anthropic provider needs the SDK: pip install anthropic") from None

        request = {k: v for k, v in payload.items() if k not in ("messages", "temperature")}
        request.setdefault("max_tokens", self.DEFAULT_MAX_TOKENS)
        system = [m["content"] for m in payload["messages"] if m["role"] == "system"]
        if system:
            request["system"] = "\n\n".join(system)
        request["messages"] = [m for m in payload["messages"] if m["role"] != "system"]
        try:
            reply = self._sdk().messages.create(timeout=timeout, **request)
        except (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            raise TransientError(f"anthropic: {type(e).__name__}: {str(e)[:200]}") from None
        except anthropic.APIStatusError as e:
            error = TransientError if e.status_code >= 500 or e.status_code in (408, 409) else LLMError
            raise error(f"anthropic: HTTP {e.status_code}: {str(e.message)[:300]}") from None
        except anthropic.APIError as e:
            raise LLMError(f"anthropic: {type(e).__name__}: {str(e)[:200]}") from None
        text = "".join(block.text for block in reply.content if getattr(block, "type", "") == "text")
        usage = reply.usage
        written = getattr(usage, "cache_creation_input_tokens", 0) or 0
        read = getattr(usage, "cache_read_input_tokens", 0) or 0
        # prompt_tokens is what the input is billed as: a cache write costs 1.25x the input price, a read 0.1x
        prompt = usage.input_tokens + round(CACHE_WRITE * written + CACHE_READ * read)
        return {"choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": prompt, "completion_tokens": usage.output_tokens,
                          "cache_creation_input_tokens": written, "cache_read_input_tokens": read}}


class NullTracer:
    """Tracing off. ``tracer_from_env`` returns this when the Langfuse variables aren't all set."""

    enabled = False

    def start_trace(self, trace_id: str, name: str, metadata: Optional[dict] = None) -> None: ...

    def generation(self, trace_id: str, record: dict) -> None: ...

    def flush(self, timeout: float = 5.0) -> None: ...


class LangfuseTracer:
    """Sends one trace per battle, with one generation per call, to Langfuse's OpenTelemetry endpoint
    (``/api/public/otel/v1/traces``, OTLP over HTTP as JSON). Langfuse switched off its older
    ingestion API for traces on 2026-11-16.

    Sending happens on a background thread and never raises into the agent. The first failed send
    is logged as a warning, later ones at debug level."""

    enabled = True

    def __init__(self, public_key: str, secret_key: str, host: str, send: Optional[Callable[[str, dict, dict], None]] = None):
        self._url = host.rstrip("/") + "/api/public/otel/v1/traces"
        token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        self._send = send or self._post
        self._traces: dict[str, tuple[str, dict]] = {}  # battle id -> (trace name, metadata)
        self._queue: queue.Queue = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._warned = False

    @staticmethod
    def _post(url: str, headers: dict, body: dict) -> None:
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=10.0) as response:
            response.read()

    def _enqueue(self, body: dict) -> None:
        self._queue.put(body)
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._run, name="langfuse", daemon=True)
            self._worker.start()

    def _run(self) -> None:
        while True:
            body = self._queue.get()
            try:
                self._send(self._url, self._headers, body)
            except Exception as e:
                (logger.debug if self._warned else logger.warning)("Langfuse send failed: %s", e)
                self._warned = True
            finally:
                self._queue.task_done()

    def start_trace(self, trace_id: str, name: str, metadata: Optional[dict] = None) -> None:
        """Remembers the battle's name and metadata; they go out on each of its generations."""
        self._traces[trace_id] = (name, metadata or {})

    def generation(self, trace_id: str, record: dict) -> None:
        name, metadata = self._traces.get(trace_id, (trace_id, {}))
        meta = record.get("meta") or {}
        attributes = {
            "langfuse.trace.name": name,
            "langfuse.session.id": trace_id,
            **{f"langfuse.trace.metadata.{k}": v for k, v in metadata.items()},
            "langfuse.observation.type": "generation",
            "langfuse.observation.model.name": record.get("model"),
            "langfuse.observation.input": json.dumps(record.get("messages")),
            "langfuse.observation.output": json.dumps(record.get("response")),
            "langfuse.observation.usage_details": json.dumps({
                "input": record.get("prompt_tokens", 0),
                "output": record.get("completion_tokens", 0),
            }),
            "langfuse.observation.cost_details": json.dumps({"total": record.get("cost_usd", 0.0)}),
            "langfuse.observation.metadata.latency_ms": record.get("latency_ms"),
            **{f"langfuse.observation.metadata.{k}": v for k, v in meta.items()},
        }
        if record.get("error"):
            attributes["langfuse.observation.level"] = "ERROR"
            attributes["langfuse.observation.status_message"] = record["error"]
        span = {
            "traceId": _otel_id(trace_id, 32),
            "spanId": uuid.uuid4().hex[:16],
            "name": str(meta.get("role") or record.get("name") or "chat"),
            "kind": 1,
            "startTimeUnixNano": _unix_nanos(record.get("start")),
            "endTimeUnixNano": _unix_nanos(record.get("end")),
            "attributes": [_otel_attribute(k, v) for k, v in attributes.items() if v is not None],
            "status": {"code": 2, "message": record["error"]} if record.get("error") else {"code": 1},
        }
        self._enqueue({"resourceSpans": [{
            "resource": {"attributes": [_otel_attribute("service.name", "pokemon-stockfish-arena")]},
            "scopeSpans": [{"scope": {"name": "arena.llm"}, "spans": [span]}],
        }]})

    def flush(self, timeout: float = 5.0) -> None:
        """Waits for queued spans, up to ``timeout`` seconds."""
        deadline = time.monotonic() + timeout
        while self._queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.01)


def _otel_id(key: str, hex_chars: int) -> str:
    """A stable OpenTelemetry id for ``key``: every call in one battle lands in the same trace."""
    return hashlib.sha256(key.encode()).hexdigest()[:hex_chars]


def _unix_nanos(iso: Optional[str]) -> str:
    when = datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso else datetime.now(timezone.utc)
    return str(int(when.timestamp() * 1_000_000_000))


def _otel_attribute(key: str, value: Any) -> dict:
    if isinstance(value, bool):
        typed = {"boolValue": value}
    elif isinstance(value, int):
        typed = {"intValue": str(value)}
    elif isinstance(value, float):
        typed = {"doubleValue": value}
    else:
        typed = {"stringValue": value if isinstance(value, str) else json.dumps(value)}
    return {"key": key, "value": typed}


def tracer_from_env(env: Optional[Mapping[str, str]] = None) -> NullTracer | LangfuseTracer:
    """A Langfuse tracer when ``LANGFUSE_PUBLIC_KEY``, ``LANGFUSE_SECRET_KEY`` and ``LANGFUSE_HOST`` are all set, else a no-op.
    ``LANGFUSE_BASE_URL``, the name Langfuse's own setup page now uses, works in place of ``LANGFUSE_HOST``."""
    env = os.environ if env is None else env
    public, secret = (env.get(name, "").strip() for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"))
    host = env.get("LANGFUSE_HOST", "").strip() or env.get("LANGFUSE_BASE_URL", "").strip()
    if public and secret and host:
        return LangfuseTracer(public, secret, host)
    return NullTracer()


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


class CodexTransport:
    """The ``Transport`` for the ``codex`` provider: one ``codex exec`` run per call, read-only, in an empty
    folder, with no user config, rules or saved session. The messages go in as one prompt and the agent's
    last message comes back in the OpenAI chat shape.

    Codex wraps every prompt in its own agent instructions (about 18k input tokens a call), so its token
    counts are much larger than the prompt alone. ``base_url`` is the ``codex`` binary to run."""

    def __init__(self, binary: str = "codex", run: Any = None):
        import subprocess

        self._binary, self._run = binary, run or subprocess.run

    def __call__(self, url: str, headers: Mapping[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        import subprocess
        import tempfile

        prompt = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in payload["messages"])
        prompt += "\n\nAnswer directly in your reply. Don't run commands or read files."
        cmd = [self._binary, "exec", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
               "-s", "read-only", "-m", payload["model"], "-c", 'model_reasoning_effort="low"', "--json", "-"]
        with tempfile.TemporaryDirectory(prefix="codex-call-") as folder:
            try:
                done = self._run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=folder)
            except subprocess.TimeoutExpired:
                raise TransientError(f"codex: no reply in {timeout:.0f} s") from None
            except OSError as e:
                raise LLMError(f"codex: couldn't run {self._binary!r}: {e}") from None
        text: Optional[str] = None
        usage: dict[str, Any] = {}
        for line in done.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                text = item.get("text", "")
            elif event.get("type") == "turn.completed":
                usage = event.get("usage") or {}
        if text is None:
            raise TransientError(f"codex: exit {done.returncode}, no reply: {(done.stderr or done.stdout)[-300:]}")
        return {"choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": int(usage.get("input_tokens", 0)),
                          "completion_tokens": int(usage.get("output_tokens", 0)) + int(usage.get("reasoning_output_tokens", 0))}}


class LLMClient:
    """One model on one provider, with a budget, a log and optional tracing.

    ``LLMClient.from_env("deepseek", "deepseek-chat", agent="PokeChamp")`` reads the key and base URL
    from the environment. Call ``start_battle`` when a battle begins (``LLMAgent.reset`` does), so
    the log and trace are per battle."""

    def __init__(
        self,
        provider: str,
        model: str,
        agent: str,
        env: Optional[Mapping[str, str]] = None,
        budget: Optional[DailyBudget] = None,
        log_dir: Optional[str | Path] = None,
        tracer: Optional[NullTracer | LangfuseTracer] = None,
        transport: Optional[Transport] = None,
        price: Optional[Price] = None,
        timeout: float = 120.0,
        retries: int = 1,
        sleep: Callable[[float], None] = time.sleep,
    ):
        env = os.environ if env is None else env
        spec = PROVIDERS.get(provider)
        if spec is None:
            raise LLMConfigError(f"unknown provider {provider!r}; choose from {sorted(PROVIDERS)}")
        self.provider, self.model, self.agent = provider, model, agent
        self.price = price if price is not None else price_for(provider, model)
        self._key = ""
        if spec.key_variable:
            self._key = env.get(spec.key_variable, "").strip()
            if not self._key:
                raise LLMConfigError(f"{spec.key_variable} is not set (put it in .env.local)")
        self.base_url = (env.get(spec.url_variable, "").strip() or spec.default_url).rstrip("/")
        self.log_dir = Path(log_dir or env.get("ARENA_LLM_LOG_DIR", "").strip() or DEFAULT_LOG_DIR)
        if budget is None:
            budget = TotalBudget.from_total_env(env) or DailyBudget.from_env(self.log_dir / f"budget-{_UNSAFE.sub('_', agent)}.json", env)
        self.budget = budget
        self.tracer = tracer if tracer is not None else tracer_from_env(env)
        if transport is None and provider == "anthropic":
            try:
                import anthropic  # noqa: F401
            except ImportError:
                raise LLMConfigError("the anthropic provider needs the SDK: pip install anthropic") from None
        if transport is None:
            if provider == "anthropic":
                transport = AnthropicTransport(self._key, self.base_url)
            elif provider == "codex":
                transport = CodexTransport(self.base_url)
            else:
                transport = urllib_transport
        self.transport = transport
        self.timeout = timeout
        self.retries = retries
        self._sleep = sleep
        self._battle: Optional[str] = None
        self._lock = threading.Lock()
        self._usage: dict[str, dict[str, Any]] = {}

    @classmethod
    def from_env(cls, provider: str, model: str, agent: str, env: Optional[Mapping[str, str]] = None, **kwargs: Any) -> "LLMClient":
        return cls(provider, model, agent, env=env, **kwargs)

    @property
    def budget_exhausted(self) -> bool:
        return self.budget.exhausted()

    def start_battle(self, battle_id: str) -> None:
        """Begins a battle's log and trace."""
        self._battle = battle_id
        self.tracer.start_trace(battle_id, f"{self.agent} {battle_id}", {"agent": self.agent, "model": self.model})

    def pop_usage(self, battle_id: str) -> dict:
        """The calls, tokens and cost a battle has used so far (zeros for an unknown battle), then forgets it."""
        with self._lock:
            return self._usage.pop(battle_id, None) or {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}

    def log_event(self, event: str, data: dict, battle_id: Optional[str] = None) -> None:
        """Writes a non-call line to the battle's log, next to the call lines and under the same lock.
        It has an ``event`` field (such as ``"decision"``) in place of a prompt and a response."""
        record = {"time": _iso_now(), "event": event, "agent": self.agent, "provider": self.provider,
                  "model": self.model, "battle": battle_id or self._battle, **data}
        self._append(record, self.log_path(battle_id))

    def log_path(self, battle_id: Optional[str] = None) -> Path:
        day = datetime.now().date().isoformat()
        name = _UNSAFE.sub("_", battle_id or self._battle or "no-battle").lstrip(".") or "no-battle"
        return self.log_dir / day / f"{name}.jsonl"

    def chat(
        self, messages: Sequence[Mapping[str, str]], *, max_tokens: Optional[int] = None,
        temperature: Optional[float] = None, timeout: Optional[float] = None, meta: Optional[dict] = None,
        **extra: Any,
    ) -> ChatResult:
        """One chat completion. Raises ``BudgetExhausted`` before calling when the day's cap is used up,
        and ``LLMError`` when the provider fails. Every call is logged, failed ones too. ``meta`` goes into
        the log line (a turn number, which search node asked). ``extra`` is passed to the API as is, e.g.
        ``response_format``."""
        if self.budget.exhausted():
            raise BudgetExhausted(
                f"{self.budget.label} used up: ${self.budget.spent_usd:.2f} of ${self.budget.max_usd:.2f}, "
                f"{self.budget.spent_tokens} of {self.budget.max_tokens} tokens"
            )
        payload: dict[str, Any] = {"model": self.model, "messages": list(messages), **extra}
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if temperature is not None:
            payload["temperature"] = temperature
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        url = f"{self.base_url}/chat/completions"

        start_wall, started = _iso_now(), time.monotonic()
        record: dict[str, Any] = {
            "time": start_wall, "start": start_wall, "agent": self.agent, "provider": self.provider, "model": self.model,
            "battle": self._battle, "messages": list(messages), "meta": meta or {},
        }
        try:
            data = self._send(url, headers, payload, timeout or self.timeout)
            text = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens", _estimate_tokens(json.dumps(list(messages)))))
            completion_tokens = int(usage.get("completion_tokens", _estimate_tokens(text)))
        except (KeyError, IndexError, TypeError, ValueError) as e:
            record.update(response=None, error=f"unreadable reply: {e!r}")
            self._record(record, started)
            raise LLMError(f"{self.provider} replied in an unexpected shape: {e!r}") from None
        except LLMError as e:
            record.update(response=None, error=str(e))
            self._record(record, started)
            raise
        cost = self.price.cost(prompt_tokens, completion_tokens)
        self.budget.add(cost, prompt_tokens + completion_tokens)
        record.update(response=text, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, cost_usd=cost)
        latency = self._record(record, started)
        return ChatResult(text, prompt_tokens, completion_tokens, cost, latency, self.model)

    def _send(self, url: str, headers: Mapping[str, str], payload: dict, timeout: float) -> dict:
        attempt = 0
        while True:
            try:
                return self.transport(url, headers, payload, timeout)
            except TransientError:
                if attempt >= self.retries:
                    raise
                attempt += 1
                self._sleep(min(2.0 * attempt, 10.0))

    def _record(self, record: dict, started: float) -> float:
        latency = (time.monotonic() - started) * 1000
        record.update(end=_iso_now(), latency_ms=round(latency, 1))
        record.setdefault("prompt_tokens", 0)
        record.setdefault("completion_tokens", 0)
        record.setdefault("cost_usd", 0.0)
        self._append(record, self.log_path())
        with self._lock:
            usage = self._usage.setdefault(
                self._battle or "no-battle", {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0})
            usage["calls"] += 1
            usage["prompt_tokens"] += record["prompt_tokens"]
            usage["completion_tokens"] += record["completion_tokens"]
            usage["cost_usd"] += record["cost_usd"]
        self.tracer.generation(self._battle or "no-battle", record)
        return latency

    def _append(self, record: dict, path: Path) -> None:
        try:
            with self._lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "ab", buffering=0) as f:  # one write, so two agents' lines in one file never mix
                    f.write((json.dumps(record) + "\n").encode())
        except OSError as e:
            logger.error("Couldn't write the LLM log %s: %s", path, e)


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class LLMAgent(BaseAgent):
    """A ``BaseAgent`` that decides with an LLM and plays a fallback when it can't.

    Subclass it and write ``decide(state)``, calling ``self.llm.chat`` as often as it likes::

        class PokeChampAgent(LLMAgent):
            def __init__(self):
                super().__init__("PokeChamp", LLMClient.from_env("deepseek", "deepseek-chat", agent="PokeChamp"))

            def decide(self, state):
                answer = self.llm.chat([{"role": "user", "content": describe(state)}], meta={"turn": state.turn_number})
                return parse_action(answer.text, state)

    A decision goes to the fallback when ``chat`` raises ``LLMError`` (budget used up, provider down)
    or the budget is already gone. ``fallback_used`` then stays True until the next battle's ``reset``.
    ``arena.remote`` reports it to the server, which leaves that battle off the agent's board.
    """

    def __init__(self, name: str, llm: LLMClient, fallback: Optional[BaseAgent] = None):
        super().__init__(name)
        self.llm = llm
        self._fallback = fallback
        self.fallback_used = False
        self._battle_id = ""
        self.fallback_reasons: dict[str, str] = {}  # battle id -> why the first fallback decision happened

    @property
    def fallback(self) -> BaseAgent:
        if self._fallback is None:
            from arena.runner import load_agent_from_path

            self._fallback = load_agent_from_path("v0-heuristic")
        return self._fallback

    def reset(self, battle_id: str) -> None:
        self.fallback_used = False
        self._battle_id = battle_id
        self.llm.start_battle(battle_id)
        self.fallback.reset(battle_id)

    def llm_battle_summary(self, battle_id: str) -> dict:
        """What ``arena.run --results-jsonl`` records for a finished battle: whether the agent played its
        fallback (and why) and the LLM calls, tokens and cost it used. Forgets the battle's counts."""
        reason = self.fallback_reasons.pop(battle_id, None)
        pop_usage = getattr(self.llm, "pop_usage", None)
        usage = pop_usage(battle_id) if pop_usage else {}
        return {
            "llm_fallback": reason is not None,
            "llm_fallback_reason": reason,
            "llm_calls": usage.get("calls", 0),
            "llm_prompt_tokens": usage.get("prompt_tokens", 0),
            "llm_completion_tokens": usage.get("completion_tokens", 0),
            "llm_cost_usd": round(usage.get("cost_usd", 0.0), 6),
        }

    def decide(self, state: BattleState) -> Action:
        raise NotImplementedError

    def choose_action(self, state: BattleState) -> Action:
        if self.llm.budget_exhausted:
            return self._play_fallback(state, f"{getattr(getattr(self.llm, 'budget', None), 'label', 'budget')} used up")
        try:
            return self.decide(state)
        except LLMError as e:
            return self._play_fallback(state, str(e))

    def _play_fallback(self, state: BattleState, reason: str) -> Action:
        if not self.fallback_used:
            logger.warning("%s is playing its fallback for this battle: %s", self.name, reason)
        self.fallback_used = True
        self.fallback_reasons.setdefault(self._battle_id, reason)
        return self.fallback.choose_action(state)
