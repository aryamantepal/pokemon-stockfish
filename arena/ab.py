"""A two-tier A/B harness for agent configs: ``python -m arena.ab``.

It plays one or more challenger configs and a control side by side against the same opponent, with each
config's environment variables (the PokeChamp agents read ``POKECHAMP_*``), and writes a run folder whose
README records the prediction, command, configs, commit, machine and start time before any battle is played,
then the results table after.

Tiers
    1. Screen: every config plays ``--screen-battles`` (default 100) against ``--opponent``.
    2. Confirm: each challenger that was not dropped plays ``--confirm-battles`` (default 300) *fresh* battles,
       side by side with a fresh control run. The verdict uses these battles alone: choosing a challenger
       because it looked good in tier 1 and then pooling those battles would flatter it.
    3. Held out (optional, ``--heldout OPP ...``): the control and every challenger not found worse in tier 2 play
       ``--heldout-battles`` against each other opponent. Reported in their own tables. They decide nothing.

Stopping rule
    The difference is challenger minus control in win rate, with Newcombe's 95% interval (``arena.stats``).
    - Tier 1 drops a challenger only if the interval's upper bound is below ``-drop-margin`` points (default 0): it is
      clearly worse. With 100 battles each the interval is about 13 points either side, so only a gap of that size
      drops anything. Everything else advances.
    - Tier 2 reads: "better" if the lower bound is above 0, "worse" if the upper bound is below 0, else "no measured
      difference". Nothing is adopted automatically.
    Both rules are checked against 95% intervals once per challenger per tier, with no correction for the number of
    challengers: with many challengers, expect the odd "better" by chance, and re-run it.

Engine: ``--engine local`` (default, ``arena.local``) or ``--engine showdown`` with ``--server`` (a running server).
Every config in a stage plays at the same time (``--workers`` battles each with the local engine, one at a time on a
server), so the configs share the machine's load. Nothing here calls a paid API unless an agent you name does.
The table's last column is each config's fast-sim fallbacks by reason against its opponent's, read from the per-battle JSONL
(so a mirror shows each seat's own count). ``--no-fallback`` stops the run at the first fallback instead.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from arena.runner import format_fallbacks, sum_reasons, validate_fallback_fields
from arena.stats import difference_interval, two_proportion_z, wilson_interval

ROOT = Path(__file__).resolve().parent.parent
STRICT_EXIT_CODE = 2  # what ``arena.run --no-fallback`` exits with after a fallback
RESULTS_START, RESULTS_END = "<!-- results:start -->", "<!-- results:end -->"


@dataclass(frozen=True)
class Config:
    """One side of the experiment: a label, an agent (keyword or path) and environment variables."""

    name: str
    agent: str
    env: Tuple[Tuple[str, str], ...] = ()

    def describe(self) -> str:
        env = " ".join(f"{k}={v}" for k, v in self.env) or "(no env)"
        return f"{self.name}: agent {self.agent}, {env}"


def parse_config(text: str, default_agent: str) -> Config:
    """``NAME[=AGENT][:KEY=VAL,KEY=VAL]``. The agent defaults to ``default_agent``."""
    head, _, env_text = text.partition(":")
    name, _, agent = head.partition("=")
    name = name.strip()
    if not name or not re.fullmatch(r"[\w.\-]+", name):
        raise ValueError(f"bad config name in {text!r}: use letters, digits, '.', '_' and '-'")
    env = []
    for pair in filter(None, (p.strip() for p in env_text.split(","))):
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise ValueError(f"bad environment setting {pair!r} in {text!r}: expected KEY=VALUE")
        env.append((key, value))
    return Config(name, agent.strip() or default_agent, tuple(env))


# --- statistics and the stopping rule ----------------------------------------------------------------


@dataclass
class ArmResult:
    """One config's battles against one opponent in one stage, read from its JSONL and its log."""

    config: Config
    opponent: str
    wins: int = 0
    n: int = 0
    mean_ms: float = 0.0  # mean of the per-battle mean decision times
    max_ms: float = 0.0
    timeouts: int = 0
    random_moves: int = 0
    exceptions: int = 0
    unplayed: int = 0  # battles left out of wins and n: the challenger never chose an action
    # Decisions made on the fast sim instead of the lookahead engine, by reason, for the config's own agent and its opponent
    fallbacks: Dict[str, int] = field(default_factory=dict)
    opponent_fallbacks: Dict[str, int] = field(default_factory=dict)
    elapsed_s: float = 0.0

    @property
    def rate(self) -> float:
        return self.wins / self.n if self.n else 0.0


@dataclass
class Comparison:
    diff: float  # challenger minus control, a fraction
    low: float
    high: float
    z: float
    p: float


def compare(challenger: ArmResult, control: ArmResult) -> Comparison:
    low, high = difference_interval(challenger.wins, challenger.n, control.wins, control.n)
    z, p = two_proportion_z(challenger.wins, challenger.n, control.wins, control.n)
    return Comparison(challenger.rate - control.rate, low, high, z, p)


def screen_decision(cmp: Comparison, drop_margin: float = 0.0) -> str:
    """Tier 1: "drop" only if the 95% interval's upper bound is below ``-drop_margin`` (a fraction), else "advance"."""
    return "drop" if cmp.high < -drop_margin else "advance"


def confirm_verdict(cmp: Comparison) -> str:
    """Tier 2: "better" (lower bound above 0), "worse" (upper bound below 0) or "no measured difference"."""
    if cmp.low > 0:
        return "better"
    if cmp.high < 0:
        return "worse"
    return "no measured difference"


def read_arm(config: Config, opponent: str, jsonl: Path, elapsed_s: float = 0.0) -> ArmResult:
    """Totals from one arm's per-battle JSONL. A record without the fallback fields raises ``MissingFallbackFields``."""
    arm = ArmResult(config, opponent, elapsed_s=elapsed_s)
    means: List[float] = []
    records: List[Dict[str, Any]] = []
    if jsonl.exists():
        for number, line in enumerate(jsonl.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            r = json.loads(line)
            validate_fallback_fields(r, f"{jsonl} line {number}")
            records.append(r)
            if r.get("unplayed"):  # the challenger never chose an action (see arena.runner.battle_record)
                arm.unplayed += 1
                continue
            arm.n += 1
            arm.wins += r["outcome"] == "win"
            means.append(r["latency_mean_ms"])
            arm.max_ms = max(arm.max_ms, r["latency_max_ms"])
            arm.timeouts += r["timeouts"]
            arm.random_moves += r["random_moves"]
            arm.exceptions += r["agent_exceptions"]
    arm.mean_ms = sum(means) / len(means) if means else 0.0
    arm.fallbacks = sum_reasons(records, "challenger")
    arm.opponent_fallbacks = sum_reasons(records, "benchmark")
    return arm


# --- running arms -------------------------------------------------------------------------------------


def arm_command(
    config: Config, opponent: str, n: int, jsonl: Path, *, engine: str, workers: int, timeout: float,
    server: str, battle_format: str, extra: Sequence[str] = (),
) -> List[str]:
    cmd = [
        sys.executable, "-m", "arena.run", "--challenger", config.agent, "--benchmark", opponent,
        "--engine", engine, "--matches", str(n), "--format", battle_format, "--timeout", str(timeout),
        "--results-jsonl", str(jsonl),
    ]
    cmd += ["--workers", str(workers)] if engine == "local" else ["--server", server]
    return cmd + list(extra)


def run_stage(
    arms: Sequence[Tuple[Config, str, int]], out_dir: Path, stage: str, *, engine: str, workers: int,
    timeout: float, server: str, battle_format: str, extra: Sequence[str] = (),
) -> List[ArmResult]:
    """Plays every (config, opponent, battles) at the same time and returns each one's results."""
    procs = []
    started = time.monotonic()
    for config, opponent, n in arms:
        stem = f"{stage}-{config.name}-vs-{opponent.replace('/', '_')}"
        jsonl, log = out_dir / f"{stem}.jsonl", out_dir / f"{stem}.out"
        env = {**os.environ, "PYTHONPATH": str(ROOT), "LANGFUSE_HOST": "", "LANGFUSE_BASE_URL": "", **dict(config.env)}
        cmd = arm_command(config, opponent, n, jsonl, engine=engine, workers=workers, timeout=timeout,
                          server=server, battle_format=battle_format, extra=extra)
        with open(log, "w", encoding="utf-8") as out:
            proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
        procs.append((proc, config, opponent, jsonl, log))
    results = []
    stopped: List[str] = []
    for proc, config, opponent, jsonl, log in procs:
        code = proc.wait()
        if code != 0:
            print(f"warning: {config.name} vs {opponent} exited with {code}; see {log}", file=sys.stderr)
        results.append(read_arm(config, opponent, jsonl, time.monotonic() - started))
        if code == STRICT_EXIT_CODE and "--no-fallback" in extra:
            stopped.append(f"{config.name} vs {opponent} (see {log})")
    if stopped:
        raise RuntimeError("--no-fallback stopped the run: " + "; ".join(stopped))
    return results


# --- the README ---------------------------------------------------------------------------------------


def machine_description() -> str:
    cpu = platform.processor() or platform.machine()
    memory = ""
    if sys.platform == "darwin":
        try:
            cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or cpu
            memory = f", {int(subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True).stdout) // 2**30} GB"
        except (ValueError, OSError):
            pass
    try:
        load = ", load average at start " + " / ".join(f"{x:.1f}" for x in os.getloadavg())
    except OSError:
        load = ""
    return f"{platform.platform()}, {cpu}, {os.cpu_count()} cores{memory}{load}"


def git_commit() -> str:
    def run(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()

    sha = run("rev-parse", "HEAD") or "unknown"
    return sha + (" (uncommitted changes)" if run("status", "--porcelain", "--untracked-files=no") else "")


def readme_skeleton(
    title: str, prediction: str, command: str, configs: Sequence[Config], control: Config, settings: Dict[str, object],
    commit: str, machine: str, started: str,
) -> str:
    lines = [
        f"# {title}", "",
        "## Prediction (written before any battle was played)", "", prediction, "",
        "## Setup", "",
        f"- **Command:** `{command}`",
        f"- **Commit:** `{commit}`",
        f"- **Machine:** {machine}",
        f"- **Started:** {started}",
        f"- **Control:** {control.describe()}",
    ]
    lines += [f"- **Challenger:** {c.describe()}" for c in configs]
    lines += [f"- **{k}:** {v}" for k, v in settings.items()]
    lines += ["", "## Results", "", RESULTS_START, "(running)", RESULTS_END, ""]
    return "\n".join(lines)


def _fmt_fallbacks(arm: ArmResult) -> str:
    return f"{format_fallbacks(arm.fallbacks)} / {format_fallbacks(arm.opponent_fallbacks)}"


def _fmt_flags(arm: ArmResult) -> str:
    parts = [f"{v} {k}" for k, v in (("timeouts", arm.timeouts), ("random moves", arm.random_moves),
                                     ("exceptions", arm.exceptions)) if v]
    if arm.unplayed:
        parts.append(f"{arm.unplayed} unplayed (left out of wins and n)")
    return ", ".join(parts) or "none"


def results_table(arms: Sequence[ArmResult], control: ArmResult) -> str:
    """A markdown table of one stage: each arm against ``control`` (the control row has no comparison)."""
    rows = [
        "| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks (config / opponent) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm in arms:
        lo, hi = wilson_interval(arm.wins, arm.n)
        if arm is control:
            vs = z = p = "(control)"
        else:
            c = compare(arm, control)
            vs, z, p = f"{c.diff * 100:+.1f} pts ({c.low * 100:+.1f} to {c.high * 100:+.1f})", f"{c.z:.2f}", f"{c.p:.2f}"
        rows.append(
            f"| {arm.config.name} | {arm.wins} | {arm.n} | {arm.rate * 100:.0f}% ({lo * 100:.0f}-{hi * 100:.0f}%) | {vs} | {z} | {p} | "
            f"{arm.mean_ms:,.0f} ms / {arm.max_ms:,.0f} ms | {_fmt_flags(arm)} | {_fmt_fallbacks(arm)} |"
        )
    return "\n".join(rows)


def fill_results(readme: Path, body: str) -> None:
    """Replaces what is between the results markers (the skeleton's placeholder, or an earlier fill)."""
    text = readme.read_text(encoding="utf-8")
    start, end = text.index(RESULTS_START), text.index(RESULTS_END)
    readme.write_text(text[: start + len(RESULTS_START)] + "\n" + body.strip() + "\n" + text[end:], encoding="utf-8")


# --- the experiment -----------------------------------------------------------------------------------


@dataclass
class Experiment:
    out_dir: Path
    control: Config
    challengers: List[Config]
    opponent: str
    screen_battles: int = 100
    confirm_battles: int = 300
    heldout: List[str] = field(default_factory=list)
    heldout_battles: int = 100
    drop_margin: float = 0.0
    engine: str = "local"
    workers: int = 1
    timeout: float = 0.5
    server: str = "localhost:8000"
    battle_format: str = "gen9randombattle"
    no_fallback: bool = False


def run_experiment(exp: Experiment, readme: Path) -> str:
    """Runs the tiers and writes the results into ``readme``. Returns the results markdown."""
    run = lambda arms, stage: run_stage(
        arms, exp.out_dir, stage, engine=exp.engine, workers=exp.workers, timeout=exp.timeout,
        server=exp.server, battle_format=exp.battle_format, extra=["--no-fallback"] if exp.no_fallback else [],
    )
    sections: List[str] = []

    def publish() -> None:
        fill_results(readme, "\n\n".join(sections) + "\n\n(running)")

    # Tier 1
    stage = run([(c, exp.opponent, exp.screen_battles) for c in [exp.control, *exp.challengers]], "s1")
    control1, arms1 = stage[0], stage[1:]
    verdicts = {a.config.name: screen_decision(compare(a, control1), exp.drop_margin) for a in arms1}
    sections.append(
        f"### Tier 1: screen, {exp.screen_battles} battles each against {exp.opponent}\n\n{results_table(stage, control1)}\n\n"
        + "\n".join(
            f"- **{name}:** {'dropped, clearly worse (the 95% interval for the difference is below ' + format(0 - exp.drop_margin * 100, 'g') + ' points)' if v == 'drop' else 'advances'}"
            for name, v in verdicts.items()
        )
    )
    publish()
    survivors = [c for c in exp.challengers if verdicts[c.name] == "advance"]

    # Tier 2
    not_worse: List[Config] = []
    if survivors:
        stage = run([(c, exp.opponent, exp.confirm_battles) for c in [exp.control, *survivors]], "s2")
        control2, arms2 = stage[0], stage[1:]
        lines = []
        for a in arms2:
            cmp = compare(a, control2)
            verdict = confirm_verdict(cmp)
            if verdict != "worse":
                not_worse.append(a.config)
            lines.append(f"- **{a.config.name}:** {verdict} ({cmp.diff * 100:+.1f} points, 95% interval {cmp.low * 100:+.1f} to {cmp.high * 100:+.1f}).")
        sections.append(
            f"### Tier 2: confirm, {exp.confirm_battles} fresh battles each against {exp.opponent}\n\n"
            f"{results_table(stage, control2)}\n\n" + "\n".join(lines)
        )
        publish()
    else:
        sections.append("### Tier 2: not run\n\nEvery challenger was dropped in tier 1.")

    # Held out
    if exp.heldout and not_worse:
        for opponent in exp.heldout:
            stage = run([(c, opponent, exp.heldout_battles) for c in [exp.control, *not_worse]], f"h-{opponent.replace('/', '_')}")
            sections.append(
                f"### Held out: {exp.heldout_battles} battles each against {opponent}\n\nNot tuned on, and decides nothing.\n\n"
                f"{results_table(stage, stage[0])}"
            )
            publish()
    elif exp.heldout:
        sections.append("### Held out: not run\n\nNo challenger got through tier 2.")

    body = "\n\n".join(sections)
    fill_results(readme, body)
    return body


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Two-tier A/B test of agent configs (see the module docstring).")
    p.add_argument("--name", required=True, help="Run name; the folder is results/<name>-<date> unless --out-dir is set.")
    p.add_argument("--predict", required=True, help='Your prediction, written to the README before launch, e.g. "challenger +3 points".')
    p.add_argument("--agent", required=True, help="Default agent (keyword or path) for every config.")
    p.add_argument("--control", default="control", help="Control config: NAME[=AGENT][:KEY=VAL,...]. Default: 'control' (the agent as is).")
    p.add_argument("--challenger", action="append", required=True, help="A challenger config, repeatable: NAME[=AGENT][:KEY=VAL,...].")
    p.add_argument("--opponent", default="v1-search", help="The opponent the configs are tuned against. Default: v1-search.")
    p.add_argument("--screen-battles", type=int, default=100)
    p.add_argument("--confirm-battles", type=int, default=300)
    p.add_argument("--drop-margin", type=float, default=0.0, help="Points. Tier 1 drops a challenger whose interval's upper bound is below minus this. Default: 0.")
    p.add_argument("--heldout", nargs="*", default=[], help="Other opponents to report on after tier 2 (e.g. v0-heuristic v1-search).")
    p.add_argument("--heldout-battles", type=int, default=100)
    p.add_argument("--engine", choices=["local", "showdown"], default="local", help="Default: local (the fast runner).")
    p.add_argument("--workers", type=int, default=None, help="--engine local: battles at once per config. Default: half the cores split across the configs.")
    p.add_argument("--server", default="localhost:8000", help="--engine showdown: host:port of a running server.")
    p.add_argument("--timeout", type=float, default=0.5, help="Seconds per decision. Default: 0.5.")
    p.add_argument("--format", default="gen9randombattle")
    p.add_argument("--no-fallback", action="store_true",
                   help="Pass --no-fallback to every arena.run: an arm stops at the first fast-sim fallback and exits nonzero.")
    p.add_argument("--out-dir", default=None)
    args = p.parse_args(argv)

    if not args.predict.strip():
        p.error("--predict must say what you expect before the run")
    try:
        control = parse_config(args.control, args.agent)
        challengers = [parse_config(c, args.agent) for c in args.challenger]
    except ValueError as e:
        p.error(str(e))
    names = [control.name, *(c.name for c in challengers)]
    if len(set(names)) != len(names):
        p.error(f"config names must differ: {names}")
    from arena.local import default_workers

    workers = args.workers or max(1, default_workers() // len(names))
    today = datetime.date.today().isoformat()
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / "results" / f"{args.name}-{today}"
    out_dir.mkdir(parents=True, exist_ok=True)
    readme = out_dir / "README.md"
    settings = {
        "Opponent": args.opponent, "Engine": args.engine, "Format": args.format, "Clock": f"{args.timeout:g} s a decision",
        "Battles": f"{args.screen_battles} each in tier 1, {args.confirm_battles} each in tier 2"
                   + (f", {args.heldout_battles} each against {', '.join(args.heldout)}" if args.heldout else ""),
        "Drop rule": f"tier 1 drops a challenger only if the upper 95% bound of (challenger - control) is below {0 - args.drop_margin:g} points",
        "Parallelism": (f"{workers} workers per config" if args.engine == "local" else f"server {args.server}, one battle at a time per config"),
    }
    readme.write_text(readme_skeleton(
        args.name, args.predict.strip(), "python -m arena.ab " + shlex.join(argv if argv is not None else sys.argv[1:]),
        challengers, control, settings, git_commit(), machine_description(),
        datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
    ), encoding="utf-8")
    exp = Experiment(
        out_dir=out_dir, control=control, challengers=challengers, opponent=args.opponent,
        screen_battles=args.screen_battles, confirm_battles=args.confirm_battles, heldout=args.heldout,
        heldout_battles=args.heldout_battles, drop_margin=args.drop_margin / 100, engine=args.engine,
        workers=workers, timeout=args.timeout, server=args.server, battle_format=args.format,
        no_fallback=args.no_fallback,
    )
    print(f"Run folder: {out_dir}")
    print(run_experiment(exp, readme))
    return 0


if __name__ == "__main__":
    sys.exit(main())
