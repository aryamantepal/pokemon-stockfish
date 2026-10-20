"""Copies of a hosted Arena bot.

Showdown allows one login per username, and each ``arena.serve`` process plays
one battle at a time, so the hosted Arena runs several processes per bot.
Copy 1 keeps the bot's name (``SearchBot``). Copy 2 is ``SearchBot2``, copy 3
is ``SearchBot3``, and so on. ``deploy/arena.env`` sets how many
copies, and ``deploy/showdown-config.js`` reserves the same usernames.
"""

from __future__ import annotations

# Showdown username of a hosted bot -> keyword for ``python -m arena.serve --agent``.
BOT_AGENTS = {
    "randombot": "random",
    "maxpowerbot": "max-power",
    "heuristicbot": "v0-heuristic",
    "searchbot": "v1-search",
}

SHOWDOWN_USERNAME_MAX = 18


def instance_usernames(base: str, count: int) -> list[str]:
    """Showdown usernames for ``count`` copies of one bot.

    The first username is ``base`` itself, so an existing challenge to
    ``SearchBot`` still reaches a copy. Later copies are ``base`` with the
    copy number appended.
    """
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ValueError(f"instance count must be a positive integer, got {count!r}")
    names = []
    for i in range(1, count + 1):
        name = base if i == 1 else f"{base}{i}"
        if not (name.isalnum() and 1 <= len(name) <= SHOWDOWN_USERNAME_MAX):
            raise ValueError(f"{name!r} is not a Showdown username (1-{SHOWDOWN_USERNAME_MAX} letters or digits)")
        names.append(name)
    return names


def expand_roster(bases: list[str], count: int) -> list[str]:
    """Usernames for every copy of every bot, in ``bases`` order."""
    names: list[str] = []
    for base in bases:
        base = base.strip()
        if base:
            names.extend(instance_usernames(base, count))
    if len(names) != len(set(names)):
        raise ValueError(f"bot instance usernames collide: {names}")
    return names


def canonical_agent_spec(spec: str) -> str:
    """Map a copy's username to the agent keyword ``load_agent_from_path`` expects.

    ``SearchBot2`` and ``searchbot2`` both load SearchBot. Keywords, file paths,
    and the unsuffixed username pass through unchanged.
    """
    key = spec.strip().lower()
    base = key.rstrip("0123456789")
    suffix = key[len(base):]
    if base in BOT_AGENTS and suffix.isdigit():
        return BOT_AGENTS[base]
    return spec


def merge_result_logs(parts: list[str]) -> str:
    """Concatenate per-copy JSONL texts the way the front page does.

    ``deploy/site/index.html`` fetches each copy's file and runs ``parts.join('\\n')``
    before the existing per-line parse. A missing file contributes an empty
    string; the blank line that creates is skipped by that parse, so every
    finished battle still counts toward the same bot.
    """
    return "\n".join(parts)
