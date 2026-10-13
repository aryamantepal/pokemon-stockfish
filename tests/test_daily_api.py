import json
import threading
import urllib.error
import urllib.request

import pytest

from arena.daily_api import BattleNotFound, DailyRedService
from arena.web import make_server
from pkmn_engine.daily import generate_daily_draft_pool

DATE = "2026-10-13"


@pytest.fixture(scope="module")
def service():
    return DailyRedService()


def _draft(service, date=DATE):
    return [m["species"] for m in service.get_daily(date)["pool"][:6]]


def _first_legal(state):
    if state["mustSwitch"]:
        return {"type": "switch", "index": state["legal"]["switches"][0]}
    return {"type": "move", "id": state["legal"]["moves"][0]}


def _play_out(service, state, pick=_first_legal):
    history = []
    for _ in range(300):
        if state["over"]:
            break
        result = service.act(state["battleId"], pick(state))
        history.append(result["events"])
        state = result["state"]
    return state, history


# ---- Service ---------------------------------------------------------


def test_daily_pool_matches_engine(service):
    daily = service.get_daily(DATE)
    assert [m["species"] for m in daily["pool"]] == [m.species for m in generate_daily_draft_pool(DATE)]
    assert len(daily["pool"]) == 12
    assert daily["boss"]["trainer"] == "Red"
    assert len(daily["boss"]["team"]) == 6
    assert daily["boss"]["team"][0]["species"].startswith("Red's ")
    assert 0.0 <= daily["odds"]["winRate"] <= 100.0
    assert daily["odds"]["difficulty"] in ("Easy", "Moderate", "Challenging", "Hard", "Brutal")


def test_daily_is_deterministic_per_date(service):
    assert service.get_daily(DATE) == service.get_daily(DATE)
    assert service.get_daily(DATE)["pool"] != service.get_daily("2026-10-14")["pool"]


def test_invalid_date_rejected(service):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        service.get_daily("not-a-date")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        service.start_battle(20261013, _draft(service))


@pytest.mark.parametrize(
    "draft, message",
    [
        (["Gengar"], "exactly 6"),
        (None, "list"),
        (["Mewtwo", "A", "B", "C", "D", "E"], "not found|unique"),
    ],
)
def test_invalid_draft_rejected(service, draft, message):
    with pytest.raises(ValueError, match=message):
        service.start_battle(DATE, draft)


def test_duplicate_draft_rejected(service):
    draft = _draft(service)
    with pytest.raises(ValueError, match="unique"):
        service.start_battle(DATE, draft[:5] + draft[:1])


def test_battle_runs_to_completion(service):
    state = service.start_battle(DATE, _draft(service))
    assert state["turn"] == 1 and not state["over"]
    assert state["player"]["active"] == 0
    assert len(state["legal"]["moves"]) == 4
    assert state["legal"]["switches"] == [1, 2, 3, 4, 5]

    final, history = _play_out(service, state)
    assert final["over"]
    assert final["winner"] in ("player", "red", "draw")
    assert final["legal"] == {"moves": [], "switches": []}
    events = [e for turn in history for e in turn]
    assert {e["type"] for e in events} >= {"move", "faint", "switch"}
    for e in events:
        assert e["side"] in ("player", "red")


def test_same_inputs_replay_identically(service):
    a = _play_out(service, service.start_battle(DATE, _draft(service)))
    b = _play_out(service, service.start_battle(DATE, _draft(service)))
    strip = lambda s: {k: v for k, v in s.items() if k != "battleId"}
    assert strip(a[0]) == strip(b[0])
    assert a[1] == b[1]


def test_illegal_actions_rejected(service):
    state = service.start_battle(DATE, _draft(service))
    bid = state["battleId"]
    with pytest.raises(ValueError, match="Illegal"):
        service.act(bid, {"type": "move", "id": "hyperbeam"})
    with pytest.raises(ValueError, match="Illegal"):
        service.act(bid, {"type": "switch", "index": 0})  # already active
    with pytest.raises(ValueError, match="team slot"):
        service.act(bid, {"type": "switch", "index": 9})
    with pytest.raises(ValueError, match="team slot"):
        service.act(bid, {"type": "switch", "index": True})
    with pytest.raises(ValueError, match="type"):
        service.act(bid, {"type": "run"})
    # The rejected actions didn't advance the battle
    assert service.get_battle(bid)["turn"] == 1


def test_switch_action(service):
    state = service.start_battle(DATE, _draft(service))
    result = service.act(state["battleId"], {"type": "switch", "index": 2})
    assert result["events"][0] == {"type": "switch", "side": "player", "index": 2, "species": state["player"]["team"][2]["species"]}
    new_state = result["state"]
    if not new_state["player"]["team"][2]["fainted"]:
        assert new_state["player"]["active"] == 2
    # Red attacks the incoming Pokémon, not the one that left
    red_moves = [e for e in result["events"] if e["type"] in ("move", "miss") and e["side"] == "red"]
    assert red_moves
    assert new_state["player"]["team"][0]["hp"] == state["player"]["team"][0]["hp"]
    assert new_state["turn"] == 2


def test_cannot_act_after_battle_over(service):
    final, _ = _play_out(service, service.start_battle(DATE, _draft(service)))
    with pytest.raises(ValueError, match="over"):
        service.act(final["battleId"], {"type": "move", "id": "anything"})


def test_unknown_battle(service):
    with pytest.raises(BattleNotFound):
        service.get_battle("0" * 32)


def test_sessions_are_capped():
    small = DailyRedService(max_sessions=2)
    first = small.start_battle(DATE, _draft(small))["battleId"]
    small.start_battle(DATE, _draft(small))
    small.start_battle(DATE, _draft(small))
    with pytest.raises(BattleNotFound):
        small.get_battle(first)


# ---- HTTP ------------------------------------------------------------


@pytest.fixture(scope="module")
def base_url(service):
    server = make_server("127.0.0.1", 0, service=service)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _request(url, body=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_http_full_flow(base_url, service):
    status, daily = _request(f"{base_url}/api/daily/{DATE}")
    assert status == 200 and len(daily["pool"]) == 12

    draft = [m["species"] for m in daily["pool"][:6]]
    status, state = _request(f"{base_url}/api/battle", {"date": DATE, "draft": draft})
    assert status == 201

    status, result = _request(
        f"{base_url}/api/battle/{state['battleId']}/action", {"type": "move", "id": state["legal"]["moves"][0]}
    )
    assert status == 200 and result["state"]["turn"] == 2 and result["events"]

    status, fetched = _request(f"{base_url}/api/battle/{state['battleId']}")
    assert status == 200 and fetched == result["state"]


def test_http_errors(base_url):
    assert _request(f"{base_url}/api/daily/garbage")[0] == 400
    assert _request(f"{base_url}/api/battle", {"date": DATE, "draft": ["X"]})[0] == 400
    assert _request(f"{base_url}/api/battle", raw=b"{not json")[0] == 400
    assert _request(f"{base_url}/api/battle", raw=b"[1, 2]")[0] == 400
    assert _request(f"{base_url}/api/battle", raw=b"x" * (17 * 1024))[0] == 400
    assert _request(f"{base_url}/api/battle/{'0' * 32}/action", {"type": "move", "id": "x"})[0] == 404
    assert _request(f"{base_url}/api/nope")[0] == 404


def test_http_serves_web_app_but_not_outside_it(base_url):
    with urllib.request.urlopen(f"{base_url}/") as res:
        assert res.status == 200
        assert b"Daily Red" in res.read()
    with urllib.request.urlopen(f"{base_url}/app.js") as res:
        assert b"/api/daily/" in res.read()
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{base_url}/../arena/web.py")
    assert e.value.code == 404


def _until_player_faints(service, state):
    for _ in range(300):
        if state["over"] or state["mustSwitch"]:
            return state
        state = service.act(state["battleId"], _first_legal(state))["state"]
    raise AssertionError("player never fainted")


def test_player_chooses_replacement_after_faint(service):
    state = _until_player_faints(service, service.start_battle(DATE, _draft(service)))
    assert state["mustSwitch"] and not state["over"]
    assert state["legal"]["moves"] == []
    fainted = state["player"]["active"]
    assert state["player"]["team"][fainted]["fainted"]
    assert fainted not in state["legal"]["switches"]

    with pytest.raises(ValueError, match="Illegal"):
        service.act(state["battleId"], {"type": "move", "id": state["player"]["team"][fainted]["moves"][0]["id"]})

    choice = state["legal"]["switches"][-1]  # not just "the next healthy one"
    result = service.act(state["battleId"], {"type": "switch", "index": choice})
    after = result["state"]
    assert after["player"]["active"] == choice and not after["mustSwitch"]
    assert [e["type"] for e in result["events"]] == ["switch"]  # free switch: Red doesn't move
    assert after["turn"] == state["turn"]
    assert after["red"] == state["red"]


def test_seed_ignores_click_order_after_lead(service):
    draft = _draft(service)
    shuffled = [draft[0]] + list(reversed(draft[1:]))
    a = service.start_battle(DATE, draft)
    b = service.start_battle(DATE, shuffled)
    ra = service.act(a["battleId"], _first_legal(a))
    rb = service.act(b["battleId"], _first_legal(b))
    assert ra["events"] == rb["events"]


def test_red_tera_events_carry_type(service):
    state = service.start_battle(DATE, _draft(service))
    battle = service._battles[state["battleId"]]
    event = service._ui_event(battle, {"type": "tera", "side": "p2", "species": battle.red.team[0].species, "tera_type": "electric"})
    assert event == {"type": "tera", "side": "red", "index": 0, "species": "Red's Pikachu", "teraType": "electric"}


def test_http_bad_types_and_unexpected_errors(base_url, service, monkeypatch):
    assert _request(f"{base_url}/api/battle", {"date": 20261013, "draft": ["X"] * 6})[0] == 400

    def boom(*args, **kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(service, "get_daily", boom)
    status, body = _request(f"{base_url}/api/daily/{DATE}")
    assert status == 500 and body == {"error": "Internal server error."}
