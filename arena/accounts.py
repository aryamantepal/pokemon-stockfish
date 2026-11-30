"""Challenger accounts on the hosted Arena: the league lookup the bots use, and the maintainer's tools.

A challenger registers the name they are logged in under with ``/arenaregister human|cpu|llm``.
The Showdown process (``deploy/arena-accounts.js``) makes a random token, shows it to that user
once, and writes the account to a JSON file: the name, the league the user declared, a created
time and the SHA-256 of the token. The token itself is never stored. Logging in as a registered
name needs the token (``/trn <name>,0,arenatoken:<token>``). The league is what the challenger
said. Nothing checks it.

``arena.serve --accounts FILE`` looks the challenger up in that file when a battle ends and puts
``"league"`` in the result line, so the leaderboard can split people from CPU League and LLM League
agents. A name with no account gets no ``league`` and is listed as unverified.

    python -m arena.accounts --file /var/lib/arena/accounts.json list
    python -m arena.accounts --file /var/lib/arena/accounts.json delete SomeName
    python -m arena.accounts --file /var/lib/arena/accounts.json set-league SomeName llm

``delete`` frees the name, for a challenger who lost their token. The server re-reads the file when
it changes, so no restart is needed. Run these as the ``arena`` user, so the file stays readable by
the server and the bots.

``attach_token_login`` makes a poke-env client log in with a token. ``deploy/site/prompt.md`` has the
same few lines for people who do not have this repo.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import os
import sys
from pathlib import Path
from typing import Any, List, Mapping, Optional

from arena.bots import to_id

LEAGUES = ("human", "cpu", "llm")
STORE_VERSION = 1
TOKEN_PREFIX = "arenatoken:"


def load_accounts(path: str | Path) -> dict[str, dict[str, Any]]:
    """userid -> account from the store at ``path``. A missing or broken file is an empty store
    and a row that is not well formed is skipped, the same reading as ``parseStore`` in
    ``deploy/arena-accounts.js``."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = doc.get("accounts") if isinstance(doc, dict) and doc.get("version") == STORE_VERSION else None
    if not isinstance(rows, dict):
        return {}
    accounts: dict[str, dict[str, Any]] = {}
    for ident, row in rows.items():
        if not isinstance(row, dict) or to_id(ident) != ident or row.get("league") not in LEAGUES:
            continue
        token_hash = row.get("tokenHash")
        if not isinstance(token_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", token_hash):  # parseStore's rule
            continue
        accounts[ident] = row
    return accounts


def league_for(path: Optional[str | Path], name: str) -> Optional[str]:
    """The league ``name`` registered in, or None when it has no account (or there is no store)."""
    if not path:
        return None
    account = load_accounts(path).get(to_id(name))
    return account["league"] if account else None


def _save(path: str | Path, accounts: Mapping[str, Mapping[str, Any]]) -> None:
    """Replaces the store atomically, so a reader sees the old file or the new one."""
    target = Path(path)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    doc = {"version": STORE_VERSION, "accounts": accounts}
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, indent=1) + "\n")
    os.replace(tmp, target)


def delete_account(path: str | Path, name: str) -> bool:
    """Removes the account for ``name``. False when there was none."""
    accounts = load_accounts(path)
    if accounts.pop(to_id(name), None) is None:
        return False
    _save(path, accounts)
    return True


def set_league(path: str | Path, name: str, league: str) -> bool:
    """Changes an account's league. False when there is no account."""
    if league not in LEAGUES:
        raise ValueError(f"league must be one of {', '.join(LEAGUES)}, not {league!r}")
    accounts = load_accounts(path)
    account = accounts.get(to_id(name))
    if account is None:
        return False
    account["league"] = league
    _save(path, accounts)
    return True


def attach_token_login(player: Any, token: str) -> None:
    """Makes a poke-env ``player`` log in with a registered account's token, and starts it listening.

    Build the player with ``start_listening=False`` and the name you registered in
    ``AccountConfiguration``, then call this. Listening starts here so the login is in place before the
    server's first message arrives. The token is sent in a websocket message over TLS, never in a URL."""
    ps_client = player.ps_client

    async def log_in(split_message: List[str]) -> None:
        await ps_client.send_message(f"/trn {ps_client.username},0,{TOKEN_PREFIX}{token}")

    ps_client.log_in = log_in
    ps_client._listening_coroutine = asyncio.run_coroutine_threadsafe(ps_client.listen(), ps_client.loop)


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="List, delete or change the Arena's challenger accounts.")
    parser.add_argument("--file", default=os.environ.get("ARENA_ACCOUNTS_FILE"),
                        help="The accounts file. Default: $ARENA_ACCOUNTS_FILE.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Show every account (never a token).")
    delete = commands.add_parser("delete", help="Delete an account so its name is free again.")
    delete.add_argument("name")
    change = commands.add_parser("set-league", help="Change the league an account declared.")
    change.add_argument("name")
    change.add_argument("league", choices=LEAGUES)
    args = parser.parse_args(argv)
    if not args.file:
        parser.error("pass --file or set ARENA_ACCOUNTS_FILE")

    if args.command == "list":
        accounts = load_accounts(args.file)
        for ident in sorted(accounts):
            row = accounts[ident]
            print(f"{row.get('name', ident)}\t{row['league']}\t{row.get('created', '')}")
        print(f"{len(accounts)} accounts", file=sys.stderr)
    elif args.command == "delete":
        if not delete_account(args.file, args.name):
            sys.exit(f"no account for {args.name!r}")
        print(f"deleted {args.name}")
    else:
        if not set_league(args.file, args.name, args.league):
            sys.exit(f"no account for {args.name!r}")
        print(f"{args.name} is now {args.league}")


if __name__ == "__main__":
    main()
