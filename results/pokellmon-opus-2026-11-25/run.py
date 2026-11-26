"""PokéLLMon on Claude Opus 5.5 against Alakazam (v0-heuristic), long-timer format. Paid: approved 2026-11-25
by the maintainer at $15-20 for all Opus tests. usage: run.py <matches> <cap_usd>. The budget file persists, so
the cap covers every invocation of this script together."""
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from agents.pokellmon.agent import PokeLLMonAgent
from arena.envfile import load_env_file
from arena.llm import AnthropicTransport, BudgetExhausted, DailyBudget, LLMClient, NullTracer, Price
from arena.runner import load_agent_from_path, run_showdown_tournament

matches, cap = int(sys.argv[1]), float(sys.argv[2])
load_env_file()
root = Path(__file__).resolve().parent
logs = Path('logs/pokellmon-opus-2026-11-25')
price = Price(4.00, 20.00)  # claude-opus-5-5 list price, USD per million tokens
budget = DailyBudget(logs / 'budget.json', max_usd=cap, max_tokens=0)
sdk = AnthropicTransport(os.environ['ANTHROPIC_API_KEY'])
failed_reservations = 0.0


def transport(url, headers, payload, timeout):
    global failed_reservations
    # UTF-8 bytes overestimate input tokens; max_tokens bounds output including thinking.
    reserve = price.cost(len(json.dumps(payload).encode()) + 4096, payload['max_tokens'])
    if budget.spent_usd + failed_reservations + reserve > cap:
        raise BudgetExhausted('cap: not enough budget left for this request')
    try:
        return sdk(url, headers, payload, timeout)
    except Exception:
        failed_reservations += reserve
        raise


llm = LLMClient('anthropic', 'claude-opus-5-5', 'PokeLLMon',
                env={'ANTHROPIC_API_KEY': os.environ['ANTHROPIC_API_KEY']},
                budget=budget, price=price, log_dir=logs, tracer=NullTracer(),
                transport=transport, timeout=60, retries=0)
bot = PokeLLMonAgent(llm=llm)
# Opus 5.5 always thinks and takes no temperature, so three votes would mostly repeat one answer: one vote.
# Low effort keeps thinking short; the schema guarantees {"action": <int>}.
bot.votes, bot.max_tokens = 1, 1024
bot.extra = {"output_config": {"effort": "low", "format": {"type": "json_schema", "schema": {
    "type": "object", "properties": {"action": {"type": "integer"}}, "required": ["action"],
    "additionalProperties": False}}}}


def finished(record):
    (root / (record['battle_id'] + '.log')).write_text('\n'.join(record['protocol']))
    print(json.dumps({k: v for k, v in record.items() if k != 'protocol'}), flush=True)


stats = run_showdown_tournament(bot, load_agent_from_path('v0-heuristic'), matches=matches,
                               battle_format='gen9randombattlelongtimer', timeout_seconds=300,
                               battle_timeout_seconds=1800, on_battle=finished,
                               results_jsonl=str(root / 'battles.jsonl'))
report = {'model': llm.model, 'votes': bot.votes, 'effort': 'low', 'price': asdict(price),
          'spent_usd': budget.spent_usd, 'failed_request_reserve_usd': failed_reservations, 'stats': asdict(stats)}
(root / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2), flush=True)
