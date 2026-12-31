"""Verify trained TinyPolicy checkpoints on a live local Pokémon Showdown server via poke-env (--engine showdown).

Starts pokemon-stockfish/.showdown on localhost:8000, plays real websocket battles through poke-env,
writes per-battle JSONL logs, records results to Qualia's runtime table when available, and stops the server cleanly.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arena.stats import wilson_interval


def wait_port(host: str, port: int, timeout: float = 30.0) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            if sock.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.3)
    return False


def summarize_jsonl(path: Path) -> Dict[str, Any]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    n = len(rows)
    wins = sum(1 for r in rows if r["outcome"] == "win")
    losses = sum(1 for r in rows if r["outcome"] == "loss")
    draws = sum(1 for r in rows if r["outcome"] == "draw")
    score = wins + 0.5 * draws
    low, high = wilson_interval(round(score), n) if n > 0 else (0.0, 1.0)
    return {
        "matches": n,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "win_rate": score / n if n > 0 else 0.0,
        "wilson_low": low,
        "wilson_high": high,
        "avg_turns": sum(r.get("turns", 0) for r in rows) / max(1, n),
        "avg_latency_ms": sum(r.get("latency_mean_ms", 0.0) for r in rows) / max(1, n),
        "timeouts": sum(r.get("timeouts", 0) for r in rows),
    }


async def record_qualia(rows: List[Dict[str, Any]]) -> None:
    try:
        import qualia
    except ImportError:
        return
    if not rows:
        return
    tbl = qualia.table(
        "ppo-ablation-showdown-verify",
        title="Live local Showdown server verification via poke-env",
        replace_own=True,
    )
    records = [{k: v for k, v in r.items() if k != "row_id"} for r in rows]
    row_ids = [str(r["row_id"]) for r in rows]
    receipt = await tbl.write(records, row_ids=row_ids)
    await tbl.flush()
    print(f"[QUALIA] Wrote {len(records)} live Showdown verification rows (id={receipt.get('table_id') or receipt.get('claim_id')})",
          flush=True)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Verify TinyPolicy checkpoints on live local Showdown server via poke-env.")
    p.add_argument("--checkpoints", nargs="+", required=True, help="LABEL=PATH entries, e.g. shaped-separate=checkpoints/.../last.pt")
    p.add_argument("--opponents", nargs="+", default=["random", "max-power", "v0-heuristic"])
    p.add_argument("--matches", type=int, default=20)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--out", type=Path, default=ROOT / "results" / "tinypolicy-ppo-shaped-critic" / "showdown_verify")
    args = p.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    showdown_bin = ROOT / ".showdown" / "pokemon-showdown"
    log_file = args.out / "showdown_server.log"
    server_proc: Optional[subprocess.Popen[Any]] = None
    started_here = False

    if not wait_port("127.0.0.1", args.port, timeout=1.0):
        lf = open(log_file, "w", encoding="utf-8")
        server_proc = subprocess.Popen(
            ["node", str(showdown_bin), "start", "--no-security", "--port", str(args.port)],
            cwd=str(ROOT / ".showdown"),
            stdout=lf,
            stderr=subprocess.STDOUT,
        )
        started_here = True
        if not wait_port("127.0.0.1", args.port, timeout=30.0):
            server_proc.terminate()
            raise RuntimeError(f"Local Pokémon Showdown failed to listen on port {args.port}; see {log_file}")
        print(f"[SHOWDOWN] Started local server on ws://localhost:{args.port}/showdown/websocket (pid={server_proc.pid})",
              flush=True)
    else:
        print(f"[SHOWDOWN] Using already-running server on port {args.port}", flush=True)

    rows: List[Dict[str, Any]] = []
    try:
        for spec in args.checkpoints:
            label, raw_path = spec.split("=", 1)
            ckpt = Path(raw_path).resolve()
            for opp in args.opponents:
                jf = args.out / f"{label}-vs-{opp}.jsonl"
                env = dict(os.environ)
                env["PYTHONPATH"] = str(ROOT) + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
                env["TINYPOLICY_CHECKPOINT"] = str(ckpt)
                env.setdefault("LANGFUSE_HOST", "")
                cmd = [
                    sys.executable, "-m", "arena.run",
                    "--engine", "showdown",
                    "--challenger", "agents/tinypolicy/agent.py",
                    "--benchmark", opp,
                    "--matches", str(args.matches),
                    "--results-jsonl", str(jf),
                ]
                t0 = time.perf_counter()
                subprocess.check_call(cmd, cwd=str(ROOT), env=env)
                dt = time.perf_counter() - t0
                st = summarize_jsonl(jf)
                print(f"[LIVE SHOWDOWN] {label} vs {opp}: {st['wins']}/{st['matches']} "
                      f"({100*st['win_rate']:.1f}%, 95% {100*st['wilson_low']:.1f}%-{100*st['wilson_high']:.1f}%) "
                      f"in {dt:.1f}s, lat={st['avg_latency_ms']:.2f}ms", flush=True)
                rows.append({
                    "row_id": f"live:{label}:{opp}",
                    "arm": label,
                    "opponent": opp,
                    "engine": "showdown-websocket",
                    **st,
                })
    finally:
        if started_here and server_proc is not None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server_proc.kill()
            print("[SHOWDOWN] Stopped local server cleanly.", flush=True)

    (args.out / "verify_summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    asyncio.run(record_qualia(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
