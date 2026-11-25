"""Two-battle test authorized 2026-11-24; do not rerun paid tests without approval."""
import json
import os
from dataclasses import asdict
from pathlib import Path

from agents.pokellmon.agent import PokeLLMonAgent
from arena.envfile import load_env_file
from arena.llm import BudgetExhausted, DailyBudget, LLMClient, NullTracer, Price, urllib_transport
from arena.runner import load_agent_from_path, run_showdown_tournament

load_env_file()
root = Path(__file__).resolve().parent
logs = Path('logs/pokellmon-deepseek-2026-11-24')
price = Price(0.30, 1.20)
budget = DailyBudget(logs / 'budget.json', max_usd=0.45, max_tokens=1_400_000)
failed_reservations = 0.0


def transport(url, headers, payload, timeout):
    global failed_reservations
    # UTF-8 bytes overestimate input tokens; add room for message framing.
    reserve = price.cost(len(json.dumps(payload).encode()) + 4096, payload['max_tokens'])
    if budget.spent_usd + failed_reservations + reserve > 0.50:
        raise BudgetExhausted('Test ceiling: insufficient remaining budget for this request')
    try:
        return urllib_transport(url, headers, payload, timeout)
    except Exception:
        failed_reservations += reserve
        raise


llm = LLMClient('deepseek', 'deepseek-flash', 'PokeLLMon',
                env={'DEEPSEEK_API_KEY': os.environ['DEEPSEEK_API_KEY']},
                budget=budget, price=price, log_dir=logs, tracer=NullTracer(),
                transport=transport, timeout=60, retries=0)
bot = PokeLLMonAgent(llm=llm)


def finished(record):
    (root / (record['battle_id'] + '.log')).write_text('\n'.join(record['protocol']))
    print(json.dumps({k: v for k, v in record.items() if k != 'protocol'}), flush=True)


stats = run_showdown_tournament(bot, load_agent_from_path('v0-heuristic'), matches=2,
                               battle_format='gen9randombattlelongtimer', timeout_seconds=300,
                               battle_timeout_seconds=1800, on_battle=finished,
                               results_jsonl=str(root / 'battles.jsonl'))
report = {'model': llm.model, 'price_basis': 'peak uncached upper estimate',
          'estimated_cost_usd': budget.spent_usd, 'failed_request_reserve_usd': failed_reservations,
          'stats': asdict(stats)}
(root / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2), flush=True)
