"""Copies of a hosted Arena bot.

Showdown allows one login per username, and each ``arena.serve`` process plays
one battle at a time, so the hosted Arena runs several processes per bot.
Copy 1 keeps the bot's name (``Mewtwo``). Copy 2 is ``Mewtwo2``, copy 3
is ``Mewtwo3``, and so on. ``deploy/arena.env`` sets how many copies run, and
``deploy/arena-guard.js`` reserves the same usernames. A reserved name with
digits on the end is the same reservation.

Each bot also has variants that accept only another battle format. The
long-timer copies (``MewtwoLong``) take ``gen9randombattlelongtimer``, whose
clock suits agents that call an LLM every turn. The gen9ou copies (``MewtwoOU``) take ``gen9ou``
and play a team from ``arena/teams/gen9ou/`` (``arena.serve`` picks one for each battle); their
results are a board of their own. ``VARIANTS`` is the single source
for the usernames, the agent lookup, the roster and the format a copy serves. The plain copies
also accept the trainer-lineup formats (``arena.trainers``) on the same process.

The names are Pokémon, weakest to strongest, so a reader can guess how the bot
plays and how hard it is to beat. The last name is the boss the leaderboard
ranks against. CLI ids (``random``, ``v1-search``, ...) are unchanged.

Two settings are per bot. ``DECISION_TIMEOUTS`` gives a bot a longer clock than the
500 ms default (Arceus searches for about a second a decision), and ``MAX_COPIES``
caps how many copies of it run however many ``deploy/arena.env`` asks for (Arceus
starts a Node lookahead process per copy). Both are keyed by the bot's base name,
so ``ArceusLong`` and ``Arceus2`` follow ``Arceus``.
"""

from __future__ import annotations

import re
from typing import Mapping, NamedTuple

DEFAULT_FORMAT = "gen9randombattle"
LONG_TIMER_FORMAT = "gen9randombattlelongtimer"
OU_FORMAT = "gen9ou"

# Showdown username, weakest to strongest, and the keyword for
# ``python -m arena.serve --agent``. The last entry is the leaderboard boss.
# None of these end in a digit. arena-guard strips trailing digits to find the
# base, so a base like ``Porygon2`` would not reserve its copy ``Porygon22``.
HOSTED_BOTS: tuple[tuple[str, str], ...] = (
    ("Magikarp", "random"),
    ("Rampardos", "max-power"),
    ("Alakazam", "v0-heuristic"),
    ("Mewtwo", "v1-search"),
    ("Arceus", "v2-pokechamp"),
)

DEFAULT_TIMEOUT = 0.5  # seconds per decision, the CPU League's clock

# Seconds per decision for a bot that needs more than DEFAULT_TIMEOUT. ``arena.serve`` uses it
# when ``--timeout`` isn't given. Arceus is a hosted opponent that does not meet the CPU
# League's 500 ms rule: about 0.8 s a decision on a 10-core Mac, more on the 2-vCPU server.
# A missed deadline plays a random move and 3 misses in a row forfeit, so this leaves room.
DECISION_TIMEOUTS: dict[str, float] = {"Arceus": 10.0}

# The most copies of a bot, per variant, whatever ARENA_INSTANCES and ARENA_LONG_TIMER_INSTANCES say.
# Arceus is 1 normal and 1 long-timer copy (Arceus, ArceusLong): each copy starts a Node lookahead process.
MAX_COPIES: dict[str, int] = {"Arceus": 1}


class Variant(NamedTuple):
    """A way to host every bot: ``Mewtwo`` plus ``suffix``, serving one battle format."""

    suffix: str
    battle_format: str
    instances_var: str  # the deploy/arena.env setting for how many copies run
    trainers: bool = False  # also accepts the trainer-lineup formats (arena.trainers)


VARIANTS: tuple[Variant, ...] = (
    Variant("", DEFAULT_FORMAT, "ARENA_INSTANCES", trainers=True),
    Variant("Long", LONG_TIMER_FORMAT, "ARENA_LONG_TIMER_INSTANCES"),
    Variant("OU", OU_FORMAT, "ARENA_OU_INSTANCES"),
)

# Lowercase username -> agent keyword, for every variant. ``canonical_agent_spec`` is the lookup.
BOT_AGENTS = {(name + variant.suffix).lower(): spec for variant in VARIANTS for name, spec in HOSTED_BOTS}
_FORMATS = {(name + variant.suffix).lower(): variant.battle_format for variant in VARIANTS for name, _spec in HOSTED_BOTS}
_TRAINER_BOTS = {(name + variant.suffix).lower() for variant in VARIANTS if variant.trainers for name, _spec in HOSTED_BOTS}

SHOWDOWN_USERNAME_MAX = 18

_NON_ID = re.compile(r"[^a-z0-9]+")


def to_id(name: str) -> str:
    """Showdown userid. Case, spaces and punctuation drop out.

    The same folding as ``deploy/arena-guard.js`` ``toId`` and the leaderboard.
    """
    return _NON_ID.sub("", name.lower())


def is_hosted_username(name: str) -> bool:
    """True if ``name`` is a hosted bot, or that bot with digits on the end.

    ``Mewtwo``, ``mewtwo2`` and ``Mew Two`` are Mewtwo. ``Mew`` and ``Mewtwotwo``
    are not. Same trailing-digit rule as ``isReserved`` in ``arena-guard.js``.
    """
    ident = to_id(name)
    if not ident:
        return False
    if ident in BOT_AGENTS:
        return True
    base = ident.rstrip("0123456789")
    return bool(base) and base != ident and base in BOT_AGENTS


def format_for_username(name: str) -> str:
    """The battle format a hosted username serves, with or without a copy number.

    ``MewtwoLong`` and ``MewtwoLong2`` serve the long-timer format, ``MewtwoOU`` serves ``gen9ou``.
    Any other name gets the default.
    """
    return _FORMATS.get(to_id(name).rstrip("0123456789"), DEFAULT_FORMAT)


def serves_trainer_formats(name: str) -> bool:
    """True for a hosted bot (any copy) that accepts trainer-lineup challenges, such as ``Mewtwo2``."""
    return to_id(name).rstrip("0123456789") in _TRAINER_BOTS


def boss_username() -> str:
    """The boss: the last hosted bot, which plays about even with Mewtwo (#200). The leaderboard ranks win rate against it."""
    return HOSTED_BOTS[-1][0]


def _base_name(name: str) -> str:
    """The hosted bot a username belongs to, with its variant suffix and copy number dropped, or ``""``.

    ``ArceusLong2`` is ``Arceus``. Matching ignores case, like ``to_id``."""
    ident = to_id(name).rstrip("0123456789")
    for bot, _spec in HOSTED_BOTS:
        for variant in VARIANTS:
            if ident == (bot + variant.suffix).lower():
                return bot
    return ""


def decision_timeout(name: str) -> float:
    """Seconds a hosted username gets per decision: ``DEFAULT_TIMEOUT`` unless ``DECISION_TIMEOUTS`` says otherwise."""
    return DECISION_TIMEOUTS.get(_base_name(name), DEFAULT_TIMEOUT)


def instance_usernames(base: str, count: int) -> list[str]:
    """Showdown usernames for ``count`` copies of one bot.

    The first username is ``base`` itself, so an existing challenge to
    ``Mewtwo`` still reaches a copy. Later copies are ``base`` with the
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
    """Usernames for every copy of every bot, in ``bases`` order.

    A bot in ``MAX_COPIES`` gets at most that many copies, ``MAX_COPIES`` or ``count``, whichever is fewer."""
    names: list[str] = []
    for base in bases:
        base = base.strip()
        if base:
            cap = MAX_COPIES.get(_base_name(base))
            names.extend(instance_usernames(base, count if cap is None else min(count, cap)))
    if len(names) != len(set(names)):
        raise ValueError(f"bot instance usernames collide: {names}")
    return names


def roster_from_env(env: Mapping[str, str]) -> list[str]:
    """Usernames of every hosted copy for a ``deploy/arena.env``, variant by variant.

    ``ARENA_BOTS`` names the bots. The default variant needs ``ARENA_INSTANCES``
    of at least 1; another variant's setting may be 0 or unset to run none.
    A bot in ``MAX_COPIES`` runs no more copies than that, whatever the counts are.
    """
    bases = env["ARENA_BOTS"].split()
    names: list[str] = []
    for variant in VARIANTS:
        count = int(env.get(variant.instances_var, "").strip() or ("0" if variant.suffix else "1"))
        if count == 0 and variant.suffix:
            continue
        names.extend(expand_roster([base + variant.suffix for base in bases], count))
    return names


def canonical_agent_spec(spec: str) -> str:
    """Map a hosted username, with or without a copy number, to an agent keyword.

    ``Mewtwo`` and ``mewtwo2`` both load ``v1-search``, and ``Arceus`` loads ``v2-pokechamp``. Keywords, file paths,
    and any other username pass through unchanged.
    """
    key = spec.strip().lower()
    base = key.rstrip("0123456789")
    suffix = key[len(base):]
    if base in BOT_AGENTS and (suffix == "" or suffix.isdigit()):
        return BOT_AGENTS[base]
    return spec
