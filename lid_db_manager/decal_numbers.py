"""Decal numbers that two mods both use, found before a save and moved during it.

Every decal is a row of master_skill, and two of its columns are numbers that
must belong to one decal only:

    no_steam   its place in the Steam game's decal list (and the "No." shown)
    no         the same number for the other platforms

The game files a decal under that number, so when two decals share one, only
one of them shows up properly - which is what happened when Kaos' Decals and
the Crossover pack both started their decals at list number 330. Zero is not a
number here: it is how the 39 console-only decals say "not in the list", and
they all share it on purpose.

Nothing else hangs off these numbers. A player's own decals are kept by the
decal's id (BrgUserData.FindPsSkill(Mid)), and the icon file is named after the
id too, so moving a decal to a free number changes where it sits in the list and
the number printed next to it - nothing a player owns.

Who keeps a shared number, in this order:

1. the decal that has it in the clean database;
2. a decal the game already had, over one a mod added;
3. the one that got there first: the clean database's own row order for the
   game's decals, the order mods are applied in for added ones.

Everyone else moves to the next free numbers above the highest one in use, in
that same order, so a pack's decals stay together and in their own order.

``plan`` works this out from what each mod changes, for the mod list to say
before anything is saved. ``fix`` does it to the database at the end of a save,
inside the same transaction, and returns what it moved for the log. Both use
the same rules, so what the list says is what the save does.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

TABLE = "master_skill"
COLUMNS = ("no_steam", "no")
LABELS = {"no_steam": "decal list number", "no": "decal number (other platforms)"}


@dataclass(frozen=True)
class Vanilla:
    """The clean database's decals: per column, id -> number, plus row order."""

    numbers: dict[str, dict[str, int]]
    order: dict[str, int]  # id -> its rowid in the clean database

    @property
    def ids(self) -> set[str]:
        return set(self.order)


@dataclass(frozen=True)
class Move:
    decal: str
    column: str
    old: int
    new: int


@dataclass
class Clash:
    """Decals of ``mover`` sharing numbers with decals of ``keeper``.

    ``keeper`` is a mod id, or "" when the numbers are the game's own.
    """

    column: str
    keeper: str
    mover: str
    moves: list[Move] = field(default_factory=list)

    def numbers(self) -> str:
        return number_ranges(sorted(move.old for move in self.moves))

    def targets(self) -> str:
        return number_ranges(sorted(move.new for move in self.moves))


def number_ranges(values: list[int]) -> str:
    """[330, 331, 332, 340] -> "330-332, 340"."""
    parts: list[str] = []
    start = previous = None
    for value in values:
        if start is None:
            start = previous = value
        elif value == previous + 1:
            previous = value
        else:
            parts.append(f"{start}-{previous}" if previous != start else f"{start}")
            start = previous = value
    if start is not None:
        parts.append(f"{start}-{previous}" if previous != start else f"{start}")
    return ", ".join(parts)


def _columns(con: sqlite3.Connection) -> list[str]:
    try:
        names = [row[1] for row in con.execute(f'PRAGMA table_info("{TABLE}")')]
    except sqlite3.Error:
        return []
    return [column for column in COLUMNS if column in names] if "id" in names else []


def read_vanilla(db_path: Path) -> Vanilla:
    """The clean database's decal numbers. Read-only."""
    con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
    try:
        columns = _columns(con)
        numbers: dict[str, dict[str, int]] = {column: {} for column in COLUMNS}
        order: dict[str, int] = {}
        if columns:
            select = ", ".join(f'"{c}"' for c in columns)
            for row in con.execute(f'SELECT rowid, id, {select} FROM "{TABLE}"'):
                order[row[1]] = row[0]
                for column, value in zip(columns, row[2:]):
                    if isinstance(value, int):
                        numbers[column][row[1]] = value
        return Vanilla(numbers, order)
    finally:
        con.close()


def _decide(holders: dict[str, int], rank: dict[str, tuple], vanilla: Vanilla, column: str,
            used: set[int]) -> list[Move]:
    """Who moves, and where to: ``holders`` is decal id -> number (all > 0),
    ``rank`` decal id -> where it stands in rule 3. ``used`` is every number in
    the column, and gains the new ones."""
    by_number: dict[int, list[str]] = {}
    for decal, number in holders.items():
        by_number.setdefault(number, []).append(decal)
    clean = vanilla.numbers.get(column, {})

    def standing(decal: str, number: int) -> tuple:
        return (clean.get(decal) != number, decal not in vanilla.order, rank[decal])

    movers: list[tuple[tuple, str, int]] = []
    for number, decals in by_number.items():
        if len(decals) < 2:
            continue
        decals.sort(key=lambda decal: standing(decal, number))
        movers.extend((standing(decal, number), decal, number) for decal in decals[1:])
    movers.sort()
    moves = []
    following = max(used, default=0) + 1
    for _, decal, number in movers:
        while following in used:
            following += 1
        moves.append(Move(decal, column, number, following))
        used.add(following)
    return moves


def plan(mods: list, delta_for, vanilla: Vanilla) -> list[Clash]:
    """The clashes ticking ``mods`` (in load order) gives, and what a save
    would move. ``delta_for(mod)`` is that mod's changes measured against the
    clean database (manager.mod_delta), or None when that cannot be worked out.
    """
    clashes: list[Clash] = []
    for column in COLUMNS:
        holders = {decal: number for decal, number in vanilla.numbers.get(column, {}).items()}
        owner: dict[str, str] = {}
        rank: dict[str, tuple] = {decal: (0, row, 0) for decal, row in vanilla.order.items()}
        for index, mod in enumerate(mods):
            delta = delta_for(mod)
            if delta is None:
                continue
            for table_delta in delta.tables:
                if table_delta.table != TABLE or "id" not in table_delta.columns:
                    continue
                where_id = table_delta.columns.index("id")
                where = (table_delta.columns.index(column)
                         if column in table_delta.columns else None)
                for count, row in enumerate(table_delta.inserts):
                    decal = row[where_id]
                    if where is not None:
                        holders[decal] = row[where]
                        owner[decal] = mod.id
                    rank.setdefault(decal, (1, index, count))
                for update in table_delta.updates:
                    if column in update.changes and table_delta.key_columns == ["id"]:
                        decal = update.key[0]
                        holders[decal] = update.changes[column]
                        owner[decal] = mod.id
                        rank.setdefault(decal, (1, index, 0))
                for key in table_delta.deletes:
                    if table_delta.key_columns == ["id"]:
                        holders.pop(key[0], None)
        numbered = {decal: number for decal, number in holders.items()
                    if isinstance(number, int) and number > 0}
        used = set(numbered.values())
        moves = _decide(numbered, rank, vanilla, column, used)
        # Group the moves by the two mods involved, for one line per pair.
        keepers: dict[int, str] = {}
        for decal, number in numbered.items():
            if not any(move.decal == decal for move in moves):
                keepers.setdefault(number, decal)
        grouped: dict[tuple[str, str], Clash] = {}
        for move in moves:
            kept = keepers.get(move.old, "")
            pair = (owner.get(kept, ""), owner.get(move.decal, ""))
            clash = grouped.setdefault(pair, Clash(column, pair[0], pair[1]))
            clash.moves.append(move)
        clashes.extend(grouped.values())
    return clashes


def fix(con: sqlite3.Connection, vanilla: Vanilla) -> list[Move]:
    """Move every decal sharing a number to a free one, in ``con``'s open
    transaction. Returns the moves; an empty list when nothing shares."""
    columns = _columns(con)
    if not columns:
        return []
    select = ", ".join(f'"{c}"' for c in columns)
    rows = con.execute(f'SELECT rowid, id, {select} FROM "{TABLE}"').fetchall()
    moves: list[Move] = []
    for position, column in enumerate(columns):
        holders = {row[1]: row[2 + position] for row in rows
                   if isinstance(row[2 + position], int) and row[2 + position] > 0}
        rank = {row[1]: ((0, vanilla.order[row[1]], 0) if row[1] in vanilla.order
                         else (1, row[0], 0)) for row in rows}
        used = set(holders.values())
        found = _decide(holders, rank, vanilla, column, used)
        for move in found:
            con.execute(f'UPDATE "{TABLE}" SET "{column}" = ? WHERE id = ?', (move.new, move.decal))
        moves.extend(found)
    return moves
