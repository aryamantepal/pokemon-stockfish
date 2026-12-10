"""The A/B harness (arena/ab.py) and its statistics (arena/stats.py)."""

import json

import pytest

from arena import ab
from arena.ab import ArmResult, Config, Comparison, compare, confirm_verdict, parse_config, read_arm, screen_decision
from arena.stats import difference_interval, two_proportion_z, wilson_interval
from pkmn_engine.showdown_sim import available


def arm(name, wins, n, **kw):
    return ArmResult(Config(name, "random"), "v1-search", wins=wins, n=n, **kw)


# --- statistics ------------------------------------------------------------------------------------


def test_wilson_interval_matches_known_values():
    lo, hi = wilson_interval(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3) and hi == pytest.approx(0.5962, abs=1e-3)
    lo, hi = wilson_interval(0, 20)
    assert lo == 0.0 and hi == pytest.approx(0.1611, abs=1e-3)
    assert wilson_interval(0, 0) == (0.0, 1.0)


def test_two_proportion_z_matches_a_hand_calculation():
    z, p = two_proportion_z(60, 100, 50, 100)
    assert z == pytest.approx(1.4213, abs=1e-3) and p == pytest.approx(0.1552, abs=1e-3)
    assert two_proportion_z(50, 100, 60, 100)[0] == pytest.approx(-z)
    assert two_proportion_z(0, 10, 0, 10) == (0.0, 1.0)  # no variance, nothing to test
    assert two_proportion_z(5, 0, 5, 10) == (0.0, 1.0)


def test_difference_interval_contains_the_difference_and_shrinks_with_n():
    lo, hi = difference_interval(60, 100, 50, 100)
    assert lo < 0.10 < hi
    lo2, hi2 = difference_interval(600, 1000, 500, 1000)
    assert hi2 - lo2 < hi - lo
    assert -1 <= difference_interval(0, 5, 5, 5)[0] and difference_interval(0, 5, 5, 5)[1] <= 1


# --- the stopping rule -----------------------------------------------------------------------------


def test_tier_one_drops_only_a_challenger_that_is_clearly_worse():
    assert screen_decision(compare(arm("c", 30, 100), arm("ctl", 55, 100))) == "drop"  # 25 points behind
    assert screen_decision(compare(arm("c", 45, 100), arm("ctl", 50, 100))) == "advance"  # 5 behind: inside the noise
    assert screen_decision(compare(arm("c", 60, 100), arm("ctl", 50, 100))) == "advance"


def test_tier_one_drops_nothing_on_a_gap_the_interval_cannot_exclude():
    # 12 points behind at 100 battles each: the interval's upper bound is still above 0
    cmp = compare(arm("c", 40, 100), arm("ctl", 52, 100))
    assert cmp.diff == pytest.approx(-0.12) and cmp.high > 0
    assert screen_decision(cmp) == "advance"


def test_drop_margin_makes_the_rule_stricter():
    cmp = Comparison(diff=-0.2, low=-0.3, high=-0.02, z=-2.0, p=0.04)
    assert screen_decision(cmp, 0.0) == "drop"
    assert screen_decision(cmp, 0.05) == "advance"  # the upper bound is not below -5 points


def test_tier_two_verdicts():
    assert confirm_verdict(compare(arm("c", 190, 300), arm("ctl", 150, 300))) == "better"
    assert confirm_verdict(compare(arm("c", 110, 300), arm("ctl", 150, 300))) == "worse"
    assert confirm_verdict(compare(arm("c", 155, 300), arm("ctl", 150, 300))) == "no measured difference"


# --- configs, results and the README ----------------------------------------------------------------


def test_parse_config():
    c = parse_config("d3:POKECHAMP_DEPTH=3,POKECHAMP_TOPK_REPLIES=1", "agents/x/agent.py")
    assert c == Config("d3", "agents/x/agent.py", (("POKECHAMP_DEPTH", "3"), ("POKECHAMP_TOPK_REPLIES", "1")))
    assert parse_config("ctl", "a") == Config("ctl", "a", ())
    assert parse_config("other=agents/y/agent.py:K=V", "a") == Config("other", "agents/y/agent.py", (("K", "V"),))
    for bad in ("", "has space:K=V", "a:NOEQUALS", "a:=V"):
        with pytest.raises(ValueError):
            parse_config(bad, "a")


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def row(outcome, mean=100.0, mx=200.0, challenger_reasons=None, benchmark_reasons=None, **kw):
    cr, br = challenger_reasons or {}, benchmark_reasons or {}
    return {"battle_id": "b", "format": "f", "challenger": "c", "benchmark": "o", "outcome": outcome, "turns": 20,
            "latency_mean_ms": mean, "latency_max_ms": mx, "timeouts": 0, "random_moves": 0, "agent_exceptions": 0,
            "unplayed": False, "challenger_fallbacks": sum(cr.values()), "benchmark_fallbacks": sum(br.values()),
            "challenger_fallback_reasons": cr, "benchmark_fallback_reasons": br, **kw}


def test_read_arm_totals_and_counts_fallbacks_by_seat_and_reason(tmp_path):
    jsonl = tmp_path / "a.jsonl"
    write_jsonl(jsonl, [
        row("win", 100, 300, challenger_reasons={"too_slow": 1}),
        row("loss", 200, 900, timeouts=2, random_moves=2, challenger_reasons={"too_slow": 1, "engine_failed": 1},
            benchmark_reasons={"too_slow": 4}),
        row("win", 300, 500, unplayed=True),
    ])
    a = read_arm(Config("c", "random"), "o", jsonl, elapsed_s=12.5)
    # the unplayed battle is left out of wins, n and the decision times
    assert (a.wins, a.n, a.timeouts, a.random_moves, a.unplayed) == (1, 2, 2, 2, 1)
    assert a.mean_ms == pytest.approx(150.0) and a.max_ms == 900
    assert a.fallbacks == {"too_slow": 2, "engine_failed": 1}
    assert a.opponent_fallbacks == {"too_slow": 4}


def test_read_arm_refuses_a_record_without_the_fallback_fields(tmp_path):
    from arena.runner import MissingFallbackFields

    jsonl = tmp_path / "a.jsonl"
    bad = row("win")
    del bad["benchmark_fallback_reasons"]
    write_jsonl(jsonl, [row("win"), bad])
    with pytest.raises(MissingFallbackFields, match="benchmark_fallback_reasons"):
        read_arm(Config("c", "random"), "o", jsonl)


def test_read_arm_with_no_files_is_empty(tmp_path):
    a = read_arm(Config("c", "random"), "o", tmp_path / "missing.jsonl")
    assert a.n == 0 and a.rate == 0.0


def test_results_table_has_the_columns_the_readmes_use():
    ctl, c = arm("ctl", 150, 300, mean_ms=800, max_ms=2100), arm("c", 170, 300, mean_ms=1100, max_ms=4400, timeouts=1, fallbacks={"too_slow": 7})
    table = ab.results_table([ctl, c], ctl)
    header, _, ctl_row, c_row = table.splitlines()
    for col in ("wins", "n", "Wilson 95%", "z", "p", "mean / max decision", "flags", "fast-sim fallbacks"):
        assert col in header
    assert "(control)" in ctl_row and "150" in ctl_row
    assert "170" in c_row and "57% (51-62%)" in c_row and "+6.7 pts" in c_row and "1 timeouts" in c_row and "too_slow 7 / 0" in c_row
    assert "1,100 ms / 4,400 ms" in c_row


def test_readme_skeleton_and_fill(tmp_path):
    ctl, c = Config("ctl", "a.py"), Config("c", "a.py", (("K", "1"),))
    text = ab.readme_skeleton("My run", "challenger +3 points", "python -m arena.ab --name x", [c], ctl,
                              {"Opponent": "v1-search"}, "abc123", "Mac, 10 cores", "2026-11-26 10:00:00 EST")
    for needle in ("# My run", "challenger +3 points", "python -m arena.ab --name x", "abc123", "Mac, 10 cores",
                   "2026-11-26 10:00:00 EST", "c: agent a.py, K=1", "ctl: agent a.py", "Opponent:"):
        assert needle in text
    assert text.index("challenger +3 points") < text.index(ab.RESULTS_START)  # the prediction precedes any result
    readme = tmp_path / "README.md"
    readme.write_text(text)
    ab.fill_results(readme, "| table |")
    ab.fill_results(readme, "| second fill |")  # filling again replaces the earlier fill
    filled = readme.read_text()
    assert "| second fill |" in filled and "| table |" not in filled and "(running)" not in filled
    assert filled.count(ab.RESULTS_START) == 1


# --- the command line --------------------------------------------------------------------------------


def test_predict_is_required(capsys):
    with pytest.raises(SystemExit):
        ab.main(["--name", "x", "--agent", "random", "--challenger", "c"])
    with pytest.raises(SystemExit):
        ab.main(["--name", "x", "--agent", "random", "--challenger", "c", "--predict", "  "])


def test_readme_is_written_before_any_battle_is_launched(tmp_path, monkeypatch):
    seen = {}

    def fake_run(exp, readme):
        seen["readme"] = readme.read_text()
        seen["exp"] = exp
        return "done"

    monkeypatch.setattr(ab, "run_experiment", fake_run)
    out = tmp_path / "run"
    ab.main(["--name", "x", "--agent", "agents/pokechamp_nollm/agent.py", "--predict", "challenger +3 points",
             "--control", "ctl:POKECHAMP_DEPTH=2", "--challenger", "d3:POKECHAMP_DEPTH=3", "--out-dir", str(out),
             "--heldout", "v0-heuristic", "--workers", "2"])
    text = seen["readme"]
    assert "challenger +3 points" in text and "POKECHAMP_DEPTH=3" in text and "POKECHAMP_DEPTH=2" in text
    assert "python -m arena.ab" in text and "--predict" in text and "Commit:" in text and "Machine:" in text and "Started:" in text
    assert "(running)" in text
    exp = seen["exp"]
    assert exp.workers == 2 and exp.heldout == ["v0-heuristic"] and exp.screen_battles == 100 and exp.confirm_battles == 300


def test_arm_command_uses_the_chosen_engine(tmp_path):
    kw = dict(timeout=0.5, server="localhost:9", battle_format="gen9randombattle")
    local = ab.arm_command(Config("c", "random"), "v1-search", 100, tmp_path / "x.jsonl", engine="local", workers=3, **kw)
    assert local[local.index("--engine") + 1] == "local" and local[local.index("--workers") + 1] == "3" and "--server" not in local
    server = ab.arm_command(Config("c", "random"), "v1-search", 100, tmp_path / "x.jsonl", engine="showdown", workers=3, **kw)
    assert server[server.index("--server") + 1] == "localhost:9" and "--workers" not in server


needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


@needs_showdown
def test_a_tiny_experiment_end_to_end(tmp_path):
    out = tmp_path / "run"
    # Random against random can lose 4/4 to 0/4 by chance (about 1 run in 30 at 4 battles), which drops the
    # challenger in tier 1; a 100-point drop margin keeps every tier running
    code = ab.main(["--name", "tiny", "--agent", "random", "--predict", "no difference", "--control", "ctl",
                    "--challenger", "chal", "--opponent", "random", "--screen-battles", "4", "--confirm-battles", "4",
                    "--drop-margin", "100", "--heldout", "v0-heuristic", "--heldout-battles", "2", "--workers", "1",
                    "--out-dir", str(out)])
    assert code == 0
    readme = (out / "README.md").read_text()
    assert "no difference" in readme and "(running)" not in readme
    assert "Tier 1" in readme and "Tier 2" in readme and "Held out" in readme
    assert (out / "s1-chal-vs-random.jsonl").exists() and (out / "s2-ctl-vs-random.jsonl").exists()
    assert len((out / "s1-ctl-vs-random.jsonl").read_text().splitlines()) == 4
