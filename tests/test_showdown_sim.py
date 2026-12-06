import copy

import pytest

from arena.fidelity import load_fixture, measure, state_from_dict
from pkmn_engine.action import Action, ActionType
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

pytestmark = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


def mon(species: str, moves: list, hp: int = 300, item: str = "leftovers", ability: str = None, **fields) -> PokemonState:
    return PokemonState(
        species=species, types=("normal",), current_hp=hp, max_hp=300, level=80,
        stats={"hp": 300, "atk": 250, "def": 200, "spa": 200, "spd": 200, "spe": 200},
        moves=[MoveInfo(id=m, name=m, type="normal", base_power=0, accuracy=1.0, category="physical") for m in moves],
        item=item, ability=ability, **fields,
    )


def views(team1: list, team2: list, field: BattleField = None) -> tuple:
    field = field or BattleField()
    s1 = BattleState("t", 3, team1[0], team1, team2[0], team2, field)
    s2 = BattleState("t", 3, team2[0], team2, team1[0], team1, field)
    return s1, s2


@pytest.fixture(scope="module")
def engine():
    with ShowdownSimEngine(seed=1) as e:
        yield e


def test_step_is_pure_and_reproducible():
    t = load_fixture()[5]
    s1, s2 = state_from_dict(t["s1"]), state_from_dict(t["s2"])
    a1, a2 = (Action(ActionType(a["type"]), a["choice"], a["terastallize"]) for a in (t["a1"], t["a2"]))
    before = copy.deepcopy((s1, s2))
    with ShowdownSimEngine(seed=7) as e1, ShowdownSimEngine(seed=7) as e2:
        r1, r2 = e1.step(s1, s2, a1, a2), e2.step(s1, s2, a1, a2)
    assert (s1, s2) == before
    assert (r1.state1, r1.state2, r1.first) == (r2.state1, r2.state2, r2.first)
    assert r1.state1.turn_number == s1.turn_number + 1
    assert [p.current_hp for p in r1.state1.team] == t["after1"]  # this turn has no randomness that matters


def test_hidden_opponent_set_is_sampled_and_ko_wins(engine):
    # The opponent view knows one move and no item or ability; the rest is sampled
    s1, s2 = views([mon("garchomp", ["earthquake", "swordsdance"], ability="roughskin")], [mon("tyranitar", ["stoneedge"], hp=1, item="unknown_item")])
    r = engine.step(s1, s2, Action.create_move("earthquake"), Action.create_move("stoneedge"))
    assert r.winner == "p1"
    assert r.state2.active_pokemon.is_fainted and r.state1.opponent_active is r.state2.active_pokemon


def test_ko_of_the_last_revealed_opponent_is_no_win_while_others_are_unseen(engine):
    s1, s2 = views([mon("garchomp", ["earthquake", "swordsdance"], ability="roughskin")], [mon("tyranitar", ["stoneedge"], hp=1, item="unknown_item")])
    s1.opponent_team_size = 6
    r = engine.step(s1, s2, Action.create_move("earthquake"), Action.create_move("stoneedge"))
    assert r.winner is None and r.state2.active_pokemon.is_fainted
    assert r.state1.opponent_team_size == 6
    # The next turn has no opponent Pokémon to play: still no winner
    after = engine.step(r.state1, r.state2, Action.create_move("swordsdance"), Action.create_move("struggle"))
    assert after.winner is None


def test_a_complete_one_pokemon_team_still_loses_on_its_ko(engine):
    s1, s2 = views([mon("garchomp", ["earthquake", "swordsdance"], ability="roughskin")], [mon("tyranitar", ["stoneedge"], hp=1, item="unknown_item")])
    s1.opponent_team_size = 1
    r = engine.step(s1, s2, Action.create_move("earthquake"), Action.create_move("stoneedge"))
    assert r.winner == "p1"


def test_forced_switch_is_a_switch_in_only(engine):
    s1, s2 = views([mon("garchomp", ["earthquake"], hp=0), mon("gholdengo", ["shadowball"])], [mon("tyranitar", ["stoneedge"])])
    s1.force_switch = True
    r = engine.step(s1, s2, Action.create_switch("gholdengo"), Action.create_move("stoneedge"))
    assert r.state1.active_pokemon.species == "gholdengo" and not r.state1.force_switch
    assert r.state1.active_pokemon.current_hp == 300 and r.state2.active_pokemon.current_hp == 300


def test_hazards_carry_over(engine):
    field = BattleField(opponent_side_conditions={"stealthrock": 1})
    s1, s2 = views([mon("garchomp", ["swordsdance"])], [mon("tyranitar", ["stoneedge"]), mon("volcarona", ["quiverdance"], item="")], field)
    r = engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_switch("volcarona"))
    assert r.state2.active_pokemon.species == "volcarona"
    assert r.state2.active_pokemon.current_hp == 150  # Stealth Rock: 50% to a 4x-weak Pokémon
    assert r.state1.active_pokemon.boosts["atk"] == 2
    assert r.state2.field.side_conditions == {"stealthrock": 1}


def test_fidelity_runs_with_showdown_sim():
    r = measure(load_fixture()[:20], samples=2, engine="showdown-sim")
    assert r["turns"] == 20 and r["hp"] > 0.5 and r["turns_per_sec"] > 0


def test_terastallized_with_a_lowercase_tera_type(engine):
    # Views carry lowercase types ("ground"); Showdown needs type names ("Ground")
    tera = mon("garchomp", ["terablast"])
    tera.tera_type, tera.terastallized = "ground", True
    s1, s2 = views([tera], [mon("tyranitar", ["stoneedge"])])
    r = engine.step(s1, s2, Action.create_move("terablast"), Action.create_move("stoneedge"))  # a Ground move now
    assert r.state2.active_pokemon.current_hp < 300


def test_no_turn_when_a_side_has_no_known_pokemon_left(engine):
    # The opponent's last revealed Pokémon fainted and its next one is unrevealed
    s1, s2 = views([mon("garchomp", ["earthquake"])], [mon("tyranitar", ["stoneedge"], hp=0)])
    r = engine.step(s1, s2, Action.create_move("earthquake"), Action.create_move("struggle"))
    assert r.winner is None and (r.state1, r.state2) == (s1, s2)


def test_unrevealed_reply_plays_a_sampled_move(engine):
    # Tyranitar has revealed nothing: "unrevealed1" is the first move of its sampled set
    s1, s2 = views([mon("garchomp", ["swordsdance"], hp=300)], [mon("tyranitar", [], item="unknown_item")])
    hp = [engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_move(f"unrevealed{k}")).state1.active_pokemon.current_hp for k in range(1, 5)]
    assert min(hp) < 300  # at least one of a random-battle Tyranitar's four moves deals damage


def test_search_bot_looks_ahead_on_showdown_sim_by_default():
    from agents.v1_search.agent import SearchBot

    bot = SearchBot()
    assert isinstance(bot.engine, ShowdownSimEngine)
    t = load_fixture()[5]
    me, opp = state_from_dict(t["s1"]), state_from_dict(t["s2"])
    me.opponent_active, me.opponent_revealed_team = opp.active_pokemon, opp.team
    action = bot.choose_action(me)
    bot.engine.close()
    assert action in me.get_legal_actions()


def test_split_calls_with_one_seed_match_one_call(engine):
    # A search splits one sample into several calls; the same seed must replay it
    s1, s2 = views(
        [mon("garchomp", ["earthquake", "swordsdance"], ability="roughskin")],
        [mon("tyranitar", ["stoneedge"], item="unknown_item")],
    )
    pairs = [
        (Action.create_move("earthquake"), Action.create_move("stoneedge")),
        (Action.create_move("earthquake"), Action.create_move("unrevealed1")),
        (Action.create_move("swordsdance"), Action.create_move("unrevealed2")),
        (Action.create_move("swordsdance"), Action.create_move("stoneedge")),
    ]

    def hp(results):
        return [(r.state1.active_pokemon.current_hp, r.state2.active_pokemon.current_hp, r.first) for r in results]

    full = hp(engine.step_many(s1, s2, pairs, seed=12345))
    split = hp(engine.step_many(s1, s2, pairs[:2], seed=12345)) + hp(engine.step_many(s1, s2, pairs[2:], seed=12345))
    assert split == full


def test_unrevealed_skips_moves_showdown_does_not_know(engine):
    # "notamove" makes no move slot; unrevealed1..3 are still the three sampled moves
    s1, s2 = views([mon("garchomp", ["swordsdance"])], [mon("tyranitar", ["notamove"], item="unknown_item")])
    pairs = [(Action.create_move("swordsdance"), Action.create_move(f"unrevealed{k}")) for k in range(1, 4)]
    first = {r.first for r in engine.step_many(s1, s2, pairs)}
    assert first <= {"p1", "p2"}  # every reply played a move rather than failing


def test_dead_process_raises_runtime_error():
    s1, s2 = views([mon("garchomp", ["earthquake"])], [mon("tyranitar", ["stoneedge"])])
    e = ShowdownSimEngine(seed=0)
    e.proc.kill()
    e.proc.wait()
    assert not e.alive
    for _ in range(2):  # an empty read, then a broken pipe
        with pytest.raises(RuntimeError):
            e.step(s1, s2, Action.create_move("earthquake"), Action.create_move("stoneedge"))
    e.close()


def test_evaluation_sees_what_the_simulator_sets_up(engine):
    from agents.v1_search.agent import SearchBot

    bot = SearchBot(engine=engine)
    s1, s2 = views([mon("garchomp", ["swordsdance", "stealthrock", "protect"])], [mon("tyranitar", ["protect"]), mon("volcarona", ["protect"], item="")])
    scores = {}
    for move in ("swordsdance", "stealthrock", "protect"):
        r = engine.step(s1, s2, Action.create_move(move), Action.create_move("protect"))
        scores[move] = bot.evaluate_state(r.state1, r.state2)
        if move == "stealthrock":
            assert r.state1.field.opponent_side_conditions == {"stealthrock": 1}
        if move == "swordsdance":
            assert r.state1.active_pokemon.boosts["atk"] == 2
    assert scores["swordsdance"] > scores["protect"]
    assert scores["stealthrock"] > scores["protect"]


def _works(engine, user: PokemonState, move: str, target: PokemonState, samples: int = 40, hurt: bool = True) -> int:
    """How many of ``samples`` seeded turns the move got through: it damaged the target, or (a
    self-targeted move) left the user unhurt."""
    n = 0
    for _ in range(samples):
        s1, s2 = views([copy.deepcopy(user)], [copy.deepcopy(target)])
        r = engine.step(s1, s2, Action.create_move(move), Action.create_move("bodyslam"))
        n += r.state2.active_pokemon.current_hp < 300 if hurt else r.state1.active_pokemon.current_hp == 300
    return n


def test_fake_out_and_first_impression_only_work_on_the_first_turn_out(engine):
    target = mon("snorlax", ["bodyslam"])
    for move in ("fakeout", "firstimpression"):
        assert _works(engine, mon("pikachu", [move], active_turns=1), move, target) == 40
        assert _works(engine, mon("pikachu", [move], active_turns=2), move, target) == 0
        assert _works(engine, mon("pikachu", [move], active_turns=9), move, target) == 0
    assert _works(engine, mon("pikachu", ["fakeout"]), "fakeout", target) == 40  # unknown: assumed fresh


def test_protect_gets_less_likely_with_each_use_in_a_row(engine):
    target = mon("snorlax", ["bodyslam"])
    rates = [_works(engine, mon("screamtail", ["protect"], protect_counter=k), "protect", target, samples=90, hurt=False) for k in range(4)]
    assert rates[0] == 90
    assert 15 <= rates[1] <= 45  # 1/3
    assert 2 <= rates[2] <= 22  # 1/9
    assert rates[3] <= 10  # 1/27


def test_the_counters_move_forward_when_a_result_is_stepped_again(engine):
    s1, s2 = views([mon("pikachu", ["fakeout", "protect"], active_turns=1)], [mon("snorlax", ["bodyslam"], item="")])
    r = engine.step(s1, s2, Action.create_move("fakeout"), Action.create_move("bodyslam"))
    assert r.state1.active_pokemon.active_turns == 2
    again = engine.step(r.state1, r.state2, Action.create_move("fakeout"), Action.create_move("bodyslam"))
    assert again.state2.active_pokemon.current_hp == r.state2.active_pokemon.current_hp
    protected = engine.step(s1, s2, Action.create_move("protect"), Action.create_move("bodyslam"))
    assert protected.state1.active_pokemon.protect_counter == 1
    assert engine.step(s1, s2, Action.create_move("fakeout"), Action.create_move("bodyslam")).state1.active_pokemon.protect_counter == 0


def test_a_boost_at_plus_six_stays_there(engine):
    s1, s2 = views([mon("snorlax", ["curse"], ability="immunity")], [mon("misdreavus", ["recover"])])
    s1.active_pokemon.boosts.update(atk=6, **{"def": 6}, spe=-6)
    r = engine.step(s1, s2, Action.create_move("curse"), Action.create_move("recover"))
    assert (r.state1.active_pokemon.boosts["atk"], r.state1.active_pokemon.boosts["def"], r.state1.active_pokemon.boosts["spe"]) == (6, 6, -6)


def _pp(state: BattleState) -> dict:
    return {m.id: m.current_pp for m in state.active_pokemon.moves}


def test_a_rejected_choice_is_reported_not_silent(engine):
    # "guessrock" is SearchBot's fast-sim stand-in. Even listed in the view it is no Showdown move, so
    # Showdown plays its default instead
    s1, s2 = views([mon("garchomp", ["swordsdance"], ability="roughskin")], [mon("tyranitar", ["stoneedge", "guessrock"], item="unknown_item")])
    guessed, real = engine.step_many(s1, s2, [
        (Action.create_move("swordsdance"), Action.create_move("guessrock")),
        (Action.create_move("swordsdance"), Action.create_move("stoneedge")),
    ])
    assert guessed.defaulted == (False, True)
    assert real.defaulted == (False, False)
    past_the_set = engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_move("unrevealed4"))
    assert past_the_set.defaulted == (False, True)  # one real move is listed, so the set has three more


def test_a_revealed_move_with_unknown_pp_is_played(engine):
    s1, s2 = views([mon("garchomp", ["swordsdance"], ability="roughskin")], [mon("tyranitar", ["stoneedge"], item="unknown_item")])
    s2.active_pokemon.moves[0].current_pp = None  # as poke-env reports some opponent moves
    r = engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_move("stoneedge"))
    assert r.defaulted == (False, False)
    assert _pp(r.state2)["stoneedge"] == 7  # Stone Edge has 8 PP with PP Ups; one was spent


def test_a_sampled_set_is_the_set_step_plays(engine):
    # Many draws, so sets with status moves and with Assault Vest (which forbids them) both turn up
    for _ in range(25):
        s1, s2 = views([mon("garchomp", ["swordsdance"], ability="roughskin")], [mon("tyranitar", ["stoneedge"], item="unknown_item")])
        [drawn] = engine.sample_sets(s2.team)
        assert len(drawn.moves) == 3 and all(m.sampled and m.current_pp == m.max_pp for m in drawn.moves)
        assert "stoneedge" not in {m.id for m in drawn.moves}
        s2.active_pokemon.moves += drawn.moves
        s2.active_pokemon.moves[0].current_pp = 8  # Stone Edge's full PP
        s2.active_pokemon.item = drawn.item
        before = _pp(s2)
        for m in s2.active_pokemon.moves:
            r = engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_move(m.id))
            assert r.defaulted == (False, False), (m.id, drawn.item)
            after = _pp(r.state2)
            assert after[m.id] == before[m.id] - 1, m.id  # the chosen move is the one that spent PP
            assert all(after[k] == before[k] for k in before if k != m.id), m.id


@pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
def test_workers_split_pairs_without_changing_results():
    """Each pair plays its own battle from the request's seed, so two processes give the same results as one."""
    from arena.sim import create_sample_team
    from pkmn_engine.state import BattleField, BattleState

    t1, t2 = create_sample_team("Cinderace"), create_sample_team("Gengar")
    for team in (t1, t2):
        for p in team:
            p.species = p.species.split("-", 1)[1]
    s1 = BattleState("w", 1, t1[0], t1, t2[0], [t2[0]], BattleField())
    s2 = BattleState("w", 1, t2[0], t2, t1[0], [t1[0]], BattleField())
    pairs = [(a, b) for a in s1.get_legal_actions() for b in s2.get_legal_actions()]
    with ShowdownSimEngine(seed=1) as one, ShowdownSimEngine(seed=1, workers=2) as two:
        r1 = one.step_many(s1, s2, pairs, seed=12345)
        r2 = two.step_many(s1, s2, pairs, seed=12345)
    assert len(pairs) >= 4 and len(r1) == len(r2) == len(pairs)
    for a, b in zip(r1, r2):
        assert (a.state1, a.state2, a.winner) == (b.state1, b.state2, b.winner)


# --- several rounds in one request (step_rounds), and pairs played on copies of one built battle (#145) ---


def outcome(r):
    return r.state1, r.state2, r.winner, r.first, r.defaulted


def fixture_jobs(count, rounds):
    """Real positions with a few pairs each, as ``step_rounds`` jobs."""
    jobs = []
    for t in load_fixture()[:count]:
        s1, s2 = state_from_dict(t["s1"]), state_from_dict(t["s2"])
        jobs.append((s1, s2, [(a, b) for a in s1.get_legal_actions()[:4] for b in s2.get_legal_actions()[:3]], rounds))
    return jobs


def forced_switch_job(rounds):
    """Our active has fainted: our side picks a switch-in, against each of the opponent's actions."""
    t = load_fixture()[3]
    s1, s2 = state_from_dict(t["s1"]), state_from_dict(t["s2"])
    s1.active_pokemon.current_hp, s1.force_switch = 0, True
    return s1, s2, [(a, b) for a in s1.get_legal_actions() for b in s2.get_legal_actions()[:3]], rounds


def test_step_rounds_gives_one_step_many_call_per_round():
    """The same results, from the same seeds, as one step_many call per round in job order. A job with no turn to
    play (a side with nothing left that we know of) draws no seed, as in step_many."""
    s1, s2, pairs, _ = fixture_jobs(1, 1)[0]
    gone = copy.deepcopy(s2)
    for m in gone.team:
        m.current_hp = 0
    jobs = fixture_jobs(3, 2)[:2] + [(s1, gone, pairs, 2), forced_switch_job(3)] + fixture_jobs(3, 2)[2:]
    with ShowdownSimEngine(seed=5) as one, ShowdownSimEngine(seed=5, workers=2) as two:
        want = [one.step_many(a, b, p) for a, b, p, n in jobs for _ in range(n)]
        got = list(two.step_rounds(jobs))
        assert one.rng.getstate() == two.rng.getstate()  # the same seeds were drawn
    assert [len(r) for r in got] == [len(r) for r in want] == [len(p) for _, _, p, n in jobs for _ in range(n)]
    for rounds_got, rounds_want in zip(got, want):
        assert [outcome(r) for r in rounds_got] == [outcome(r) for r in rounds_want]


def test_step_rounds_closed_early_or_out_of_time_leaves_the_engine_ready():
    jobs = fixture_jobs(2, 3)
    s1, s2, pairs, _ = jobs[0]
    with ShowdownSimEngine(seed=5, workers=2) as engine, ShowdownSimEngine(seed=5) as fresh:
        rounds = engine.step_rounds(jobs)
        next(rounds)
        rounds.close()  # the replies still owed are read, so they can't answer the next call
        late = engine.step_rounds(jobs, time_limit=0.0)
        with pytest.raises(TimeoutError):
            next(late)
        late.close()
        assert [outcome(r) for r in engine.step_many(s1, s2, pairs, seed=77)] == \
            [outcome(r) for r in fresh.step_many(s1, s2, pairs, seed=77)]


def test_pairs_played_on_copies_of_one_built_battle_match_a_build_each(monkeypatch):
    """Each pair of a request plays on a copy of the battle built for it; SHOWDOWN_SIM_COPY=0 builds one per pair."""
    jobs = fixture_jobs(12, 1) + [forced_switch_job(1)]
    with ShowdownSimEngine(seed=3) as copying:
        monkeypatch.setenv("SHOWDOWN_SIM_COPY", "0")
        with ShowdownSimEngine(seed=3) as building:
            for k, (s1, s2, pairs, _) in enumerate(jobs):
                for seed in (k, 1000 + k):
                    assert [outcome(r) for r in copying.step_many(s1, s2, pairs, seed=seed)] == \
                        [outcome(r) for r in building.step_many(s1, s2, pairs, seed=seed)], (k, seed)
            assert copying._send({"counters": True})["copying"] is True
            assert building._send({"counters": True})["copying"] is False


# --- sampled sets agree with what is revealed (#140) ---


def _revealed(species, moves, item="unknown_item", ability=None, tera=None):
    return mon(species, moves, item=item, ability=ability, tera_type=tera)


def _fills(engine, m, draws=30):
    """The moves ``sample_sets`` fills in for ``m``, one list per draw."""
    return [engine.sample_sets([m])[0].moves for _ in range(draws)]


# Heracross has two random-battle roles: Setup Sweeper (Guts, Tera Normal; Facade and Trailblaze) and Fast Attacker
# (Moxie, Tera Bug, Fighting or Rock; Earthquake, Megahorn and Stone Edge). Each exclusive move names its role.
SETUP_ONLY, FAST_ONLY = {"facade", "trailblaze"}, {"earthquake", "megahorn", "stoneedge"}


@pytest.mark.parametrize("fields, kept, excluded", [
    (dict(ability="guts"), SETUP_ONLY, FAST_ONLY),
    (dict(ability="moxie"), FAST_ONLY, SETUP_ONLY),
    (dict(tera="normal"), SETUP_ONLY, FAST_ONLY),
    (dict(tera="bug"), FAST_ONLY, SETUP_ONLY),
])
def test_a_revealed_ability_or_tera_type_picks_the_role(engine, fields, kept, excluded):
    for fill in _fills(engine, _revealed("heracross", ["closecombat"], **fields)):
        ids = {m.id for m in fill}
        assert not ids & excluded, ids
        assert ids & kept, ids  # the role's own moves fill the open slots


def test_a_revealed_item_rules_out_sets_that_cannot_hold_it(engine):
    # Assault Vest goes only to sets without status moves, and Tyranitar's roles include some
    for fill in _fills(engine, _revealed("tyranitar", ["stoneedge"], item="assaultvest"), draws=60):
        assert len(fill) == 3
        assert all(m.category != "status" for m in fill), [m.id for m in fill]


def test_every_revealed_move_stays_and_the_fill_never_contradicts_the_role_table(engine):
    import json
    import random
    import re
    from pkmn_engine.showdown_sim import SHOWDOWN_DIR

    def toid(text):
        return re.sub(r"[^a-z0-9]", "", text.lower())

    table = json.loads((SHOWDOWN_DIR / "data/random-battles/gen9/sets.json").read_text())
    roles = {k: [({toid(m) for m in r["movepool"]}, {toid(a) for a in r["abilities"]}, {toid(t) for t in r["teraTypes"]})
                 for r in v["sets"]] for k, v in table.items()}
    rng = random.Random(0)
    species = sorted(roles)[::6]
    engine.sampler_stats(reset=True)
    for key in species:
        pool, abilities, teras = rng.choice(roles[key])
        shown = rng.sample(sorted(pool), min(2, len(pool)))
        ability, tera = rng.choice(sorted(abilities)), rng.choice(sorted(teras))
        [drawn] = engine.sample_sets([_revealed(key, shown, ability=ability, tera=tera)])
        everything = set(shown) | {x.id for x in drawn.moves}
        assert len(drawn.moves) <= 4 - len(shown)
        assert any(everything <= p and ability in a and tera in t for p, a, t in roles[key]), (key, shown, ability, tera, everything)
    stats = engine.sampler_stats()["sample"]
    assert stats["draws"] == len(species)
    assert stats.get("noData", 0) == 0


def test_with_no_matching_set_the_closest_is_used_and_counted(engine):
    # Tyranitar never holds a Light Ball or has Levitate. The item is the first constraint dropped, then the ability
    engine.sampler_stats(reset=True)
    [by_item] = engine.sample_sets([_revealed("tyranitar", ["stoneedge"], item="lightball")])
    [by_ability] = engine.sample_sets([_revealed("tyranitar", ["stoneedge"], ability="levitate")])
    assert len(by_item.moves) == 3 and len(by_ability.moves) == 3
    stats = engine.sampler_stats(reset=True)["sample"]
    assert stats["draws"] == 2 and stats["relaxed1"] == 1 and stats["relaxed2"] == 1, stats
    assert stats.get("matched", 0) == 0


def test_a_move_no_role_has_is_kept_and_does_not_block_the_rest(engine):
    # Splash is in no Tyranitar role (Metronome or Mimic could have supplied it), but Stone Edge still counts
    engine.sampler_stats(reset=True)
    [drawn] = engine.sample_sets([_revealed("tyranitar", ["stoneedge", "splash"], ability="sandstream")])
    assert len(drawn.moves) == 2
    stats = engine.sampler_stats(reset=True)["sample"]
    assert stats["unexplainedMoves"] == 1 and stats.get("matched") == 1, stats


def test_a_species_without_a_random_battle_table_still_gets_a_set(engine):
    engine.sampler_stats(reset=True)
    [drawn] = engine.sample_sets([_revealed("magikarp", ["splash"])])  # not in gen9's random-battle sets
    assert isinstance(drawn.item, str)
    assert engine.sampler_stats(reset=True)["sample"]["noData"] == 1


def test_a_sampled_item_is_not_evidence(engine):
    # The step path gets the opponent view's sampled item back: it must not narrow the draw or count as a mismatch
    m = _revealed("tyranitar", ["stoneedge", "crunch", "icebeam", "stealthrock"], item="lightball")
    m.item_sampled = True
    engine.sampler_stats(reset=True)
    ours = mon("garchomp", ["swordsdance", "earthquake", "outrage", "spikes"], ability="roughskin", tera_type="ground")  # nothing to draw
    s1, s2 = views([ours], [m])
    r = engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_move("stoneedge"))
    assert r.defaulted == (False, False)
    stats = engine.sampler_stats()["step"]
    assert stats["draws"] == 1 and stats.get("relaxed1", 0) == 0, stats


@pytest.mark.parametrize("species, tera, ability, share", [
    # Hitmonlee: Fast Attacker (Reckless) has 1 Tera type, Setup Sweeper (Unburden) 3, both with Fighting: 1 / (1 + 1/3)
    ("hitmonlee", "fighting", "reckless", 0.75),
    # Trevenant: Wallbreaker (Natural Cure) has 1, Bulky Support (Harvest) 4, both with Fighting: 1 / (1 + 1/4)
    ("trevenant", "fighting", "naturalcure", 0.8),
])
def test_a_revealed_tera_type_weights_each_role_by_one_over_its_tera_types(species, tera, ability, share):
    # Showdown picks a role uniformly, then a Tera type uniformly within it. Each role's ability names it
    n = 2000
    with ShowdownSimEngine(seed=11) as engine:
        drawn = engine.sample_sets([_revealed(species, [], tera=tera) for _ in range(n)])
    got = sum(d.ability == ability for d in drawn) / n
    assert abs(got - share) < 0.04, got  # about 4 standard errors; uniform over the roles would give 0.5


def test_a_sampled_set_has_an_ability_and_tera_type_its_role_allows(engine):
    # Heracross's two roles share no ability, Tera type or exclusive move, so a mixed set would show
    setup, fast = ("guts", {"normal"}, SETUP_ONLY), ("moxie", {"bug", "fighting", "rock"}, FAST_ONLY)
    for _ in range(30):
        [drawn] = engine.sample_sets([_revealed("heracross", ["closecombat"])])
        ability, teras, moves = setup if drawn.ability == "guts" else fast
        assert drawn.ability == ability and drawn.tera_type in teras, drawn
        assert not {m.id for m in drawn.moves} & (setup[2] | fast[2]) - moves, drawn


def test_with_the_sampled_set_written_in_every_step_plays_the_same_tera_type_and_draws_nothing():
    # Persian's only role with Switcheroo is Tera Ghost or Normal. After it terastallizes, a Normal move hits it
    # or not, which shows the Tera type each step played
    snorlax = mon("snorlax", ["doubleedge", "curse", "rest", "sleeptalk"], ability="thickfat", tera_type="normal")
    pair = [(Action.create_move("doubleedge"), Action.create_move("switcheroo", terastallize=True))]
    with ShowdownSimEngine(seed=5) as engine:
        def hits(persian):
            s1, s2 = views([snorlax], [persian])
            s2.can_terastallize = True
            engine.sampler_stats(reset=True)
            hit = [engine.step_many(s1, s2, pair, seed=k)[0].state2.active_pokemon.current_hp < 240 for k in range(12)]
            return hit, engine.sampler_stats()["step"].get("draws", 0)

        persian = _revealed("persian", ["switcheroo"])
        [drawn] = engine.sample_sets([persian])
        persian.moves += drawn.moves
        persian.item, persian.item_sampled = drawn.item, True
        hit, draws = hits(persian)
        assert set(hit) == {True, False} and draws == 12  # as before: each step drew its own ability and Tera type
        persian.ability, persian.ability_sampled = drawn.ability, True
        persian.tera_type, persian.tera_sampled = drawn.tera_type, True
        hit, draws = hits(persian)
        assert drawn.ability == "limber" and drawn.tera_type in ("ghost", "normal")
        assert set(hit) == {drawn.tera_type != "ghost"} and draws == 0


def test_a_sampled_ability_or_tera_type_is_not_evidence(engine):
    # No Tyranitar role has Levitate or Tera Fairy. As guesses they must not narrow the draw or count as a mismatch
    m = _revealed("tyranitar", ["stoneedge", "earthquake", "knockoff"])
    m.ability, m.ability_sampled = "levitate", True
    m.tera_type, m.tera_sampled = "fairy", True
    ours = mon("garchomp", ["swordsdance", "earthquake", "outrage", "spikes"], ability="roughskin", tera_type="ground")
    s1, s2 = views([ours], [m])
    engine.sampler_stats(reset=True)
    r = engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_move("stoneedge"))
    assert r.defaulted == (False, False)
    stats = engine.sampler_stats(reset=True)["step"]
    assert stats["draws"] == 1 and stats.get("matched") == 1, stats


def test_a_hopeless_constraint_draws_the_same_set_every_time_for_one_seed():
    """No per-process memory of failed draws: one request always gives the same sets, in any process."""
    from pkmn_engine.state import BattleField, BattleState

    tt = _revealed("tyranitar", ["stoneedge"], item="lightball")  # no Tyranitar set holds a Light Ball
    me = _revealed("heracross", ["closecombat"])
    s1 = BattleState("h", 1, me, [me], tt, [tt], BattleField())
    s2 = BattleState("h", 1, tt, [tt], me, [me], BattleField())
    pair = [(s1.get_legal_actions()[0], s2.get_legal_actions()[0])]
    with ShowdownSimEngine(seed=3) as a, ShowdownSimEngine(seed=3) as b:
        for _ in range(4):  # the old cache changed the draw after three failures
            a.step_many(s1, s2, pair)
        r1 = a.step_many(s1, s2, pair, seed=777)
        r2 = b.step_many(s1, s2, pair, seed=777)
    assert (r1[0].state1, r1[0].state2) == (r2[0].state1, r2[0].state2)
