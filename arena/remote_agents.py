"""Agents hosted on another machine, such as PokeChamp on the maintainer's Mac.

Unlike the reference bots (``arena.bots``) they don't run on the Arena server. They connect
out to its websocket, log in with a shared secret (``arena.remote``) and play one battle at a
time. The server records their results itself (``deploy/arena-remote.js``), so a board can't
be faked from the agent's side.

``REMOTE_AGENTS`` is the roster. ``deploy/arena.env`` (``ARENA_REMOTE_AGENTS``) reserves the
same names for the server, and ``deploy/site/index.html`` has a board for each. Tests keep the
three in step.
"""

from __future__ import annotations

from typing import NamedTuple

from arena.bots import DEFAULT_FORMAT, LONG_TIMER_FORMAT, to_id


class RemoteAgent(NamedTuple):
    name: str  # Showdown username; letters and digits, no trailing digit
    league: str  # which league's boards it is on
    model: str  # disclosure: the model(s) used and the approach
    credit: str  # attribution shown on its board
    credit_url: str  # where the credit links (the code)
    paper_url: str  # and the paper
    formats: tuple[str, ...]  # battle formats it accepts, first is its main one

    @property
    def secret_variable(self) -> str:
        """The environment variable holding its shared secret, on the server and on its machine."""
        return secret_variable(self.name)


def secret_variable(name: str) -> str:
    return "ARENA_SECRET_" + to_id(name).upper()


REMOTE_AGENTS: tuple[RemoteAgent, ...] = (
    RemoteAgent(
        name="PokeChamp",
        league="LLM League",
        model="Mistral Small (mistral-small-latest) inside one turn of minimax search: it proposes our moves, predicts the opponent's and scores each outcome.",
        credit="PokéChamp by Seth Karten, Nguyen and Jin (ICML 2025)",
        credit_url="https://github.com/sethkarten/pokechamp",
        paper_url="https://arxiv.org/abs/2503.04094",
        formats=(LONG_TIMER_FORMAT, DEFAULT_FORMAT),
    ),
)


def find_remote_agent(name: str) -> RemoteAgent | None:
    """The roster entry for a Showdown username, ignoring case and spaces. ``None`` if it isn't one."""
    ident = to_id(name)
    for agent in REMOTE_AGENTS:
        if to_id(agent.name) == ident:
            return agent
    return None
