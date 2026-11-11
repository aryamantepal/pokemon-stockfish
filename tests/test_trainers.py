"""Trainer battles: format ids, the team a bot sends, and the bot accepting a challenge in them."""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from poke_env import AccountConfiguration

from arena import serve
from arena.bots import serves_trainer_formats
from arena.trainers import is_trainer_format, trainer_format, trainer_formats, trainer_team
from pkmn_engine.agent import BaseAgent, PokeEnvAgentAdapter
from pkmn_engine.bosses import list_bosses, showdown_team

ROOT = Path(__file__).resolve().parents[1]
SHOWDOWN = ROOT / ".showdown"


def test_every_lineup_has_a_format_per_level_rule():
    formats = trainer_formats()
    assert len(formats) == 3 * len(list_bosses())
    assert trainer_format("cynthia-platinum") == "gen9trainercynthiaplatinum"
    assert trainer_format("cynthia-platinum", 50) == "gen9trainercynthiaplatinumlv50"
    assert trainer_format("leon-swsh", 100) == "gen9trainerleonswshlv100"
    assert formats["gen9trainerleonswshlv100"] == ("leon-swsh", 100)
    assert formats["gen9trainerleonswsh"] == ("leon-swsh", None)
    assert all(is_trainer_format(f) for f in formats)
    assert not is_trainer_format("gen9randombattle")


def test_showdown_team_export_is_the_lineup_at_the_chosen_level():
    canon = showdown_team("lance-crystal").split("\n\n")
    assert len(canon) == 6
    assert canon[0].startswith("Gyarados\nAbility: Intimidate\nLevel: 44\n")
    assert "- Flail\n- Rain Dance\n- Surf\n- Hyper Beam" in canon[0]
    assert "Level: 50" in canon[5] and "Level: 50" not in canon[0]
    assert all("Level: 100" in block for block in showdown_team("lance-crystal", 100).split("\n\n"))
    cynthia = showdown_team("cynthia-platinum").split("\n\n")
    assert cynthia[5].startswith("Garchomp @ Sitrus Berry\nAbility: Sand Veil\n")
    assert "Ability: Opportunist" in trainer_team("gen9trainergeetasv")


def test_trainer_team_refuses_other_formats():
    with pytest.raises(ValueError, match="not a trainer format"):
        trainer_team("gen9randombattle")


@pytest.mark.parametrize("name, expected", [
    ("Mewtwo", True), ("Mewtwo2", True), ("mewtwo", True), ("Magikarp", True),
    ("MewtwoLong", False), ("MewtwoLong2", False), ("AshBot", False),
])
def test_only_plain_hosted_bots_serve_trainer_formats(name, expected):
    assert serves_trainer_formats(name) is expected


@pytest.mark.parametrize("results, trainer, expected", [
    ("/srv/arena/results/Mewtwo.jsonl", False, "/srv/arena/results/Mewtwo.jsonl"),
    ("/srv/arena/results/Mewtwo.jsonl", True, "/srv/arena/results/Mewtwo-trainer.jsonl"),
    ("/srv/arena/results/Mewtwo2.jsonl", True, "/srv/arena/results/Mewtwo2-trainer.jsonl"),
])
def test_trainer_results_go_beside_the_leaderboard_file(results, trainer, expected):
    battle_format = trainer_format("red-hgss", 50) if trainer else "gen9randombattle"
    assert serve.results_path_for(results, battle_format) == expected


class Stub(BaseAgent):
    def choose_action(self, state):
        return state.get_legal_actions()[0]


def challenge(user, battle_format):
    return ["", "pm", user, "Bot", "/challenge", battle_format]


def test_player_queues_challenges_in_its_formats_and_remembers_which():
    adapter = PokeEnvAgentAdapter(
        Stub("Stub"), start_listening=False, battle_format="gen9randombattle", extra_formats=["gen9trainerredhgss"],
        account_configuration=AccountConfiguration("Bot", None),
    )
    player = adapter.player
    changes = json.dumps({"challengesFrom": {"cara": "gen9trainerredhgss", "dan": "gen9ou"}})

    async def run():
        await player._handle_challenge_request(challenge("Ash", "gen9trainerredhgss"))
        await player._handle_challenge_request(challenge("Bea", "gen9randombattle"))
        await player._handle_challenge_request(challenge("Eve", "gen9ou"))
        await player._handle_challenge_request(challenge("Bot", "gen9randombattle"))
        await player._update_challenges(["", "updatechallenges", changes])
        return [await player._challenge_queue.get() for _ in range(3)]

    queued = asyncio.run_coroutine_threadsafe(run(), player.ps_client.loop).result(5)
    assert queued == ["Ash", "Bea", "cara"]
    assert player.challenge_formats == {
        "ash": "gen9trainerredhgss", "bea": "gen9randombattle", "cara": "gen9trainerredhgss"}


def test_player_switches_format_and_team_for_the_next_battle():
    adapter = PokeEnvAgentAdapter(Stub("Stub"), start_listening=False, battle_format="gen9randombattle")
    player = adapter.player
    player.use_format("gen9trainerredhgss", showdown_team("red-hgss"))
    assert player.format == "gen9trainerredhgss" and player.base_format == "gen9randombattle"
    assert player.next_team.startswith("Pikachu||lightball|")
    player.use_format("gen9randombattle", None)
    assert player.format == "gen9randombattle"


@pytest.mark.skipif(
    not (SHOWDOWN / "dist" / "sim").is_dir() or shutil.which("node") is None,
    reason="needs scripts/setup_showdown.sh",
)
def test_showdown_accepts_every_trainer_team_in_every_format():
    """Showdown's own validator, with the formats from deploy/showdown-custom-formats.ts installed."""
    installed = SHOWDOWN / "config" / "custom-formats.ts"
    if not installed.is_file() or installed.read_text() != (ROOT / "deploy" / "showdown-custom-formats.ts").read_text():
        pytest.skip("run scripts/setup_showdown.sh to install the current formats")
    teams = {battle_format: trainer_team(battle_format) for battle_format in trainer_formats()}
    result = subprocess.run(
        ["node", str(ROOT / "tests" / "trainer_teams_check.js"), str(SHOWDOWN)],
        input=json.dumps(teams), capture_output=True, text=True, timeout=120, check=True,
    )
    assert {f: problems for f, problems in json.loads(result.stdout).items() if problems} == {}
