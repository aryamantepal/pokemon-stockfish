"""Hosted Arena bot copies: usernames, agent loading, reserved names, leaderboard merge."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from arena.bots import (
    BOT_AGENTS,
    HOSTED_BOTS,
    DECISION_TIMEOUTS,
    DEFAULT_TIMEOUT,
    LONG_TIMER_FORMAT,
    MAX_COPIES,
    OU_FORMAT,
    VARIANTS,
    boss_username,
    canonical_agent_spec,
    decision_timeout,
    expand_roster,
    format_for_username,
    instance_usernames,
    is_hosted_username,
    roster_from_env,
    to_id,
)
from arena.runner import load_agent_from_path
from test_leaderboard import _page_ranking_source

ROOT = Path(__file__).resolve().parents[1]


def _load_bots_by_path():
    """The same path load install.sh uses, so a package-init failure can't hide a break."""
    spec = importlib.util.spec_from_file_location("arena_bots_by_path", ROOT / "arena" / "bots.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_arena_env(text: str) -> dict:
    env = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def configured_roster() -> list[str]:
    return roster_from_env(parse_arena_env((ROOT / "deploy" / "arena.env").read_text()))


def long_suffixes() -> list[str]:
    return [variant.suffix for variant in VARIANTS if variant.suffix]


def test_first_copy_keeps_the_public_name():
    assert instance_usernames("Mewtwo", 1) == ["Mewtwo"]
    assert instance_usernames("Mewtwo", 3) == ["Mewtwo", "Mewtwo2", "Mewtwo3"]


def test_roster_follows_bot_order_and_rejects_collisions():
    assert expand_roster(["Magikarp", "Mewtwo"], 2) == [
        "Magikarp", "Magikarp2", "Mewtwo", "Mewtwo2"]
    with pytest.raises(ValueError, match="collide"):
        expand_roster(["Bot", "Bot2"], 2)


def test_hosted_names_are_the_pokemon_ladder():
    """Weakest to strongest, and each copy-2 name still fits a Showdown username.

    A base that already ends in a digit would break the guard: it strips every
    trailing digit, so Porygon2's copy Porygon22 looks like a copy of Porygon.
    """
    names = [name for name, _spec in HOSTED_BOTS]
    assert names == ["Magikarp", "Rampardos", "Alakazam", "Mewtwo", "Arceus"]
    assert boss_username() == "Arceus"
    assert list(BOT_AGENTS) == [name.lower() for name in names] + [f"{name.lower()}long" for name in names] + [f"{name.lower()}ou" for name in names]
    assert [spec for _name, spec in HOSTED_BOTS] == ["random", "max-power", "v0-heuristic", "v1-search", "v2-pokechamp"]
    env = parse_arena_env((ROOT / "deploy" / "arena.env").read_text())
    assert env["ARENA_BOTS"].split() == names
    for name in names:
        assert name.isalnum() and not name[-1].isdigit()
        assert instance_usernames(name, 2) == [name, f"{name}2"]
    assert configured_roster() == expand_roster(names, 2)
    assert "Arceus2" not in configured_roster()


@pytest.mark.parametrize("count", [0, -1, True, 1.5, "2"])
def test_instance_count_must_be_a_positive_integer(count):
    with pytest.raises(ValueError, match="positive integer"):
        instance_usernames("Mewtwo", count)


def test_username_length_limit():
    with pytest.raises(ValueError, match="Showdown username"):
        instance_usernames("A" * 18, 2)


def test_instance_username_maps_to_the_base_agent():
    assert canonical_agent_spec("Mewtwo") == "v1-search"
    assert canonical_agent_spec("Mewtwo2") == "v1-search"
    assert canonical_agent_spec("mewtwo10") == "v1-search"
    assert canonical_agent_spec("Alakazam3") == "v0-heuristic"
    assert canonical_agent_spec("Rampardos2") == "max-power"
    assert canonical_agent_spec("Magikarp2") == "random"
    assert canonical_agent_spec("Arceus") == "v2-pokechamp"
    assert canonical_agent_spec("arceuslong") == "v2-pokechamp"
    # Keywords, file paths and retired usernames stay as they are.
    assert canonical_agent_spec("v1-search") == "v1-search"
    assert canonical_agent_spec("SearchBot") == "SearchBot"
    assert canonical_agent_spec("agents/v0_heuristic/agent.py") == "agents/v0_heuristic/agent.py"


def test_loading_a_copy_builds_the_base_agent():
    assert type(load_agent_from_path(canonical_agent_spec("Mewtwo2"))).__name__ == "SearchBot"
    assert type(load_agent_from_path(canonical_agent_spec("Magikarp"))).__name__ == "RandomBot"
    assert type(load_agent_from_path("Rampardos")).__name__ == "MaxPowerBot"
    assert type(load_agent_from_path("Alakazam")).__name__ == "HeuristicBot"
    assert type(load_agent_from_path(canonical_agent_spec("Arceus"))).__name__ == "Arceus"


def test_arceus_runs_one_copy_per_variant_whatever_the_counts_are():
    assert MAX_COPIES == {"Arceus": 1}
    env = {"ARENA_BOTS": "Magikarp Arceus", "ARENA_INSTANCES": "3", "ARENA_LONG_TIMER_INSTANCES": "2"}
    assert roster_from_env(env) == [
        "Magikarp", "Magikarp2", "Magikarp3", "Arceus", "MagikarpLong", "MagikarpLong2", "ArceusLong"]
    assert expand_roster(["Arceus"], 1) == ["Arceus"]
    assert expand_roster(["Arceus", "ArceusLong"], 4) == ["Arceus", "ArceusLong"]
    assert roster_from_env({**env, "ARENA_INSTANCES": "1", "ARENA_LONG_TIMER_INSTANCES": "0"}) == ["Magikarp", "Arceus"]


def test_only_arceus_has_its_own_decision_clock():
    assert DECISION_TIMEOUTS == {"Arceus": 10.0} and DEFAULT_TIMEOUT == 0.5
    for name in ("Arceus", "arceus", "ArceusLong", "ArceusLong1", "Arceus2"):
        assert decision_timeout(name) == 10.0, name
    for name, _spec in HOSTED_BOTS:
        if name != "Arceus":
            assert decision_timeout(name) == decision_timeout(name + "Long2") == DEFAULT_TIMEOUT, name
    for name in ("AshBot", "Arceu", "Arceusbot", ""):
        assert decision_timeout(name) == DEFAULT_TIMEOUT, name


def test_serve_maps_the_instance_username_before_loading(monkeypatch):
    from arena import serve

    def boom(spec):
        raise RuntimeError(spec)

    monkeypatch.setattr(serve, "load_agent_from_path", boom)
    with pytest.raises(RuntimeError, match="^v1-search$"):
        serve.main(["--agent", "Mewtwo2", "--username", "Mewtwo2"])
    with pytest.raises(RuntimeError, match="^v0-heuristic$"):
        serve.main(["--agent", "v0-heuristic", "--username", "Alakazam"])


def test_path_load_matches_the_import():
    by_path = _load_bots_by_path()
    assert by_path.expand_roster(["Mewtwo"], 2) == expand_roster(["Mewtwo"], 2)
    assert by_path.HOSTED_BOTS == HOSTED_BOTS
    env = parse_arena_env((ROOT / "deploy" / "arena.env").read_text())
    assert by_path.roster_from_env(env) == roster_from_env(env)


def test_install_enables_one_unit_per_copy():
    text = (ROOT / "deploy" / "install.sh").read_text()
    for variant in VARIANTS:
        assert variant.instances_var in text
    assert "roster_from_env" in text
    service = (ROOT / "deploy" / "arena-bot@.service").read_text()
    assert "--agent %i" in service and "--username %i" in service and "%i.jsonl" in service
    # The format follows the username (format_for_username), so no unit can disagree with VARIANTS.
    assert "--format" not in service


def test_variant_table():
    assert [(v.suffix, v.battle_format) for v in VARIANTS] == [
        ("", "gen9randombattle"), ("Long", "gen9randombattlelongtimer"), ("OU", "gen9ou")]
    assert LONG_TIMER_FORMAT == "gen9randombattlelongtimer" and OU_FORMAT == "gen9ou"
    env = parse_arena_env((ROOT / "deploy" / "arena.env").read_text())
    assert [v.instances_var for v in VARIANTS] == [
        "ARENA_INSTANCES", "ARENA_LONG_TIMER_INSTANCES", "ARENA_OU_INSTANCES"]
    assert env["ARENA_VARIANT_SUFFIXES"].split() == long_suffixes()
    for variant in VARIANTS:
        for name, _spec in HOSTED_BOTS:
            full = name + variant.suffix
            assert full.isalnum() and not full[-1].isdigit() and len(instance_usernames(full, 2)[1]) <= 18
    assert [name + "Long" for name, _spec in HOSTED_BOTS] == [
        "MagikarpLong", "RampardosLong", "AlakazamLong", "MewtwoLong", "ArceusLong"]
    assert [name + "OU" for name, _spec in HOSTED_BOTS] == [
        "MagikarpOU", "RampardosOU", "AlakazamOU", "MewtwoOU", "ArceusOU"]


@pytest.mark.parametrize("name, spec", [
    ("MagikarpLong", "random"), ("RampardosLong", "max-power"), ("AlakazamLong", "v0-heuristic"),
    ("MewtwoLong", "v1-search"), ("mewtwolong2", "v1-search"), ("Mewtwo Long", "Mewtwo Long"),
])
def test_long_timer_names_map_to_the_base_agent(name, spec):
    assert canonical_agent_spec(name) == spec


def test_long_timer_names_are_hosted_bots_and_agents():
    for name in ("MewtwoLong", "MewtwoLong2", "mewtwo long", "MagikarpLong"):
        assert is_hosted_username(name), name
    for name in ("Long", "MewLong", "MewtwoLongBot2", "Mewtwolonger"):
        assert not is_hosted_username(name), name


def test_format_follows_the_username():
    assert format_for_username("Mewtwo") == "gen9randombattle"
    assert format_for_username("Mewtwo2") == "gen9randombattle"
    assert format_for_username("AlakazamLong") == "gen9randombattlelongtimer"
    assert format_for_username("alakazamlong3") == "gen9randombattlelongtimer"
    assert format_for_username("MewtwoOU") == format_for_username("mewtwoou3") == "gen9ou"
    assert format_for_username("AshBot") == "gen9randombattle"
    assert format_for_username("") == "gen9randombattle"


def test_roster_from_env():
    base = {"ARENA_BOTS": "Magikarp Mewtwo", "ARENA_INSTANCES": "2"}
    normal = ["Magikarp", "Magikarp2", "Mewtwo", "Mewtwo2"]
    assert roster_from_env(base) == normal
    assert roster_from_env({**base, "ARENA_LONG_TIMER_INSTANCES": "0"}) == normal
    assert roster_from_env({**base, "ARENA_LONG_TIMER_INSTANCES": "1"}) == normal + ["MagikarpLong", "MewtwoLong"]
    assert roster_from_env({**base, "ARENA_LONG_TIMER_INSTANCES": "2"})[4:] == [
        "MagikarpLong", "MagikarpLong2", "MewtwoLong", "MewtwoLong2"]
    with pytest.raises(ValueError):
        roster_from_env({**base, "ARENA_INSTANCES": "0"})


def test_install_script_builds_the_roster_from_the_env_file():
    """install.sh sources arena.env and hands the exported variables to bots.roster_from_env."""
    env_file = ROOT / "deploy" / "arena.env"
    script = (
        f"set -a; source {env_file}; set +a; "
        f"{sys.executable} -c \"import importlib.util, os; "
        f"s = importlib.util.spec_from_file_location('b', '{ROOT / 'arena' / 'bots.py'}'); "
        f"m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
        f"print(*m.roster_from_env(os.environ))\""
    )
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
    assert out.split() == configured_roster()
    assert "ARENA_LONG_TIMER_INSTANCES" in (ROOT / "deploy" / "install.sh").read_text()


def test_public_pages_list_the_configured_names():
    roster = configured_roster()
    html = (ROOT / "deploy" / "site" / "index.html").read_text()
    prompt = (ROOT / "deploy" / "site" / "prompt.md").read_text()
    page_bots = json.loads(_node_eval(_page_ranking_source(), "JSON.stringify(BOTS)"))
    page_clocks = json.loads(_node_eval(_page_ranking_source(), "JSON.stringify(CLOCKS)"))
    assert [(clock["key"], variant.suffix) for clock, variant in zip(page_clocks, VARIANTS)] == [
        ("normal", ""), ("long", "Long"), ("ou", "OU")]
    assert len(page_clocks) == len(VARIANTS)
    for clock, variant in zip(page_clocks, VARIANTS):
        bases = {name + variant.suffix for name, _spec in HOSTED_BOTS}
        assert [name for bot in page_bots for name in bot["copies"][clock["key"]]] == [
            name for name in roster if name.rstrip("0123456789") in bases]
    assert [bot["name"] for bot in page_bots] == [name for name, _spec in HOSTED_BOTS]
    boss = boss_username()
    assert boss == "Arceus" and page_bots[-1]["name"] == boss
    assert "var selected = BOTS[BOTS.length - 1].name;" in html
    visible_html = re.sub(r"<!--.*?-->|<script>.*?</script>", "", html, flags=re.S)
    visible_prompt = re.sub(r"<!--.*?-->", "", prompt, flags=re.S)
    for name in roster:
        assert name in visible_html
        assert name in visible_prompt
    assert "parts.join('\\n')" in html


def _node_eval(source: str, expression: str) -> str:
    proc = subprocess.run(
        ["node", "-e", source + f"\nprocess.stdout.write(String({expression}));"],
        capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _node_guard(env: dict, script: str) -> subprocess.CompletedProcess:
    # An absent ARENA_RESERVED_NAMES uses the list baked into arena-guard.
    # An empty value reserves no extras, so drop the key rather than setting "".
    drop = ("ARENA_BOTS", "ARENA_INSTANCES", "ARENA_LONG_TIMER_INSTANCES", "ARENA_VARIANT_SUFFIXES", "ARENA_RESERVED_NAMES")
    clean = {k: v for k, v in os.environ.items() if k not in drop}
    clean.update(env)
    return subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_arena_guard_reserves_every_configured_copy():
    """Numbered copies are reserved by trailing digits on the base name.

    showdown-config.js does not read ARENA_INSTANCES. Listing Mewtwo in
    ARENA_BOTS is enough for arena-guard to reserve Mewtwo2, and the variant
    suffixes in ARENA_VARIANT_SUFFIXES reserve MewtwoLong and MewtwoLong2.
    """
    roster = configured_roster()
    env_file = parse_arena_env((ROOT / "deploy" / "arena.env").read_text())
    config = (ROOT / "deploy" / "showdown-config.js").read_text()
    assert "ARENA_INSTANCES" not in config
    assert "require('./arena-guard')" in config
    assert "claimConnection" in config and "allowChallenge" in config
    script = r"""
const guard = require('./deploy/arena-guard.js');
// Key absent on purpose: empty string would drop the baked-in owner names.
const reserved = guard.reservedSet({
  ARENA_BOTS: process.env.ARENA_BOTS,
  ARENA_VARIANT_SUFFIXES: process.env.ARENA_VARIANT_SUFFIXES,
});
for (const name of process.env.ROSTER.split(',')) {
  const flagged = guard.isReserved(name, reserved);
  const blocked = guard.filterName(name, '8.8.8.8', reserved) === '';
  const localOk = guard.filterName(name, '', reserved) === name;
  console.log('RESULT ' + name + ' ' + (flagged && blocked && localOk ? 'reserved' : 'open'));
}
console.log('RESULT stranger ' + (guard.isReserved('Ash', reserved) ? 'reserved' : 'open'));
const cfg = require('./deploy/showdown-config.js');
const remote = {latestIp: '8.8.8.8'};
const local = {latestIp: ''};
const boss2 = process.env.BOSS2;
const wired = cfg.namefilter(boss2, remote) === '' &&
  cfg.namefilter(boss2, local) === boss2 &&
  cfg.namefilter('Ash', remote) === 'Ash';
console.log('RESULT wired ' + (wired ? 'yes' : 'no'));
"""
    result = _node_guard(
        {
            "ARENA_BOTS": env_file["ARENA_BOTS"],
            "ARENA_VARIANT_SUFFIXES": env_file["ARENA_VARIANT_SUFFIXES"],
            "ROSTER": ",".join(roster),
            "BOSS2": f"{boss_username()}2",
        },
        script,
    )
    assert result.returncode == 0, result.stderr
    lines = {}
    for line in result.stdout.splitlines():
        if not line.startswith("RESULT "):
            continue
        key, status = line.removeprefix("RESULT ").split()
        lines[key] = status
    for name in roster:
        assert lines[name] == "reserved"
    assert lines["stranger"] == "open"
    assert lines["wired"] == "yes"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_leaderboard_and_guard_treat_bot_names_the_same():
    """A hosted bot and its numbered copies are reserved, and they count as agents.

    The guard and the leaderboard fold case, spaces and punctuation the same way,
    and both treat trailing digits as a copy of the base name. A challenger whose
    name ends in Bot is an agent and is not reserved. AshBot2 is neither: the
    suffix has to end the name, and the digits are not a hosted-bot copy.
    """
    samples = [
        "Magikarp", "Magikarp2", "magikarp10", "Magikarp 2", "MAGIKARP",
        "Rampardos", "Alakazam2", "Mewtwo", "Mewtwo2", "Mew Two", "Mewtwo02",
        "Mew", "Mewtwotwo", "AshBot", "AshBot2", "Red", "Pikachu", "Botany", "",
        "MagikarpLong", "mewtwolong", "Mewtwo Long", "MewtwoLong2", "RampardosLong03", "Long", "MewLong", "Mewtwolonger",
    ]
    script = r"""
const guard = require('./deploy/arena-guard.js');
const reserved = guard.reservedSet({
  ARENA_BOTS: process.env.ARENA_BOTS,
  ARENA_VARIANT_SUFFIXES: process.env.ARENA_VARIANT_SUFFIXES,
  ARENA_RESERVED_NAMES: '',
});
for (const name of JSON.parse(process.env.NAMES)) {
  console.log(JSON.stringify({
    name,
    reserved: guard.isReserved(name, reserved),
    remoteBlocked: name !== '' && guard.filterName(name, '8.8.8.8', reserved) === '',
    localOk: guard.filterName(name, '', reserved) === name,
    id: guard.toId(name),
  }));
}
"""
    env_file = parse_arena_env((ROOT / "deploy" / "arena.env").read_text())
    result = _node_guard(
        {
            "ARENA_BOTS": env_file["ARENA_BOTS"],
            "ARENA_VARIANT_SUFFIXES": env_file["ARENA_VARIANT_SUFFIXES"],
            "NAMES": json.dumps(samples),
        },
        script,
    )
    assert result.returncode == 0, result.stderr
    saw = 0
    for line in result.stdout.splitlines():
        row = json.loads(line)
        hosted = is_hosted_username(row["name"])
        assert row["reserved"] is hosted, row
        assert row["id"] == to_id(row["name"])
        if row["name"]:
            assert row["remoteBlocked"] is hosted, row
            assert row["localOk"] is True, row
        saw += 1
    assert saw == len(samples)
    assert not is_hosted_username("AshBot") and not is_hosted_username("aryamantepal")


def test_gen9ou_copies_are_a_variant_with_their_own_names_and_count():
    base = {"ARENA_BOTS": "Magikarp Mewtwo", "ARENA_INSTANCES": "1"}
    assert roster_from_env({**base, "ARENA_OU_INSTANCES": "0"}) == ["Magikarp", "Mewtwo"]
    assert roster_from_env({**base, "ARENA_OU_INSTANCES": "2"}) == [
        "Magikarp", "Mewtwo", "MagikarpOU", "MagikarpOU2", "MewtwoOU", "MewtwoOU2"]
    assert roster_from_env({**base, "ARENA_LONG_TIMER_INSTANCES": "1", "ARENA_OU_INSTANCES": "1"}) == [
        "Magikarp", "Mewtwo", "MagikarpLong", "MewtwoLong", "MagikarpOU", "MewtwoOU"]
    assert [canonical_agent_spec(n) for n in ("MewtwoOU", "mewtwoou2", "ArceusOU")] == ["v1-search", "v1-search", "v2-pokechamp"]
    assert is_hosted_username("MagikarpOU") and is_hosted_username("MagikarpOU2")
    assert not is_hosted_username("OU") and not is_hosted_username("MewOU")
    assert decision_timeout("ArceusOU") == 10.0 and decision_timeout("MewtwoOU2") == DEFAULT_TIMEOUT
    assert expand_roster(["ArceusOU"], 3) == ["ArceusOU"]


def test_gen9ou_copies_are_off_until_the_box_has_room():
    env = parse_arena_env((ROOT / "deploy" / "arena.env").read_text())
    assert env["ARENA_OU_INSTANCES"] == "0"
    assert not [name for name in configured_roster() if "OU" in name]
    assert "ARENA_OU_INSTANCES" in (ROOT / "deploy" / "install.sh").read_text()
