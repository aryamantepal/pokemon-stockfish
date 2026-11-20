"""arena.serve with Showdown's battle timer off, so the paper's slow LLM turns are measured, not timed out.
Experiment only (results/paper-code-2026-11-20); the hosted Arena keeps the timer."""
import arena.serve as serve

_adapter = serve.PokeEnvAgentAdapter


def _no_timer(*args, **kwargs):
    kwargs["start_timer_on_battle_start"] = False
    return _adapter(*args, **kwargs)


serve.PokeEnvAgentAdapter = _no_timer
serve.main()
