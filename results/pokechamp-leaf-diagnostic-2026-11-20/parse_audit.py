"""Step 4: audit ``parse_score`` over the logged DeepSeek leaf replies, and check its edge cases.

Reads every ``evaluate`` row under ``results/pokechamp-ablation-2026-11-20/llm-leaf``. Prints markdown and writes
``parse_audit.json`` (the numbers the README quotes).

    python results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.py
"""

from __future__ import annotations

import collections
import glob
import json
import re
import statistics

from common import HERE, LOG_GLOB

from agents.pokechamp.prompts import parse_score

EDGE_CASES = [  # (reply, what a reader would mean)
    ("53", 0.53), ("53.", 0.53), ("Score: 7/10", 0.70), ("0.6", 0.60), ("100", 1.0), ("I'd say 60-65", 0.625),
    ("1", 0.01), ("0", 0.0), ("0.5", 0.5), ("65%", 0.65), ("no idea", 0.5), ("", 0.5), ("-5", 0.0),
    ("Turn 3: 55", 0.55), ("150", 1.0), ("57.5", 0.575),
]


def audit(path_glob: str) -> dict:
    replies = []
    for path in glob.glob(path_glob):
        with open(path, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if (row.get("meta") or {}).get("role") == "evaluate" and row.get("response") is not None:
                    replies.append(row["response"])
    n = len(replies)
    no_number = [r for r in replies if re.search(r"-?\d*\.?\d+", r) is None]
    plain_int = [r for r in replies if re.fullmatch(r"\s*\d+\s*", r)]
    scores = [parse_score(r) for r in replies]
    points = [round(s * 100, 4) for s in scores]
    values = collections.Counter(round(p, 2) for p in points)
    return {
        "rows": n,
        "regex_fail_silent_0.5": len(no_number),
        "non_integer_text": n - len(plain_int),
        "non_integer_examples": collections.Counter(r.strip()[:60] for r in replies if not re.fullmatch(r"\s*\d+\s*", r)).most_common(8),
        "non_integer_parsed_below_0.10": sum(parse_score(r) < 0.10 for r in replies if not re.fullmatch(r"\s*\d+\s*", r)),
        "top_raw": collections.Counter(r.strip()[:30] for r in replies).most_common(12),
        "mean": statistics.mean(scores), "sd": statistics.pstdev(scores),
        "min": min(scores), "max": max(scores),
        "share_45_60": sum(45 <= p <= 60 for p in points) / n,
        "share_30_70": sum(30 <= p <= 70 for p in points) / n,
        "share_multiple_of_5": sum(abs(p / 5 - round(p / 5)) < 1e-6 for p in points) / n,
        "share_multiple_of_10": sum(abs(p / 10 - round(p / 10)) < 1e-6 for p in points) / n,
        "share_exactly_50": values[50.0] / n,
        "distinct_values": len(values),
        "histogram_10pt": {f"{lo}-{lo + 9}": sum(lo <= int(p) < lo + 10 for p in points if p < 100) + (sum(p >= 100 for p in points) if lo == 90 else 0)
                           for lo in range(0, 100, 10)},
        "top_values": [(v, c) for v, c in values.most_common(12)],
    }


def main() -> None:
    result = audit(str(LOG_GLOB / "*" / "*.jsonl"))
    result["edge_cases"] = [{"reply": r, "parsed": parse_score(r), "reader_meaning": m,
                             "agrees": abs(parse_score(r) - m) < 1e-9} for r, m in EDGE_CASES]
    (HERE / "parse_audit.json").write_text(json.dumps(result, indent=1))
    n = result["rows"]
    print(f"Leaf replies audited: {n}")
    print(f"- no number found (silent 0.5): {result['regex_fail_silent_0.5']}")
    print(f"- not a bare integer: {result['non_integer_text']} {result['non_integer_examples']}")
    print(f"- of those, parsed below 0.10: {result['non_integer_parsed_below_0.10']}")
    print(f"- parsed score mean {result['mean']:.3f}, sd {result['sd']:.3f}, range {result['min']}-{result['max']}")
    print(f"- in 45-60: {result['share_45_60']:.1%}; in 30-70: {result['share_30_70']:.1%}; exactly 50: {result['share_exactly_50']:.1%}")
    print(f"- multiple of 5: {result['share_multiple_of_5']:.1%}; of 10: {result['share_multiple_of_10']:.1%}; distinct values {result['distinct_values']}")
    print("\n| score band | replies |\n|---|---|")
    for band, c in result["histogram_10pt"].items():
        print(f"| {band} | {c} ({c / n:.1%}) |")
    print("\nMost common raw replies:", result["top_raw"])
    print("\n| reply | parsed | reader means | agrees |\n|---|---|---|---|")
    for e in result["edge_cases"]:
        print(f"| `{e['reply']}` | {e['parsed']} | {e['reader_meaning']} | {'yes' if e['agrees'] else '**no**'} |")


if __name__ == "__main__":
    main()
