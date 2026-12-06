import json
import threading
from datetime import date

import pytest

from arena import llm
from arena.envfile import load_env_file, parse_env_text
from pkmn_engine.agent import BaseAgent


def reply(text="ok", prompt=100, completion=50):
    return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


class FakeTransport:
    """Stands in for the network. Each call takes the next scripted reply, or raises it."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, headers, payload, timeout):
        self.calls.append((url, dict(headers), payload, timeout))
        item = self.replies.pop(0) if self.replies else reply()
        if isinstance(item, Exception):
            raise item
        return item


class Day:
    def __init__(self, day=date(2026, 11, 11)):
        self.day = day

    def __call__(self):
        return self.day


def client(tmp_path, transport=None, provider="deepseek", model="deepseek-chat", env=None, **kwargs):
    env = {"DEEPSEEK_API_KEY": "sk-secret", "MISTRAL_API_KEY": "mk-secret", "NVIDIA_API_KEY": "nv-secret", **(env or {})}
    kwargs.setdefault("budget", llm.DailyBudget(tmp_path / "budget.json"))
    return llm.LLMClient(provider, model, "PokeChamp", env=env, log_dir=tmp_path / "logs", transport=transport or FakeTransport(),
                         sleep=lambda s: None, **kwargs)


def test_chat_returns_the_text_tokens_and_cost(tmp_path):
    transport = FakeTransport(reply("e4", prompt=1_000_000, completion=500_000))
    result = client(tmp_path, transport).chat([{"role": "user", "content": "move?"}], max_tokens=20, temperature=0.2)
    assert result.text == "e4" and (result.prompt_tokens, result.completion_tokens) == (1_000_000, 500_000)
    assert result.cost_usd == pytest.approx(0.30 + 0.5 * 1.10)
    url, headers, payload, timeout = transport.calls[0]
    assert url == "https://api.deepseek.com/chat/completions"
    assert headers["Authorization"] == "Bearer sk-secret"
    assert payload == {"model": "deepseek-chat", "messages": [{"role": "user", "content": "move?"}], "max_tokens": 20, "temperature": 0.2}


@pytest.mark.parametrize("provider, model, key_variable, base", [
    ("nvidia", "meta/llama-3.1-70b-instruct", "NVIDIA_API_KEY", "https://integrate.api.nvidia.com/v1"),
    ("mistral", "mistral-small-latest", "MISTRAL_API_KEY", "https://api.mistral.ai/v1"),
    ("deepseek", "deepseek-chat", "DEEPSEEK_API_KEY", "https://api.deepseek.com"),
])
def test_each_provider_reads_its_key_and_url_from_the_environment(tmp_path, provider, model, key_variable, base):
    transport = FakeTransport()
    client(tmp_path, transport, provider, model).chat([])
    assert transport.calls[0][0] == base + "/chat/completions"
    assert transport.calls[0][1]["Authorization"].startswith("Bearer ")

    other = FakeTransport()
    prefix = key_variable.removesuffix("_API_KEY")
    client(tmp_path, other, provider, model, env={f"{prefix}_BASE_URL": "http://proxy.local/v9/"}).chat([])
    assert other.calls[0][0] == "http://proxy.local/v9/chat/completions"


def test_ollama_needs_no_key_and_is_free(tmp_path):
    transport = FakeTransport(reply(prompt=10, completion=5))
    result = client(tmp_path, transport, "ollama", "llama3.1:8b").chat([])
    assert result.cost_usd == 0
    assert transport.calls[0][0] == "http://localhost:11434/v1/chat/completions"
    assert "Authorization" not in transport.calls[0][1]
    other = FakeTransport()
    client(tmp_path, other, "ollama", "x", env={"OLLAMA_BASE_URL": "http://mac.local:11434/v1"}).chat([])
    assert other.calls[0][0] == "http://mac.local:11434/v1/chat/completions"


def test_a_missing_key_or_unknown_model_fails_at_start_up(tmp_path):
    with pytest.raises(llm.LLMConfigError, match="DEEPSEEK_API_KEY"):
        llm.LLMClient("deepseek", "deepseek-chat", "A", env={}, log_dir=tmp_path)
    with pytest.raises(llm.LLMConfigError, match="no price"):
        client(tmp_path, provider="deepseek", model="deepseek-v9-ultra")
    with pytest.raises(llm.LLMConfigError, match="unknown provider"):
        client(tmp_path, provider="openai", model="gpt")
    # A price passed in makes an unlisted paid model usable, and the free tiers never need one
    assert client(tmp_path, provider="deepseek", model="deepseek-v9-ultra", price=llm.Price(1, 2)).price == llm.Price(1, 2)
    assert client(tmp_path, provider="nvidia", model="anything-at-all").price == llm.FREE


def test_the_daily_dollar_cap_stops_calls_and_survives_a_restart(tmp_path):
    transport = FakeTransport(*[reply(prompt=1_000_000, completion=0)] * 10)  # $0.30 each
    path = tmp_path / "budget.json"
    first = client(tmp_path, transport, budget=llm.DailyBudget(path, max_usd=0.50, max_tokens=0))
    first.chat([])
    assert not first.budget_exhausted
    first.chat([])  # crosses the cap: this call finishes
    assert first.budget_exhausted
    with pytest.raises(llm.BudgetExhausted, match="daily budget"):
        first.chat([])
    assert len(transport.calls) == 2

    restarted = client(tmp_path, transport, budget=llm.DailyBudget(path, max_usd=0.50, max_tokens=0))
    assert restarted.budget_exhausted
    with pytest.raises(llm.BudgetExhausted):
        restarted.chat([])


def test_a_free_tier_is_limited_by_tokens(tmp_path):
    transport = FakeTransport(*[reply(prompt=600, completion=0)] * 5)
    budget = llm.DailyBudget(tmp_path / "b.json", max_usd=2.0, max_tokens=1000)
    free = client(tmp_path, transport, "nvidia", "llama", budget=budget)
    free.chat([])
    assert budget.spent_tokens == 600 and budget.spent_usd == 0
    free.chat([])
    with pytest.raises(llm.BudgetExhausted):
        free.chat([])


def test_the_budget_starts_again_the_next_day(tmp_path):
    day = Day()
    budget = llm.DailyBudget(tmp_path / "b.json", max_usd=1.0, max_tokens=0, today=day)
    budget.add(1.5, 10)
    assert budget.exhausted()
    day.day = date(2026, 11, 12)
    assert not budget.exhausted() and budget.spent_usd == 0
    budget.add(0.25, 5)
    assert json.loads((tmp_path / "b.json").read_text()) == {"date": "2026-11-12", "usd": 0.25, "tokens": 5}


def test_processes_sharing_a_budget_file_add_up_and_share_the_cap(tmp_path):
    path = tmp_path / "b.json"
    first = llm.DailyBudget(path, max_usd=1.0, max_tokens=0)
    second = llm.DailyBudget(path, max_usd=1.0, max_tokens=0)  # another process, same file
    first.add(0.25, 10)
    second.add(0.5, 20)
    first.add(0.125, 5)
    assert json.loads(path.read_text())["usd"] == pytest.approx(0.875)
    assert json.loads(path.read_text())["tokens"] == 35
    assert not second.exhausted()
    first.add(0.25, 1)
    assert second.exhausted()  # the other process's spend counts against this one's cap


def test_parallel_threads_never_lose_a_save(tmp_path):
    budget = llm.DailyBudget(tmp_path / "b.json", max_usd=0, max_tokens=0)
    threads = [threading.Thread(target=lambda: [budget.add(0.01, 1) for _ in range(50)]) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert json.loads((tmp_path / "b.json").read_text())["tokens"] == 200
    assert not list(tmp_path.glob("*.tmp"))


def test_zero_turns_a_cap_off(tmp_path):
    budget = llm.DailyBudget(tmp_path / "b.json", max_usd=0, max_tokens=0)
    budget.add(1000.0, 10**9)
    assert not budget.exhausted()


def test_budget_defaults_and_overrides_come_from_the_environment(tmp_path):
    assert (llm.DailyBudget.from_env(tmp_path / "a.json", {}).max_usd, llm.DailyBudget.from_env(tmp_path / "a.json", {}).max_tokens) == (
        2.0, 2_000_000)
    budget = llm.DailyBudget.from_env(tmp_path / "b.json", {"ARENA_LLM_DAILY_USD": "0.5", "ARENA_LLM_DAILY_TOKENS": "1234"})
    assert (budget.max_usd, budget.max_tokens) == (0.5, 1234)
    with pytest.raises(llm.LLMConfigError):
        llm.DailyBudget.from_env(tmp_path / "c.json", {"ARENA_LLM_DAILY_USD": "lots"})
    with pytest.raises(llm.LLMConfigError):
        llm.DailyBudget.from_env(tmp_path / "c.json", {"ARENA_LLM_DAILY_USD": "-1"})


def test_an_unwritable_budget_file_does_not_crash_a_paid_call(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    budget = llm.DailyBudget(blocker / "budget.json", max_usd=1.0, max_tokens=0)  # its parent is a file
    c = client(tmp_path, FakeTransport(reply(prompt=1_000_000, completion=0)), budget=budget)
    assert c.chat([]).text == "ok"
    assert budget.spent_usd == pytest.approx(0.30)


def test_a_broken_budget_file_counts_as_a_fresh_day(tmp_path):
    path = tmp_path / "b.json"
    path.write_text("not json")
    assert llm.DailyBudget(path).spent_usd == 0


def test_every_call_is_logged_per_battle(tmp_path):
    c = client(tmp_path, FakeTransport(reply("e4", 100, 50), llm.LLMError("HTTP 400: bad")))
    c.start_battle("battle-gen9randombattlelongtimer-7")
    c.chat([{"role": "user", "content": "prompt"}], meta={"turn": 3})
    with pytest.raises(llm.LLMError):
        c.chat([{"role": "user", "content": "again"}])
    c.start_battle("battle-gen9randombattlelongtimer-8")
    c.chat([{"role": "user", "content": "other battle"}])

    files = sorted((tmp_path / "logs").glob("*/*.jsonl"))
    assert [f.name for f in files] == ["battle-gen9randombattlelongtimer-7.jsonl", "battle-gen9randombattlelongtimer-8.jsonl"]
    ok, failed = [json.loads(line) for line in files[0].read_text().splitlines()]
    assert ok["messages"] == [{"role": "user", "content": "prompt"}] and ok["response"] == "e4"
    assert (ok["prompt_tokens"], ok["completion_tokens"], ok["meta"]) == (100, 50, {"turn": 3})
    assert ok["cost_usd"] == pytest.approx(100 * 0.30e-6 + 50 * 1.10e-6)
    assert ok["latency_ms"] >= 0 and ok["agent"] == "PokeChamp" and ok["model"] == "deepseek-chat"
    assert failed["response"] is None and "HTTP 400" in failed["error"]
    assert "sk-secret" not in "".join(f.read_text() for f in files)


def test_the_log_directory_can_be_set_in_the_environment(tmp_path):
    other = tmp_path / "elsewhere"
    c = llm.LLMClient("ollama", "x", "A", env={"ARENA_LLM_LOG_DIR": str(other)}, transport=FakeTransport())
    assert c.log_dir == other
    assert c.budget.path == other / "budget-A.json"
    assert llm.LLMClient("ollama", "x", "A", env={}, transport=FakeTransport()).log_dir.as_posix() == "logs/llm"


def test_a_battle_id_cannot_escape_the_log_directory(tmp_path):
    c = client(tmp_path)
    c.start_battle("../../etc/passwd")
    c.chat([])
    assert [p.name for p in (tmp_path / "logs").glob("*/*.jsonl")] == ["_.._etc_passwd.jsonl"]


def test_a_transient_failure_is_retried_once(tmp_path):
    transport = FakeTransport(llm.TransientError("HTTP 429"), reply("fine"))
    assert client(tmp_path, transport).chat([]).text == "fine"
    assert len(transport.calls) == 2

    failing = FakeTransport(llm.TransientError("HTTP 503"), llm.TransientError("HTTP 503"))
    with pytest.raises(llm.TransientError):
        client(tmp_path, failing).chat([])
    assert len(failing.calls) == 2

    hard = FakeTransport(llm.LLMError("HTTP 401"), reply())
    with pytest.raises(llm.LLMError):
        client(tmp_path, hard).chat([])
    assert len(hard.calls) == 1


def test_an_unreadable_reply_is_an_llm_error_and_costs_nothing(tmp_path):
    budget = llm.DailyBudget(tmp_path / "b.json")
    c = client(tmp_path, FakeTransport({"oops": True}), budget=budget)
    with pytest.raises(llm.LLMError, match="unexpected shape"):
        c.chat([])
    assert budget.spent_tokens == 0


def test_missing_usage_is_estimated(tmp_path):
    budget = llm.DailyBudget(tmp_path / "b.json")
    c = client(tmp_path, FakeTransport({"choices": [{"message": {"content": "x" * 40}}]}), budget=budget)
    result = c.chat([{"role": "user", "content": "y" * 80}])
    assert result.completion_tokens == 10 and result.prompt_tokens > 0 and budget.spent_tokens > 0


class Recorder:
    def __init__(self):
        self.events = []

    def __call__(self, url, headers, body):
        self.events.append((url, headers, body))


def test_tracing_is_off_unless_all_three_langfuse_variables_are_set():
    assert isinstance(llm.tracer_from_env({}), llm.NullTracer)
    both = {"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"}
    assert isinstance(llm.tracer_from_env(both), llm.NullTracer)
    assert isinstance(llm.tracer_from_env({**both, "LANGFUSE_HOST": ""}), llm.NullTracer)
    assert isinstance(llm.tracer_from_env({**both, "LANGFUSE_HOST": "https://cloud.langfuse.com"}), llm.LangfuseTracer)
    assert isinstance(llm.tracer_from_env({**both, "LANGFUSE_BASE_URL": "https://cloud.langfuse.com"}), llm.LangfuseTracer)
    null = llm.NullTracer()
    null.start_trace("t", "n")
    null.generation("t", {})
    null.flush()


def test_langfuse_gets_a_trace_per_battle_and_a_generation_per_call(tmp_path):
    sent = Recorder()
    tracer = llm.LangfuseTracer("pk", "sk", "https://cloud.langfuse.com/", send=sent)
    c = client(tmp_path, FakeTransport(reply("e4", 10, 5), llm.LLMError("HTTP 400")), tracer=tracer)
    c.start_battle("battle-1")
    c.chat([{"role": "user", "content": "p"}])
    with pytest.raises(llm.LLMError):
        c.chat([])
    tracer.flush()

    spans = [body["resourceSpans"][0]["scopeSpans"][0]["spans"][0] for _url, _headers, body in sent.events]
    assert len(spans) == 2  # one per call; the battle's trace has no span of its own
    url, headers, _body = sent.events[0]
    assert url == "https://cloud.langfuse.com/api/public/otel/v1/traces"
    assert headers["Authorization"] == "Basic cGs6c2s="
    attributes = [{a["key"]: next(iter(a["value"].values())) for a in span["attributes"]} for span in spans]
    assert spans[0]["traceId"] == spans[1]["traceId"] and len(spans[0]["traceId"]) == 32
    assert attributes[0]["langfuse.trace.name"] == attributes[1]["langfuse.trace.name"]
    assert attributes[0]["langfuse.observation.type"] == "generation"
    assert json.loads(attributes[0]["langfuse.observation.output"]) == "e4"
    assert json.loads(attributes[0]["langfuse.observation.usage_details"]) == {"input": 10, "output": 5}
    assert int(spans[0]["endTimeUnixNano"]) >= int(spans[0]["startTimeUnixNano"])
    assert attributes[1]["langfuse.observation.level"] == "ERROR" and spans[1]["status"]["code"] == 2


def test_a_langfuse_failure_never_reaches_the_agent(tmp_path):
    def broken(url, headers, body):
        raise OSError("no network")

    tracer = llm.LangfuseTracer("pk", "sk", "https://x", send=broken)
    c = client(tmp_path, tracer=tracer)
    c.start_battle("battle-1")
    assert c.chat([]).text == "ok"
    tracer.flush()


class Stub(BaseAgent):
    def __init__(self):
        super().__init__("Stub")
        self.resets = []

    def reset(self, battle_id):
        self.resets.append(battle_id)

    def choose_action(self, state):
        return "fallback-move"


class Thinker(llm.LLMAgent):
    def decide(self, state):
        return self.llm.chat([{"role": "user", "content": state}]).text


def test_an_llm_agent_plays_its_own_decision_while_the_budget_lasts(tmp_path):
    agent = Thinker("T", client(tmp_path, FakeTransport(reply("llm-move"))), fallback=Stub())
    agent.reset("battle-1")
    assert agent.choose_action("state") == "llm-move"
    assert agent.fallback_used is False and agent.fallback.resets == ["battle-1"]


def test_an_exhausted_budget_plays_the_fallback_and_marks_the_battle(tmp_path):
    transport = FakeTransport()
    budget = llm.DailyBudget(tmp_path / "b.json", max_usd=1.0, max_tokens=0)
    budget.add(1.0, 1)
    agent = Thinker("T", client(tmp_path, transport, budget=budget), fallback=Stub())
    agent.reset("battle-1")
    assert agent.choose_action("s") == "fallback-move"
    assert agent.fallback_used is True and transport.calls == []
    # The mark stays for the rest of the battle and is cleared by the next one
    assert agent.choose_action("s") == "fallback-move"
    agent.reset("battle-2")
    assert agent.fallback_used is False


def test_a_failed_call_plays_the_fallback_for_that_decision(tmp_path):
    agent = Thinker("T", client(tmp_path, FakeTransport(llm.LLMError("HTTP 500"), reply("llm-move"))), fallback=Stub())
    agent.reset("battle-1")
    assert agent.choose_action("s") == "fallback-move"
    assert agent.fallback_used is True
    assert agent.choose_action("s") == "llm-move"


def test_the_default_fallback_is_the_heuristic_bot(tmp_path):
    agent = Thinker("T", client(tmp_path))
    assert type(agent.fallback).__name__ == "HeuristicBot"
    with pytest.raises(NotImplementedError):
        llm.LLMAgent("x", client(tmp_path)).decide(None)


def test_env_files_are_parsed_and_never_override_the_shell(tmp_path):
    text = "# comment\nFOO=bar\nexport BAZ='quoted value'\nQUX=\"dq\"  \nTRAIL=value # note\nEMPTY=\nnot a line\n"
    assert parse_env_text(text) == {"FOO": "bar", "BAZ": "quoted value", "QUX": "dq", "TRAIL": "value", "EMPTY": ""}
    path = tmp_path / ".env.local"
    path.write_text("FOO=from-file\nNEW=1\nEMPTY=\n")
    environ = {"FOO": "from-shell"}
    assert load_env_file(path, environ) == ["NEW"]
    assert environ == {"FOO": "from-shell", "NEW": "1"}
    assert load_env_file(path, environ, override=True) == ["FOO", "NEW"]
    assert environ["FOO"] == "from-file"
    assert load_env_file(tmp_path / "missing", {}) == []


class FakeAnthropic:
    """Stands in for ``anthropic.Anthropic``: ``messages.create`` takes the next scripted reply or raises it."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.messages = self

    def create(self, **kwargs):
        from types import SimpleNamespace as NS

        self.calls.append(kwargs)
        item = self.replies.pop(0) if self.replies else NS(content=[NS(type="text", text="57")], usage=NS(input_tokens=10, output_tokens=2))
        if isinstance(item, Exception):
            raise item
        return item


def test_the_anthropic_provider_sends_through_the_sdk_and_prices_the_call(tmp_path):
    from types import SimpleNamespace as NS

    fake = FakeAnthropic(NS(content=[NS(type="thinking", text="hm"), NS(type="text", text="6"), NS(type="text", text="3")],
                            usage=NS(input_tokens=1_000_000, output_tokens=500_000, cache_creation_input_tokens=None, cache_read_input_tokens=0)))
    transport = llm.AnthropicTransport("ak-secret", client=fake)
    c = client(tmp_path, transport, provider="anthropic", model="claude-sonnet-5-5", env={"ANTHROPIC_API_KEY": "ak-secret"})
    result = c.chat([{"role": "system", "content": "be brief"}, {"role": "user", "content": "score?"}],
                    max_tokens=16, temperature=0.7, thinking={"type": "between_tools"})
    assert result.text == "63"  # thinking blocks are not part of the answer
    assert result.cost_usd == pytest.approx(2.0 + 0.5 * 10.0)
    (sent,) = fake.calls
    assert "temperature" not in sent  # the API rejects it
    assert sent["system"] == "be brief" and sent["messages"] == [{"role": "user", "content": "score?"}]
    assert sent["max_tokens"] == 16 and sent["thinking"] == {"type": "between_tools"} and sent["model"] == "claude-sonnet-5-5"


def test_the_anthropic_provider_needs_a_key_and_a_default_max_tokens(tmp_path):
    with pytest.raises(llm.LLMConfigError, match="ANTHROPIC_API_KEY"):
        client(tmp_path, provider="anthropic", model="claude-haiku-5-5", env={"ANTHROPIC_API_KEY": ""})
    fake = FakeAnthropic()
    c = client(tmp_path, llm.AnthropicTransport("k", client=fake), provider="anthropic", model="claude-haiku-5-5",
               env={"ANTHROPIC_API_KEY": "k"})
    c.chat([{"role": "user", "content": "x"}])
    assert fake.calls[0]["max_tokens"] == llm.AnthropicTransport.DEFAULT_MAX_TOKENS


def test_anthropic_errors_map_to_transient_or_final(tmp_path):
    import anthropic
    try:
        import httpx2 as httpx  # the SDK's own HTTP library since 2.x
    except ImportError:
        import httpx

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    rate = anthropic.RateLimitError("slow down", response=httpx.Response(429, request=request), body=None)
    bad = anthropic.BadRequestError("temperature is not allowed", response=httpx.Response(400, request=request), body=None)
    fake = FakeAnthropic(rate, rate, bad)
    transport = llm.AnthropicTransport("k", client=fake)
    messages = {"messages": [{"role": "user", "content": "x"}]}
    c = client(tmp_path, transport, provider="anthropic", model="claude-haiku-5-5", env={"ANTHROPIC_API_KEY": "k"})
    with pytest.raises(llm.TransientError):  # one retry, then the second 429 gets through
        c.chat(messages["messages"])
    with pytest.raises(llm.LLMError) as e:
        c.chat(messages["messages"])
    assert not isinstance(e.value, llm.TransientError) and "HTTP 400" in str(e.value)


def test_price_from_env_needs_both_prices():
    from arena.llm import LLMConfigError, Price, price_from_env
    assert price_from_env({}) is None
    assert price_from_env({"POKECHAMP_PRICE_IN": "0.1", "POKECHAMP_PRICE_OUT": "0.4"}) == Price(0.1, 0.4)
    with pytest.raises(LLMConfigError, match="POKECHAMP_PRICE_OUT"):
        price_from_env({"POKECHAMP_PRICE_IN": "0.1"})
    with pytest.raises(LLMConfigError, match="POKECHAMP_PRICE_IN"):
        price_from_env({"POKECHAMP_PRICE_OUT": "0.4"})


def test_cached_input_is_priced_at_the_cache_multipliers():
    from types import SimpleNamespace as NS

    fake = FakeAnthropic(NS(content=[NS(type="text", text="5")],
                            usage=NS(input_tokens=100, output_tokens=1, cache_creation_input_tokens=1000, cache_read_input_tokens=10_000)))
    reply = llm.AnthropicTransport("k", client=fake)("", {}, {"messages": [{"role": "user", "content": "x"}]}, 5.0)
    assert reply["usage"]["prompt_tokens"] == 100 + 1250 + 1000  # writes at 1.25x, reads at 0.1x
    assert (reply["usage"]["cache_creation_input_tokens"], reply["usage"]["cache_read_input_tokens"]) == (1000, 10_000)


def test_codex_transport_reads_the_last_agent_message_and_usage(tmp_path):
    from types import SimpleNamespace

    from arena.llm import CodexTransport

    seen = {}

    def run(cmd, input, **kwargs):
        seen.update(cmd=cmd, input=input)
        out = "\n".join([
            '{"type":"turn.started"}',
            '{"type":"item.completed","item":{"type":"agent_message","text":"earthquake"}}',
            '{"type":"turn.completed","usage":{"input_tokens":100,"output_tokens":3,"reasoning_output_tokens":2}}',
        ])
        return SimpleNamespace(stdout=out, stderr="", returncode=0)

    reply = CodexTransport(run=run)("", {}, {"model": "m", "messages": [{"role": "user", "content": "pick"}]}, 5)
    assert reply["choices"][0]["message"]["content"] == "earthquake"
    assert reply["usage"] == {"prompt_tokens": 100, "completion_tokens": 5}
    assert "-s" in seen["cmd"] and "read-only" in seen["cmd"] and "pick" in seen["input"]


def test_codex_transport_with_no_reply_is_a_transient_error():
    from types import SimpleNamespace

    import pytest

    from arena.llm import CodexTransport, TransientError

    run = lambda cmd, input, **kwargs: SimpleNamespace(stdout="", stderr="boom", returncode=1)
    with pytest.raises(TransientError):
        CodexTransport(run=run)("", {}, {"model": "m", "messages": []}, 5)
