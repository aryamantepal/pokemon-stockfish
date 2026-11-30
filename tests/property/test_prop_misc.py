"""Properties of the small parsers and helpers: env files, A/B configs, PokeChamp's score parser, replays, accounts."""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from hypothesis import assume, given, settings, strategies as st

from agents.pokechamp.prompts import parse_score
from agents.pokechamp.search import mixed_reduce
from arena.ab import parse_config
from arena.accounts import LEAGUES, load_accounts
from arena.bots import to_id
from arena.envfile import load_env_file, parse_env_text
from arena.remote_agents import REMOTE_AGENTS, find_remote_agent, secret_variable
from arena.replay import _clean, showdown_species
from arena.serve import describe_result

identifier = st.from_regex(r"[A-Za-z_][A-Za-z0-9_]{0,12}", fullmatch=True)


@given(st.dictionaries(identifier, st.from_regex(r"[A-Za-z0-9./:_-]{1,20}", fullmatch=True), max_size=6))
def test_env_file_round_trips_plain_values_and_never_overrides_the_shell(values):
    text = "\n".join(f"{k}={v}" for k, v in values.items())
    assert parse_env_text(text) == values
    quoted = "\n".join(f'export {k} = "{v} # kept"' for k, v in values.items())
    assert parse_env_text(quoted) == {k: f"{v} # kept" for k, v in values.items()}
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "env"
        f.write_text(text)
        env = {k: "shell" for k in list(values)[:1]}
        loaded = load_env_file(f, environ=env)
        assert all(env[k] == v for k, v in values.items() if k not in list(values)[:1])
        assert all(env[k] == "shell" for k in list(values)[:1]) and set(loaded) == set(values) - set(list(values)[:1])


@given(st.text(max_size=200))
def test_env_parser_never_raises_and_only_yields_identifiers(text):
    assert all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) for k in parse_env_text(text))


@given(st.from_regex(r"[\w.\-]{1,10}", fullmatch=True), st.from_regex(r"[a-z\-]{0,8}", fullmatch=True), st.lists(st.tuples(identifier, st.from_regex(r"[a-z0-9]{0,5}", fullmatch=True)), max_size=3))
def test_ab_config_round_trips(name, agent, env):
    text = name + (f"={agent}" if agent else "") + (":" + ",".join(f"{k}={v}" for k, v in env) if env else "")
    c = parse_config(text, "default-agent")
    assert c.name == name and c.agent == (agent or "default-agent") and c.env == tuple(env)


@given(st.text(max_size=20))
def test_ab_config_rejects_or_parses_never_crashes(text):
    try:
        c = parse_config(text, "x")
    except ValueError:
        return
    assert re.fullmatch(r"[\w.\-]+", c.name)


@given(st.text(max_size=40))
def test_parse_score_is_a_probability_and_never_raises(text):
    assert 0.0 <= parse_score(text) <= 1.0


@given(st.floats(0, 100, allow_nan=False))
def test_parse_score_reads_a_percentage_or_a_fraction(x):
    x = round(x, 6)
    s = parse_score(f"{x:.6f}")  # plain decimals, as the prompt asks; 'e-05' notation is not parsed (not a realistic reply)
    assert math_close(s, min(1.0, x / 100 if x >= 1 else x))


def math_close(a, b):
    return abs(a - b) < 1e-9


@given(st.floats(0, 1), st.lists(st.floats(-1, 1), min_size=1, max_size=6))
def test_mixed_reduce_lies_between_the_worst_reply_and_the_mean(lam, values):
    r = mixed_reduce(lam)(values)
    assert min(values) - 1e-9 <= r <= sum(values) / len(values) + 1e-9
    assert mixed_reduce(1.0)(values) == min(values)


@given(st.text(max_size=40))
def test_replay_text_cleaning_removes_protocol_breakers(text):
    c = _clean(text)
    assert "|" not in c and "\n" not in c and "\r" not in c and c == c.strip()


@given(st.sampled_from(["P1", "P2"]), st.sampled_from(["Cinderace", "Mr. Mime", "Landorus-Therian"]))
def test_bug_31_a_species_label_loses_its_owner_prefix_once(owner, species):
    """#31 (0518ef2): the log printed "Red's Red's Pikachu"; a species label is the species with at most one owner tag."""
    assert showdown_species(f"{owner}-{species}") == species and showdown_species(species) == species


@given(st.fixed_dictionaries({"bot": st.text(max_size=8), "outcome": st.sampled_from(["won", "lost", "tied"]), "opponent": st.text(max_size=8),
                              "turns": st.integers(0, 99), "battle": st.text(max_size=8)},
                             optional={"timeouts": st.integers(0, 4), "random_moves": st.integers(0, 9), "forfeited": st.booleans()}))
def test_describe_result_mentions_every_non_zero_clock_count(record):
    line = describe_result(record)
    assert record["bot"] in line and record["outcome"] in line
    if record.get("timeouts"):
        assert "missed deadline" in line
    assert ("forfeited" in line) == bool(record.get("forfeited"))


def test_remote_agent_roster_is_well_formed():
    for a in REMOTE_AGENTS:
        assert a.name.isalnum() and not a.name[-1].isdigit() and len(a.name) <= 18 - 3  # room for a copy number
        assert find_remote_agent(a.name.upper()) == a and re.fullmatch(r"ARENA_SECRET_[A-Z0-9]+", secret_variable(a.name))
        assert a.formats and len(set(a.formats)) == len(a.formats)


# --- accounts: Python's reader against the JavaScript store's (deploy/arena-accounts.js) --------------------------------

hash64 = st.one_of(st.from_regex(r"[0-9a-f]{64}", fullmatch=True), st.from_regex(r"[0-9a-f]{63}", fullmatch=True),
                   st.from_regex(r"[0-9A-Z]{64}", fullmatch=True), st.from_regex(r"[g-z]{64}", fullmatch=True))
rows = st.fixed_dictionaries({"league": st.sampled_from([*LEAGUES, "x", ""]), "tokenHash": hash64})
store_docs = st.fixed_dictionaries({"version": st.sampled_from([1, 1, 2]),
                                    "accounts": st.dictionaries(st.sampled_from(["ann", "bob", "Ann", "a b", "cy2", ""]), rows, max_size=5)})


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
@settings(max_examples=60)
@given(st.lists(store_docs, min_size=1, max_size=8))
def test_python_and_javascript_read_the_same_accounts_from_one_file(docs):
    here = Path(__file__).parents[1] / "formal"
    expected = []
    for doc in docs:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "accounts.json"
            f.write_text(json.dumps(doc))
            expected.append(sorted([i, a["league"]] for i, a in load_accounts(f).items()))
    out = subprocess.run(["node", str(here / "model_driver.js")], input=json.dumps({"kind": "accounts", "config": {}, "traces": [json.dumps(d) for d in docs]}),
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == expected


@given(st.one_of(st.none(), st.floats(0, 5000)), st.floats(0.01, 400))
def test_bug_119_the_battle_time_limit_scales_with_the_decision_clock(explicit, clock):
    """#119 (bc164be): the limit was fixed at 600 s, so a slow LLM agent's run stopped in its first battle."""
    from arena.run import battle_timeout

    limit = battle_timeout(explicit, clock)
    assert limit == (explicit if explicit is not None else max(600.0, 40 * clock))
    if explicit is None:
        assert limit >= 600.0 and limit >= 40 * clock
