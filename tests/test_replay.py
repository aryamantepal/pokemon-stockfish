import re
import subprocess
import sys

from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
from arena.replay import ProtocolLog, render_replay_html, showdown_species, to_showdown_id, write_replay
from arena.runner import run_red_challenge, run_tournament
from arena.sim import BattleSimulator
from pkmn_engine.daily import CANDIDATE_POOL, auto_draft, generate_daily_draft_pool, get_boss_team
from pkmn_engine.state import PokemonState

HP_RE = re.compile(r"^(?:\d+/\d+(?: \w+)?|0 fnt)$")


def _mon(species: str, hp: int = 100) -> PokemonState:
    return PokemonState(species=species, types=("normal",), current_hp=hp, max_hp=100)


def test_showdown_species_strips_engine_tags():
    assert showdown_species("Red-Pikachu") == "Pikachu"
    assert showdown_species("Red's Charizard") == "Charizard"
    assert showdown_species("P1-Cinderace") == "Cinderace"
    assert showdown_species("Garchomp-Alt") == "Garchomp"
    assert showdown_species("Garchomp") == "Garchomp"


def test_to_showdown_id():
    assert to_showdown_id("Mr. Mime") == "mrmime"
    assert to_showdown_id("Farfetch’d") == "farfetchd"
    assert to_showdown_id("Ho-Oh") == "hooh"


def test_all_engine_species_map_to_plain_names():
    for mon in CANDIDATE_POOL + get_boss_team("red"):
        name = showdown_species(mon.species)
        assert re.fullmatch(r"[A-Z][a-z]+", name), (mon.species, name)


def test_duplicate_species_get_unique_nicknames():
    team = [_mon("Garchomp"), _mon("Garchomp-Alt")]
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


def test_run_red_challenge(tmp_path):
    stats = run_red_challenge(HeuristicBot("Challenger"), matches=2, date_str="2026-10-12", replay_dir=str(tmp_path))
    assert stats.benchmark_name == "Champion Red"
    assert stats.challenger_wins + stats.benchmark_wins + stats.draws == 2

    page = (tmp_path / "daily-red-2026-10-12-1.html").read_text(encoding="utf-8")
    assert "|player|p2|Champion Red|red|" in page
    assert "|tier|[Gen 9] Daily Red 2026-10-12" in page
    assert "|teamsize|p2|6" in page


def test_auto_draft_picks_six_strongest():
    pool = generate_daily_draft_pool("2026-10-12")
    team = auto_draft(pool)
    assert len(team) == 6
    score = lambda p: p.stats["hp"] + p.stats["atk"] + p.stats["spa"]
    assert min(score(p) for p in team) >= max(score(p) for p in pool if p.species not in {t.species for t in team})


def test_cli_vs_red_with_replays(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "arena.run", "--challenger", "v0-heuristic", "--vs-red",
         "--date", "2026-10-12", "--matches", "1", "--replay-dir", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "Champion Red" in result.stdout
    assert (tmp_path / "daily-red-2026-10-12-1.html").exists()


def test_cli_rejects_replays_with_showdown_engine(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "arena.run", "--challenger", "random", "--engine", "showdown",
         "--replay-dir", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "--replay-dir is only supported" in result.stderr
