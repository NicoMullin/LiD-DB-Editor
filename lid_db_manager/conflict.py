"""Conflict and dependency analysis across the enabled mod list.

    two mods on the same (table, column) AND the same rows  -> serious
    two text_replace mods on the same matched row           -> serious
    update_set + text_replace                               -> no conflict
    a mod's declared conflicts_with                         -> serious
    two mods copying the same game file                     -> serious
    two mods changing the same object inside a package      -> serious
    two mods changing different objects in one package      -> no conflict
    two mods' decals on the same decal number                -> warning (manager.conflicts;
                                                                moved on save, decal_numbers)

**Only the same box counts.** One mod changing a weapon's damage and another
changing the same weapon's durability is not a conflict - same row, different
column. Two mods changing that weapon's damage is. So a conflict needs all three
to line up: the same table, the same rows, and the same column.

Sharing a table reports nothing, and neither does sharing a row. SQL too opaque
to say which column it writes reports nothing either, because "might be the same
box" is exactly the guess this used to make. ``RawSqlPatch.resolved_targets``
therefore does the real work: it reads the assigned column names out of plain
UPDATEs, through [bracket] quoting and around string literals, so that two
third-party .sql mods editing the same cell are still caught.

A mod can suppress raw-SQL warnings for tables it knows its SQL leaves alone by
listing them in ``raw_sql_files_do_not_touch``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlite3

from .mod import Mod
from .mod_loader import out_of_order_requirements
from .patch import RawSqlPatch, TextReplacePatch, UpdateSetPatch
from .upk import scriptmerge

KIND_COLUMN = "column"
KIND_TEXT = "text"
KIND_DECLARED = "declared"
KIND_ASSET = "asset"
KIND_OBJECT = "object"
# One mod already does what another does (the second names it in "covered_by"),
# so ticking both is harmless but pointless - said once, instead of as a clash
# for every box they share.
KIND_COVERED = "covered"
# Two mods' decals on the same decal number (decal_numbers). Not two writes to
# one cell - different rows - so the cell analysis never sees it; the manager
# adds these, with the whole sentence in ``detail``.
KIND_DECAL_NUMBER = "decal-number"

# How bad a clash is. Every clash found here is SERIOUS by now: the same cells,
# or the same file, written by both mods, so one mod's values are provably lost.
# WARNING is what a missing or out-of-order requirement gets - worth a look, but
# nothing is being overwritten.
SERIOUS = "serious"
WARNING = "warning"


@dataclass
class Conflict:
    """Two enabled mods that write the same thing. The later one wins."""

    kind: str
    first: str
    second: str
    detail: str
    severity: str = WARNING

    def message(self) -> str:
        if self.kind == KIND_DECAL_NUMBER:
            return self.detail
        if self.kind == KIND_COVERED:
            # first is the mod that is covered, second the one that covers it
            return (f"{self.second} already does what {self.first} does, "
                    f"so {self.first} does not need to be ticked as well")
        return f"{self.first} and {self.second} both write {self.detail} - {self.second} wins"


@dataclass
class MissingRequirement:
    mod_id: str
    required_id: str
    installed: bool

    def message(self) -> str:
        if self.installed:
            return f"{self.mod_id} requires {self.required_id}, which is installed but not enabled"
        return f"{self.mod_id} requires {self.required_id}, which is not installed"


@dataclass
class OrderProblem:
    """A mod sits above something it requires in the load order."""

    mod_id: str
    required_id: str

    def message(self) -> str:
        return (
            f"{self.mod_id} is applied before {self.required_id}, which it requires - "
            f"move it below {self.required_id} in the load order"
        )


@dataclass
class ConflictReport:
    conflicts: list[Conflict] = field(default_factory=list)
    missing_requirements: list[MissingRequirement] = field(default_factory=list)
    order_problems: list[OrderProblem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.conflicts and not self.missing_requirements and not self.order_problems

    def for_mod(self, mod_id: str) -> list[str]:
        """Every message that mentions this mod, for the inline UI warning."""
        messages = [
            conflict.message()
            for conflict in self.conflicts
            if mod_id in (conflict.first, conflict.second)
        ]
        messages += [
            requirement.message()
            for requirement in self.missing_requirements
            if requirement.mod_id == mod_id
        ]
        messages += [
            problem.message() for problem in self.order_problems if problem.mod_id == mod_id
        ]
        return messages

    def messages_for(self, mod_id: str) -> list[tuple[str, str]]:
        """``for_mod``, but each message carries its own severity.

        The list's dot is one colour per mod, so it uses ``severity_for``. A
        panel showing the messages themselves can colour each one, and should:
        an overwritten cell painted the same yellow as "a mod it needs is not
        ticked" tells the reader they are the same kind of thing.
        """
        out = [
            (conflict.severity, conflict.message())
            for conflict in self.conflicts
            if mod_id in (conflict.first, conflict.second)
        ]
        out += [
            (WARNING, requirement.message())
            for requirement in self.missing_requirements
            if requirement.mod_id == mod_id
        ]
        out += [
            (WARNING, problem.message())
            for problem in self.order_problems
            if problem.mod_id == mod_id
        ]
        return out

    def severity_for(self, mod_id: str) -> str:
        """SERIOUS, WARNING, or "" when nothing mentions this mod."""
        if any(
            conflict.severity == SERIOUS and mod_id in (conflict.first, conflict.second)
            for conflict in self.conflicts
        ):
            return SERIOUS
        return WARNING if self.for_mod(mod_id) else ""


@dataclass
class _ModFootprint:
    """What one mod writes, split by patch kind.

    ``rows`` maps a table to the rowids the mod actually writes there, when
    those can be worked out against the live database. None means "cannot tell",
    which is what an INSERT or an unparseable statement gives, and without a
    database connection every entry is None. Nothing is reported from a None: a
    conflict has to be shown, so an unknown is silence rather than suspicion.
    """

    columns: set[tuple[str, str]] = field(default_factory=set)
    texts: set[tuple] = field(default_factory=set)
    rows: dict[str, set[int] | None] = field(default_factory=dict)
    asset_targets: set[str] = field(default_factory=set)
    # Packages this mod changes in place rather than copies over, and by which
    # kinds of patch - see _layers.
    layered: dict[str, set[str]] = field(default_factory=dict)
    copied: set[str] = field(default_factory=set)
    # Inside those packages: package name (lower case) -> {what: its name}.
    objects: dict[str, dict[tuple, str]] = field(default_factory=dict)
    # ...and the new data a package patch puts in each, for the ones it replaces.
    bodies: dict[str, dict[tuple, bytes]] = field(default_factory=dict)
    textures: dict[str, str] = field(default_factory=dict)

    def add_rows(self, table: str, rowids: set[int] | None) -> None:
        if table not in self.rows:
            self.rows[table] = rowids if rowids is None else set(rowids)
        elif self.rows[table] is None or rowids is None:
            self.rows[table] = None
        else:
            self.rows[table] |= rowids


# Patches that change a package in place. The asset runner lays any number of
# them on the same file one after another, so they all land - see
# asset_runner._stacks, which this mirrors. What can still clash is two of them
# changing the same object, which is compared object by object instead.
LAYERED_KINDS = ("package_bytes", "tfc_installer")


def _layers(left: _ModFootprint, right: _ModFootprint, target: str) -> bool:
    """Do both mods change ``target`` in a way the runner combines?"""
    if target in left.copied or target in right.copied:
        return False
    return bool(left.layered.get(target)) and bool(right.layered.get(target))


def _same_objects(left: _ModFootprint, right: _ModFootprint, target: str,
                  stock_body=None) -> list[str]:
    """The objects in ``target`` both mods change, by name.

    Not a function both replace where the two changes combine, which is what
    the asset runner then does (upk/scriptmerge.py). That needs the game's own
    function to compare with, from ``stock_body``; without it, it is a clash.
    """
    package = target.replace("\\", "/").rsplit("/", 1)[-1].lower()
    mine, theirs = left.objects.get(package, {}), right.objects.get(package, {})
    same = []
    for key in mine.keys() & theirs.keys():
        a = left.bodies.get(package, {}).get(key)
        b = right.bodies.get(package, {}).get(key)
        if a is not None and b is not None and stock_body is not None and key[0] == "export":
            stock = stock_body(package, key[1])
            if stock is not None and scriptmerge.merge(stock, a, b) is not None:
                continue
        same.append(mine[key])
    return sorted(same)


def _shown(names: list[str], limit: int = 3) -> str:
    more = f" and {len(names) - limit} more" if len(names) > limit else ""
    return ", ".join(names[:limit]) + more


def footprint(mod: Mod, con: sqlite3.Connection | None = None) -> _ModFootprint:
    excluded = set(mod.raw_sql_files_do_not_touch)
    result = _ModFootprint()
    for patch in mod.patches:
        if isinstance(patch, UpdateSetPatch):
            result.columns |= patch.targets()
        elif isinstance(patch, TextReplacePatch):
            result.texts |= patch.text_keys()
        elif isinstance(patch, RawSqlPatch):
            # Read the columns out of it where that can be done, and claim
            # nothing at all where it cannot. Claiming the whole table was the
            # old behaviour, and it produced warnings about mods that never met.
            resolved = patch.resolved_targets() or ()
            result.columns |= {
                (table, column) for table, column in resolved if table not in excluded
            }

        targets = patch.asset_targets()
        result.asset_targets |= targets
        in_place = (set(patch.transform_targets())
                    if getattr(patch, "type", None) in LAYERED_KINDS else set())
        for target in in_place:
            result.layered.setdefault(target, set()).add(patch.type)
        result.copied |= targets - in_place
        changed = getattr(patch, "changed_objects", None)
        if callable(changed):
            for package, found in changed().items():
                result.objects.setdefault(package, {}).update(found)
        bodies = getattr(patch, "changed_bodies", None)
        if callable(bodies):
            for package, found in bodies().items():
                result.bodies.setdefault(package, {}).update(found)
        textures = getattr(patch, "changed_textures", None)
        if callable(textures):
            result.textures.update(textures())

        if con is None:
            for table in patch.tables() - excluded:
                result.add_rows(table, None)
            continue
        try:
            touched = patch.touched_rows(con)
        except Exception:
            # Row detail is an optimisation; never let it break the mod list.
            touched = {table: None for table in patch.tables()}
        for table, rowids in touched.items():
            if table not in excluded:
                result.add_rows(table, rowids)
    return result


def _shared_rows(left: _ModFootprint, right: _ModFootprint, table: str) -> set[int] | None:
    """Rows both mods write in this table. None means "cannot tell - assume yes"."""
    a, b = left.rows.get(table), right.rows.get(table)
    if a is None or b is None:
        return None
    return a & b


def _row_detail(shared: set[int] | None) -> str:
    if shared is None:
        return ""
    return f" ({len(shared)} shared row(s))"


def _describe_text_key(key: tuple) -> str:
    table, column, match_items = key
    selector = ", ".join(f"{name}={value!r}" for name, value in match_items)
    return f"{table}.{column} [{selector}]"


def analyze(
    enabled: list[Mod],
    installed_ids: set[str] | None = None,
    con: sqlite3.Connection | None = None,
    stock_body=None,
) -> ConflictReport:
    """Compare every enabled mod against every other, in apply order.

    Pass a read-only connection to get row-level precision: two mods that write
    the same table in rows that never overlap then produce no warning at all.
    ``stock_body`` - asset_runner.stock_bodies - lets two mods changing the same
    function in ways that combine go unreported too.
    """
    report = ConflictReport()
    installed_ids = installed_ids if installed_ids is not None else {mod.id for mod in enabled}
    enabled_ids = {mod.id for mod in enabled}

    for mod in enabled:
        for required_id in mod.requires:
            if required_id not in enabled_ids:
                report.missing_requirements.append(
                    MissingRequirement(mod.id, required_id, required_id in installed_ids)
                )

    report.order_problems = [
        OrderProblem(mod_id, required_id)
        for mod_id, required_id in out_of_order_requirements(enabled)
    ]

    footprints = {mod.id: footprint(mod, con) for mod in enabled}

    for index, first in enumerate(enabled):
        for second in enabled[index + 1 :]:
            left, right = footprints[first.id], footprints[second.id]

            if second.id in first.conflicts_with or first.id in second.conflicts_with:
                report.conflicts.append(
                    Conflict(
                        KIND_DECLARED,
                        first.id,
                        second.id,
                        "each other (declared incompatible by the mod author)",
                        SERIOUS,
                    )
                )

            # A mod that says another already does its job: when both write the
            # same boxes, say that once instead of listing each box as a clash.
            # When they share nothing (the covering mod's part switched off),
            # there is nothing to say.
            if first.id in second.covered_by:
                covered, covering = second.id, first.id
            elif second.id in first.covered_by:
                covered, covering = first.id, second.id
            else:
                covered = covering = ""
            boxes = [(table, column) for table, column in sorted(left.columns & right.columns)
                     if _shared_rows(left, right, table)]
            if covered and boxes:
                report.conflicts.append(Conflict(KIND_COVERED, covered, covering, "", WARNING))
                boxes = []

            for table, column in boxes:
                shared = _shared_rows(left, right, table)
                # Same table, same rows, same column: the same box. (No row in
                # common, or no way to show one, is two mods minding their own
                # business, and guessing otherwise is the noise.)
                report.conflicts.append(
                    Conflict(
                        KIND_COLUMN,
                        first.id,
                        second.id,
                        f"{table}.{column}{_row_detail(shared)}",
                        SERIOUS,  # the same cells, provably overwritten
                    )
                )

            for key in sorted(left.texts & right.texts, key=str):
                report.conflicts.append(
                    Conflict(KIND_TEXT, first.id, second.id, _describe_text_key(key), SERIOUS)
                )

            # Two mods copying the same game file: last in load order wins,
            # same as a whole-table SQL dump. Changes laid one on top of the
            # other in the same package are not a conflict.
            for target in sorted(left.asset_targets & right.asset_targets):
                if _layers(left, right, target):
                    same = _same_objects(left, right, target, stock_body)
                    if same:
                        name = target.replace("\\", "/").rsplit("/", 1)[-1]
                        report.conflicts.append(
                            Conflict(KIND_OBJECT, first.id, second.id,
                                     f"the same part of {name} ({_shown(same)})", SERIOUS)
                        )
                    continue
                report.conflicts.append(
                    Conflict(KIND_ASSET, first.id, second.id, f"game file {target}", SERIOUS)
                )

            # A texture pack reaches every package holding a copy of the
            # texture, which is only known with the game in front of it - so
            # these are compared by texture rather than by package.
            same_textures = sorted(left.textures[k] for k in left.textures.keys()
                                   & right.textures.keys())
            if same_textures:
                report.conflicts.append(
                    Conflict(KIND_OBJECT, first.id, second.id,
                             f"the same texture ({_shown(same_textures)})", SERIOUS)
                )

    return report
