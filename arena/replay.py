"""Pokémon Showdown battle-protocol recording and replay export.

The fast simulator records each match as Showdown protocol lines (``|switch|``,
``|move|``, ``|-damage|``, ...). ``arena.serve --replays`` passes the lines poke-env received from a
real Showdown battle to the same function. ``render_replay_html`` wraps lines in the
same standalone replay file the official client produces from its "Download
replay" button, so any match can be watched with Showdown's own battle renderer
(sprites, animations, HP bars) by opening the file in a browser.

Protocol reference: https://github.com/smogon/pokemon-showdown/blob/master/sim/SIM-PROTOCOL.md
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from pkmn_engine.bosses import trainer_names
from pkmn_engine.state import PokemonState

# Prefixes the engine uses to tag a Pokémon's owner, which are not part of the real
# species name (e.g. "Red-Pikachu", "P1-Cinderace"). The owners are the trainers in
# pkmn_engine/data/bosses/ and the simulator's sides.
_OWNER_PREFIX = re.compile(r"^(?:(?:%s)(?:'s\s+|-)|P\d+-)" % "|".join(map(re.escape, sorted(trainer_names()))), re.IGNORECASE)

DEFAULT_AVATARS = ("scientist", "scientistf")

DEFAULT_FORMAT = "[Gen 9] Pokémon Stockfish Arena"
REPLAY_EMBED_URL = "https://play.pokemonshowdown.com/js/replay-embed.js"


def showdown_species(name: str) -> str:
    """Maps an engine species label to the real Showdown species name."""
    return _OWNER_PREFIX.sub("", name.strip())


def _clean(text: str) -> str:
    """Strips characters that would break a protocol line."""
    return re.sub(r"[|\r\n]", " ", str(text)).strip()


class ProtocolLog:
    """Accumulates Showdown protocol lines for one singles battle."""

    def __init__(
        self,
        p1_name: str,
        p2_name: str,
        team1: Sequence[PokemonState],
        team2: Sequence[PokemonState],
        battle_format: str = DEFAULT_FORMAT,
        p1_avatar: str = DEFAULT_AVATARS[0],
        p2_avatar: str = DEFAULT_AVATARS[1],
    ):
        self.lines: List[str] = []
        self.names = {"p1": _clean(p1_name), "p2": _clean(p2_name)}
        self._nicknames: Dict[int, str] = {}
        for team in (team1, team2):
            self._assign_nicknames(team)

        self.lines += [
            "|gametype|singles",
            f"|player|p1|{self.names['p1']}|{_clean(p1_avatar)}|",
            f"|player|p2|{self.names['p2']}|{_clean(p2_avatar)}|",
            f"|teamsize|p1|{len(team1)}",
            f"|teamsize|p2|{len(team2)}",
            "|gen|9",
            f"|tier|{_clean(battle_format)}",
            "|",
            "|start",
        ]

    def _assign_nicknames(self, team: Sequence[PokemonState]) -> None:
        # Nicknames must be unique per side or the client merges the two Pokémon.
        seen: Dict[str, int] = {}
        for mon in team:
            base = showdown_species(mon.species)
            seen[base] = seen.get(base, 0) + 1
            self._nicknames[id(mon)] = base if seen[base] == 1 else f"{base} {seen[base]}"

    def _ident(self, side: str, mon: PokemonState) -> str:
        nickname = self._nicknames.get(id(mon)) or showdown_species(mon.species)
        return f"{side}a: {_clean(nickname)}"

    @staticmethod
    def _hp(mon: PokemonState) -> str:
        if mon.is_fainted:
            return "0 fnt"
        status = f" {mon.status}" if mon.status else ""
        return f"{mon.current_hp}/{mon.max_hp}{status}"

    @staticmethod
    def _tera_type(mon: PokemonState) -> str:
        return (mon.tera_type or mon.types[0]).capitalize()

    def switch(self, side: str, mon: PokemonState) -> None:
        details = f"{showdown_species(mon.species)}, L{mon.level}"
        if mon.terastallized:
            # Showdown appends the Tera type to details once revealed; clients match on it.
            details += f", tera:{self._tera_type(mon)}"
        self.lines.append(f"|switch|{self._ident(side, mon)}|{details}|{self._hp(mon)}")

    def turn(self, number: int) -> None:
        self.lines += ["|", f"|turn|{number}"]

    def terastallize(self, side: str, mon: PokemonState) -> None:
        self.lines.append(f"|-terastallize|{self._ident(side, mon)}|{self._tera_type(mon)}")

    def move(
        self,
        side: str,
        attacker: PokemonState,
        move_name: str,
        target_side: str,
        defender: PokemonState,
        damage: int,
        type_multiplier: float,
        is_status: bool = False,
        inflicted: Optional[str] = None,
    ) -> None:
        target = self._ident(target_side, defender)
        self.lines.append(f"|move|{self._ident(side, attacker)}|{_clean(move_name)}|{target}")
        if is_status:
            # The fast sim models only status moves that inflict a major status.
            self.lines.append(f"|-status|{target}|{inflicted}" if inflicted else f"|-fail|{self._ident(side, attacker)}")
            return
        if type_multiplier == 0.0:
            self.lines.append(f"|-immune|{target}")
            return
        if type_multiplier > 1.0:
            self.lines.append(f"|-supereffective|{target}")
        elif type_multiplier < 1.0:
            self.lines.append(f"|-resisted|{target}")
        if damage > 0:
            self.lines.append(f"|-damage|{target}|{self._hp(defender)}")
        if defender.is_fainted:
            self.lines.append(f"|faint|{target}")
        elif inflicted:
            self.lines.append(f"|-status|{target}|{inflicted}")

    def cant(self, side: str, mon: PokemonState) -> None:
        """``mon`` could not move: asleep, frozen or fully paralyzed."""
        self.lines.append(f"|cant|{self._ident(side, mon)}|{mon.status}")

    def residual(self, side: str, mon: PokemonState) -> None:
        """End-of-turn burn or poison damage."""
        ident = self._ident(side, mon)
        self.lines.append(f"|-damage|{ident}|{self._hp(mon)}|[from] {'psn' if mon.status == 'tox' else mon.status}")
        if mon.is_fainted:
            self.lines.append(f"|faint|{ident}")

    def miss(
        self,
        side: str,
        attacker: PokemonState,
        move_name: str,
        target_side: str,
        defender: PokemonState,
    ) -> None:
        target = self._ident(target_side, defender)
        source = self._ident(side, attacker)
        self.lines.append(f"|move|{source}|{_clean(move_name)}|{target}|[miss]")
        self.lines.append(f"|-miss|{source}|{target}")

    def win(self, winner_name: Optional[str]) -> None:
        self.lines.append("|")
        if winner_name is not None and winner_name in self.names.values():
            self.lines.append(f"|win|{_clean(winner_name)}")
        else:
            self.lines.append("|tie")


def render_replay_html(
    protocol: Sequence[str],
    p1_name: str,
    p2_name: str,
    battle_format: str = DEFAULT_FORMAT,
    replay_id: str = "pokemon-stockfish",
    home_url: Optional[str] = None,
) -> str:
    """Builds a standalone replay file matching Showdown's ``BattleLog.createReplayFile``.
    With ``home_url`` the heading links there."""
    fmt, n1, n2 = (html.escape(s) for s in (battle_format, p1_name, p2_name))
    heading = f'<a href="{html.escape(home_url, quote=True)}">{fmt}</a>' if home_url else fmt
    # Escaping "/" keeps "</script>" from ever appearing inside the log block.
    log_data = "\n".join(protocol).replace("/", "\\/")
    return (
        "<!DOCTYPE html>\n"
        '<meta charset="utf-8" />\n'
        "<!-- version 1 -->\n"
        f"<title>{fmt} replay: {n1} vs. {n2}</title>\n"
        "<style>html,body{font-family:Verdana,sans-serif;font-size:10pt;margin:0;padding:0;}"
        "body{padding:12px 0;}</style>\n"
        '<div class="wrapper replay-wrapper" style="max-width:1180px;margin:0 auto">\n'
        f'<input type="hidden" name="replayid" value="{html.escape(replay_id, quote=True)}" />\n'
        '<div class="battle"></div><div class="battle-log"></div>'
        '<div class="replay-controls"></div><div class="replay-controls-2"></div>\n'
        f'<h1 style="font-weight:normal;text-align:center"><strong>{heading}</strong><br />{n1} vs. {n2}</h1>\n'
        f'<script type="text/plain" class="battle-log-data">{log_data}</script>\n'
        "</div>\n"
        "<script>\n"
        "let daily = Math.floor(Date.now()/1000/60/60/24);"
        f"document.write('<script src=\"{REPLAY_EMBED_URL}?version'+daily+'\"></'+'script>');\n"
        "</script>\n"
    )


def write_replay(
    directory: str | Path,
    replay_id: str,
    protocol: Sequence[str],
    p1_name: str,
    p2_name: str,
    battle_format: str = DEFAULT_FORMAT,
) -> Path:
    """Writes a replay file to ``directory/<replay_id>.html`` and returns its path."""
    out_dir = Path(directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "-", replay_id) or "replay"
    path = out_dir / f"{safe_id}.html"
    path.write_text(
        render_replay_html(protocol, p1_name, p2_name, battle_format, replay_id=safe_id),
        encoding="utf-8",
    )
    return path
