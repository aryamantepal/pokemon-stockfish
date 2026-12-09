"""Options, fixtures and the report for the decision-level evals (``tests/evals``, #159).

The eval tests are skipped unless you pass ``--run-evals``, so a plain ``pytest`` never plays a simulator for them
and never calls a model. The harness tests (``test_eval_harness.py``) always run and use no model.

    PYTHONPATH=$PWD SHOWDOWN_DIR=.showdown LANGFUSE_HOST= \\
        pytest tests/evals --run-evals --eval-tag propose --eval-backend heuristic --eval-out results/x

``--eval-backend llm:<provider>/<model>`` calls a model. A paid model also needs ``--eval-allow-spend`` and
``--eval-max-usd``; the maintainer decides when to pass them. API keys come from the shell's environment only:
nothing here reads ``.env.local``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for path in (str(ROOT), str(HERE)):
    if path not in sys.path:
        sys.path.insert(0, path)

# Never send traces: the Langfuse free tier is 50k events a month.
os.environ["LANGFUSE_HOST"] = ""
os.environ["LANGFUSE_BASE_URL"] = ""

from eval_backends import EvalConfigError, make_backend  # noqa: E402
from eval_fixtures import TAGS, Fixtures, estimate_calls  # noqa: E402
from eval_recorder import EvalRecorder  # noqa: E402
from eval_report import render_markdown, summarize, write_outputs  # noqa: E402

MARKERS = {"eval": "decision-level eval; skipped without --run-evals", "propose": "tag: the best action is among the candidates",
           "predict": "tag: the opponent's actual move is among the predicted replies",
           "evaluate": "tag: the score orders positions right and repeats", "legality": "tag: output parses and is legal",
           "known_failures": "tag: hand-picked positions with an agreed answer",
           "replays": "tag: positions rebuilt from battle replays (loss turns, the opponent's actual move)",
           "tera": "tag: Terastallization cases, hand-built and from replays"}


def pytest_addoption(parser):
    g = parser.getgroup("evals", "decision-level evals")
    g.addoption("--run-evals", action="store_true", help="run the eval tests (they are skipped otherwise)")
    g.addoption("--eval-tag", action="append", default=[], choices=list(TAGS),
                help="run only this tag; repeat for several. Default: all")
    g.addoption("--eval-backend", default="heuristic", help="'heuristic' (no model) or 'llm:<provider>/<model>'")
    g.addoption("--eval-repeats", type=int, default=2, help="times each position is scored, for the repeat-noise check")
    g.addoption("--eval-allow-spend", action="store_true", help="permit a paid model. Needs the maintainer's OK each time")
    g.addoption("--eval-max-usd", type=float, default=0.0, help="dollar cap for a paid run, enforced by the client's budget")
    g.addoption("--eval-out", default=None, help="directory for report.md, summary.json and cases.jsonl")
    g.addoption("--eval-strict", action="store_true", help="fail the test on a missed case (default: record it and go on)")


def pytest_configure(config):
    for name, text in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {text}")


def pytest_collection_modifyitems(config, items):
    run = config.getoption("--run-evals")
    tags = {t.replace("-", "_") for t in config.getoption("--eval-tag")}
    skip = pytest.mark.skip(reason="decision evals run only with --run-evals")
    keep, drop = [], []
    for item in items:
        if "eval" not in item.keywords:
            keep.append(item)
            continue
        if tags and not tags & set(item.keywords):
            drop.append(item)
            continue
        if not run:
            item.add_marker(skip)
        keep.append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep


def pytest_report_header(config):
    if not config.getoption("--run-evals"):
        return None
    backend = config.getoption("--eval-backend")
    est = estimate_calls(config.getoption("--eval-repeats"))
    tags = config.getoption("--eval-tag") or list(TAGS)
    calls = sum(est[t] for t in tags)
    lines = [f"decision evals: backend {backend}, tags {', '.join(tags)}"]
    if backend != "heuristic":
        lines.append(f"decision evals: about {calls} model calls ({', '.join(f'{t} {est[t]}' for t in tags)})")
    return lines


@pytest.fixture(scope="session")
def fx() -> Fixtures:
    return Fixtures()


@pytest.fixture(scope="session")
def engine():
    from pkmn_engine.showdown_sim import ShowdownSimEngine, available

    if not available():
        pytest.skip("needs node and a built Showdown (scripts/setup_showdown.sh; set SHOWDOWN_DIR)")
    with ShowdownSimEngine(seed=1) as e:
        yield e


@pytest.fixture(scope="session")
def recorder(request, engine):
    cfg = request.config
    try:
        backend = make_backend(cfg.getoption("--eval-backend"), engine, allow_spend=cfg.getoption("--eval-allow-spend"),
                               max_usd=cfg.getoption("--eval-max-usd"))
    except EvalConfigError as e:
        pytest.exit(str(e), returncode=2)
    rec = EvalRecorder(backend, cfg.getoption("--eval-strict"), cfg.getoption("--eval-repeats"))
    yield rec
    cfg._eval_recorder = rec  # for the terminal summary, which runs after fixtures are torn down


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return "unknown"


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    rec = getattr(config, "_eval_recorder", None)
    if rec is None or not rec.records:
        return
    meta = {"backend": rec.backend.name, "repeats": rec.repeats, "commit": _commit(), "cases": len(rec.records)}
    out = config.getoption("--eval-out")
    summary = write_outputs(Path(out), rec.records, meta) if out else summarize(rec.records, meta)
    terminalreporter.section("decision eval report")
    terminalreporter.write(render_markdown(summary))
    misses = [r for r in rec.records if not r.passed][:8]
    if misses:
        terminalreporter.write_line("")
        terminalreporter.write_line("first misses:")
        for r in misses:
            terminalreporter.write_line(f"  {r.tag}/{r.kind} {r.case_id}: {r.message[:160]}")
    if out:
        terminalreporter.write_line(f"written to {out}")
