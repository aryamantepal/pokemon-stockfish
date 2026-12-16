import sys, zlib
import numpy as np
sys.path.insert(0, "/Users/aryamantepal/Documents/pokemon-stockfish/.claude/worktrees/agent-a7185b04c9d976b45/scripts")
from agents.arceus_unseen.agent import UnseenMatchup
from agents.v1_search.agent import SearchBot
from arena.decision_log import read_decisions, state_from_dict
from fit_unseen_coefficient import logistic, log_loss

D = "/Users/aryamantepal/Documents/pokemon-stockfish/data/decisions/arceus-mewtwo"
bot = SearchBot()
rows, seen = [], {}
for d in read_decisions([D]):
    if d["side"] != "challenger" or not d["own"] or d["outcome"] == "draw":
        continue
    key = (d["run"], d["battle_id"])
    if key not in seen:
        if len(seen) >= int(sys.argv[1]):
            continue
        seen[key] = len(seen)
    state = state_from_dict(d["state"])
    if state.opponent_active is None or state.active_pokemon is None:
        continue
    m = UnseenMatchup(state)
    if not m.unseen:
        continue
    best = m.best(state)
    if best is None:
        continue
    base = bot.evaluate_state(state, bot._opponent_view(state))
    rows.append((seen[key], base, m.unseen, best.mean(), best.min(), np.minimum(best, 0).mean(), (best >= 0.25).mean(),
                 np.sort(best)[: max(1, len(best) // 4)].mean(), 1.0 if d["outcome"] == "win" else 0.0))
data = np.array(rows)
np.save(sys.argv[2], data)
battle, base, unseen, y = data[:, 0], data[:, 1], data[:, 2], data[:, -1]
train = np.array([zlib.crc32(str(int(b)).encode()) % 2 == 0 for b in battle])
print(len(data), "positions with unseen > 0")
x0 = np.column_stack([base, unseen])
w0 = logistic(x0[train], y[train]); l0 = log_loss(x0[~train], y[~train], w0)
print("eval + unseen count: held-out loss", round(l0, 5))
rng = np.random.default_rng(0)
ids = np.unique(battle)
for name, col in (("mean best", 3), ("min best", 4), ("mean downside", 5), ("share answered >=0.25", 6), ("worst quartile mean", 7)):
    x = np.column_stack([base, unseen, unseen * data[:, col]])
    w = logistic(x[train], y[train])
    wa = logistic(x, y)
    boots = []
    for _ in range(100):
        mask = np.isin(battle, rng.choice(ids, len(ids)))
        wb = logistic(x[mask], y[mask]); boots.append(wb[3] / wb[1])
    print(f"{name}: held-out loss {log_loss(x[~train], y[~train], w):.5f} (delta {log_loss(x[~train], y[~train], w) - l0:+.5f}); "
          f"coef all {wa[3] / wa[1]:+.3f}, boot [{np.percentile(boots, 2.5):+.3f}, {np.percentile(boots, 97.5):+.3f}]")
