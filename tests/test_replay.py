import re
import subprocess
import sys

import pytest

from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
from arena.replay import ProtocolLog, render_replay_html, showdown_species, write_replay
from arena.runner import run_tournament
from arena.sim import BattleSimulator
from pkmn_engine.bosses import get_boss, list_bosses
from pkmn_engine.showdown_sim import available
from pkmn_engine.state import PokemonState

HP_RE = re.compile(r"^(?:\d+/\d+(?: \w+)?|0 fnt)$")


def _mon(species: str, hp: int = 100) -> PokemonState:
    return PokemonState(species=species, types=("normal",), current_hp=hp, max_hp=100)


def test_showdown_species_strips_engine_tags():
    assert showdown_species("Red-Pikachu") == "Pikachu"
    assert showdown_species("Red's Charizard") == "Charizard"
    assert showdown_species("P1-Cinderace") == "Cinderace"
    assert showdown_species("Garchomp") == "Garchomp"


def test_all_engine_species_map_to_plain_names():
    for mon in (mon for boss_id in list_bosses() for mon in get_boss(boss_id).team):
        name = showdown_species(mon.species)
        assert re.fullmatch(r"[A-Z][a-z]+", name), (mon.species, name)


def test_duplicate_species_get_unique_nicknames():
    team = [_mon("Garchomp"), _mon("P1-Garchomp")]
    proto = ProtocolLog("A", "B", team, [_mon("Pikachu")])
    proto.switch("p1", team[0])
    proto.switch("p1", team[1])
    switches = [l for l in proto.lines if l.startswith("|switch|")]
    assert switches[0].startswith("|switch|p1a: Garchomp|Garchomp, L100|")
    assert switches[1].startswith("|switch|p1a: Garchomp 2|Garchomp, L100|")


def test_terastallized_switch_details_include_tera_type():
    mon = _mon("Pikachu")
    mon.tera_type = "electric"
    mon.terastallized = True
    proto = ProtocolLog("A", "B", [mon], [_mon("Eevee")])
    proto.switch("p1", mon)
    assert proto.lines[-1] == "|switch|p1a: Pikachu|Pikachu, L100, tera:Electric|100/100"


def test_protocol_strips_pipes_from_player_names():
    proto = ProtocolLog("Evil|Bot\n", "B", [_mon("Pikachu")], [_mon("Eevee")])
    assert "|player|p1|Evil Bot|scientist|" in proto.lines


def test_simulated_battle_protocol_structure():
    res = BattleSimulator(max_turns=50).run_battle(HeuristicBot("Alpha"), RandomBot("Beta"), battle_id="proto")
    lines = res.protocol

    assert "|player|p1|Alpha|scientist|" in lines
    assert "|player|p2|Beta|scientistf|" in lines
    assert "|start" in lines
    assert lines.index("|start") < lines.index("|turn|1")
    assert lines[-1] in (f"|win|{res.winner}", "|tie")

    for line in lines:
        parts = line.split("|")
        if parts[1] == "switch":
            assert re.fullmatch(r"p[12]a: .+", parts[2])
            assert HP_RE.match(parts[4]), line
        elif parts[1] == "-damage":
            assert HP_RE.match(parts[3]), line

    # Every faint is preceded by damage bringing that Pokémon to 0 HP
    for i, line in enumerate(lines):
        if line.startswith("|faint|"):
            ident = line.split("|")[2]
            assert lines[i - 1] == f"|-damage|{ident}|0 fnt"

    faints = sum(1 for l in lines if l.startswith("|faint|"))
    assert faints == res.p1_fainted + res.p2_fainted


def test_render_replay_html_matches_showdown_template():
    page = render_replay_html(
        ["|player|p1|A|red|", "|-damage|p2a: X|10/20", "</script>"],
        "<b>A</b>",
        "B & C",
    )
    assert page.startswith("<!DOCTYPE html>")
    assert '<script type="text/plain" class="battle-log-data">' in page
    assert "replay-embed.js" in page
    assert "10\\/20" in page
    assert "<\\/script>" in page  # log cannot terminate its own script block
    assert "&lt;b&gt;A&lt;/b&gt; vs. B &amp; C" in page
    assert "<b>A</b>" not in page


def test_write_replay_sanitizes_filename(tmp_path):
    path = write_replay(tmp_path, "../evil id", ["|start"], "A", "B")
    assert path.parent == tmp_path
    assert path.name == "..-evil-id.html"
    assert path.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_run_tournament_writes_replays(tmp_path):
    stats = run_tournament(HeuristicBot("H"), RandomBot("R"), matches=2, replay_dir=str(tmp_path))
    assert stats.total_matches == 2
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == ["battle-1.html", "battle-2.html"]


def test_cli_rejects_replays_with_showdown_engine(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "arena.run", "--challenger", "random", "--engine", "showdown",
         "--replay-dir", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "--replay-dir is only supported" in result.stderr


@pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
def test_the_local_engine_saves_replays(tmp_path):
    from arena.local import run_local_tournament

    stats = run_local_tournament("max-power", "random", matches=2, workers=1, seed=5, replay_dir=str(tmp_path))
    pages = {p.name: p.read_text() for p in tmp_path.iterdir()}
    assert sorted(pages) == ["battle-gen9randombattle-1.html", "battle-gen9randombattle-2.html"]
    first, second = pages["battle-gen9randombattle-1.html"], pages["battle-gen9randombattle-2.html"]
    ours, theirs = stats.challenger_name, stats.benchmark_name
    assert f"{ours} vs. {theirs}</title>" in first and f"|player|p1|{ours}|" in first
    assert f"{theirs} vs. {ours}</title>" in second and f"|player|p2|{ours}|" in second
    assert all("|turn|1" in page and "|win|" in page and "ChallengerBot" not in page for page in pages.values())
