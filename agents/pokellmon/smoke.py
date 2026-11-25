"""Run two free harness matches with scripted LLM replies, not a strength benchmark."""
from dataclasses import asdict
import json

from agents.pokechamp.fake_llm import FakeLLM
from agents.pokellmon.agent import PokeLLMonAgent
from arena.runner import load_agent_from_path, run_tournament


def main():
    llm = FakeLLM(lambda messages: '{"action": 0}')
    bot = PokeLLMonAgent(llm=llm)
    stats = run_tournament(bot, load_agent_from_path("v0-heuristic"), matches=2,
                           seed=42, timeout_seconds=1)
    if stats.exception_battles or stats.unplayed_battles or stats.llm_fallback_battles:
        raise RuntimeError(f"Smoke test failed: {stats}")
    print(json.dumps({"matches": stats.total_matches, "scripted_calls": len(llm.calls),
                      "stats": asdict(stats)}, indent=2))
    print("Offline wiring check passed. Scripted choices do not measure LLM playing strength.")


if __name__ == "__main__":
    main()
