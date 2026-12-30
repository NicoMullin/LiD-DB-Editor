"""The five patch types a mod can be built from.

    update_set     - set columns on rows matching a WHERE clause
    text_replace   - find/replace inside a text row (master_text and friends)
    raw_sql        - inline SQL escape hatch
    raw_sql_file   - SQL read from a file next to mod.json
    asset_file     - copy game files (whole .upk packages) into the game folder

Every patch knows how to validate itself, describe what it will change, say
what needs snapshotting before it runs, and apply itself to an open connection.
The first four write the database; ``asset_file`` writes files on disk and is a
deliberate no-op against the connection - the real copy happens in a separate
step (see asset_runner) once the database transaction has committed.
"""

from __future__ import annotations

import os
import re
import struct
import sqlite3
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import exe_check_off, exe_checksums, vetted
from .asset_runner import forbidden_target_reason
from .errors import ApplyError, ModLoadError, ValidationError
from .settings import PLACEHOLDER, render_text
from .sqlutil import (
    bare_insert,
    column_names,
    compile_only,
    count_where,
    has_rowid,
    if_not_exists,
    inserts_already_present,
    is_transaction_control,
    parse_row_scope,
    quote_ident,
    row_already_there,
    rows_matching,
    sha256_file,
    split_statements,
    table_exists,
    tables_created_by,
    tables_in_script,
    tables_written_by,
)

# Past this many resolvable statements in one raw-SQL patch, stop working out
# individual rows and fall back to "the whole table" - the precision is not
# worth making the mod list sluggish.
ROW_SCOPE_STATEMENT_LIMIT = 2000

# Row-count ceiling for a whole-table snapshot taken on behalf of a raw-SQL
# patch. Past this we warn and fall back to the .db backup for revert.
FULL_TABLE_SNAPSHOT_LIMIT = 200_000

# How many rows a diff preview shows before it says "... and N more".
PREVIEW_ROW_LIMIT = 50

# How many statements a raw-SQL preview lists. A shared dump of whole tables
# runs to six figures of INSERTs: listing them all built a 23 MB block of text,
# and laying that out is what made the window go blank and look as though the
# program had died.
PREVIEW_STATEMENT_LIMIT = 40


@dataclass
class SnapshotSpec:
    """What the snapshotter should capture before a patch runs.

    ``kind`` is one of:

        "rows"  - specific columns of the rows a WHERE clause matches
        "keys"  - specific columns of named rows, addressed by primary key.
                  Used when a diff against vanilla has told us exactly which
                  rows a mod touches, so raw SQL no longer costs a whole-table
                  copy.
        "table" - every column of every row, for anything we cannot pin down
        "absent"- the table does not exist yet. Nothing to copy; reverting
                  means dropping whatever the mod created.
    """

    kind: str
    table: str
    columns: list[str] = field(default_factory=list)
    where: str | None = None
    params: tuple[Any, ...] = ()
    key_columns: list[str] = field(default_factory=list)
    keys: list[tuple] = field(default_factory=list)


@dataclass
class DiffRow:
    """One row's before/after, for the preview panel."""

    key: str
    before: str
    after: str


@dataclass
class DiffPreview:
    patch_summary: str
    table: str
    total_rows: int
    rows: list[DiffRow] = field(default_factory=list)
    note: str = ""


@dataclass
class PatchResult:
    rows_changed: int
    warnings: list[str] = field(default_factory=list)


class Patch:
    """Base class. Subclasses implement the hooks below."""

    type = "abstract"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        self.raw = data
        self.mod_dir = mod_dir
        self.index = index
        self.description: str = str(data.get("description", "") or "")
        # Whether this part is on when its mod is first switched on. A patch
        # that says "ships_on": false is an optional extra - it appears in the
        # list with its box clear and does nothing until somebody ticks it.
        # Anything that says nothing ships on, which is every mod so far.
        self.ships_on: bool = bool(data.get("ships_on", True))
        # What a player's decision to switch this part off is remembered
        # against. An explicit "id" survives the author reordering or inserting
        # patches; the positional fallback does not, so anything meant to be
        # toggled - an imported rework's tables, say - is given one.
        self.key: str = str(data.get("id") or "").strip() or f"#{index + 1}"
        # The player's chosen values, for a mod with settings. The JSON this
        # patch was built from is already filled in; this is for text read from
        # disk later, which is where a raw_sql_file's placeholders live.
        self.setting_values: dict = {}

    @property
    def part_label(self) -> str:
        """How this part is named in the list when it can be switched off."""
        return self.description.strip() or self.key

    # -- construction ----------------------------------------------------

    @staticmethod
    def from_dict(data: dict, mod_dir: Path, index: int) -> "Patch":
        if not isinstance(data, dict):
            raise ModLoadError(str(mod_dir.name), f"patch #{index + 1} is not a JSON object")
        patch_type = data.get("type")
        cls = _PATCH_TYPES.get(patch_type)
        if cls is None:
            known = ", ".join(sorted(_PATCH_TYPES))
            raise ModLoadError(
                str(mod_dir.name),
                f"patch #{index + 1} has unknown type {patch_type!r} (expected one of: {known})",
            )
        return cls(data, mod_dir, index)

    # -- hooks -----------------------------------------------------------

    def summary(self) -> str:
        raise NotImplementedError

    def tables(self) -> set[str]:
        """Tables this patch writes to."""
        raise NotImplementedError

    def targets(self) -> set[tuple[str, str]]:
        """(table, column) pairs written. "*" means "the whole table"."""
        raise NotImplementedError

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        """Raise ValidationError on a hard failure; return a list of warnings."""
        raise NotImplementedError

    def estimate_rows(self, con: sqlite3.Connection) -> int | None:
        return None

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        raise NotImplementedError

    def touched_rows(self, con: sqlite3.Connection) -> dict[str, set[int] | None]:
        """rowids this patch writes, per table.

        A value of None means "could not tell - assume every row". Conflict
        detection uses this to avoid warning about two mods that write the same
        table in places that never overlap.
        """
        return {table: None for table in self.tables()}

    def asset_targets(self) -> set[str]:
        """Game files this patch writes, as forward-slash paths under the game root.

        Empty for every patch that only touches the database. Conflict detection
        and ``Mod.asset_targets()`` read this uniformly, so nothing needs an
        isinstance check to notice an asset patch.
        """
        return set()

    def to_pristine(self, raw: bytes) -> bytes:
        """This file as it was before any mod touched it, as far as can be told.

        Only meaningful for a patch that *transforms* a game file rather than
        replacing it: the copy kept as the way back has to be the stock file,
        and the file on disk may already carry the change (installed by hand, or
        by a copy of this manager whose records were lost). A patch that can
        undo its own change to a file says so by overriding this.

        The default is honest about knowing nothing: the bytes as found.
        """
        return raw

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        raise NotImplementedError

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        """Write the change. ``again``: this mod is already applied to this
        database, and its rows from last time are (as far as is known) there."""
        raise NotImplementedError

    # -- shared helpers --------------------------------------------------

    def _require_table(self, con: sqlite3.Connection, mod_id: str, table: str) -> None:
        if not table_exists(con, table):
            raise ValidationError(mod_id, f"table {table!r} does not exist in this database")

    def _require_columns(
        self, con: sqlite3.Connection, mod_id: str, table: str, columns: list[str]
    ) -> None:
        existing = column_names(con, table)
        missing = [c for c in columns if c not in existing]
        if missing:
            raise ValidationError(
                mod_id,
                f"table {table!r} has no column(s) {', '.join(sorted(missing))} "
                f"(it has: {', '.join(existing)})",
            )


def _statement_gist(statement: str, width: int = 110) -> str:
    """The part of a statement worth showing in an error.

    Comments come through attached to the statement that follows them, and a
    generated .sql file starts with a header, so a plain truncation of the
    first statement is a screenful of title and nothing about what failed.
    """
    lines = [
        line for line in statement.splitlines()
        if line.strip() and not line.lstrip().startswith("--")
    ]
    gist = " ".join(" ".join(lines).split()) or " ".join(statement.split())
    return gist[:width] + ("..." if len(gist) > width else "")


#: An identifier as SQL in the wild spells it. Generated .sql files from the
#: community use [brackets], hand-written ones use "quotes" or nothing, and
#: MySQL habits bring `backticks`.
_IDENT = r'"[^"]+"|\[[^\]]+\]|`[^`]+`|[A-Za-z_]\w*'


def _unquote_ident(name: str) -> str:
    name = name.strip()
    if len(name) >= 2 and name[0] in '"[`':
        return name[1:-1]
    return name


def _set_clause(rest: str) -> list[str] | None:
    """The assignments of an UPDATE's SET clause, or None if unreadable.

    Splitting on commas with a regex cuts ``max(1, 2)`` in half and a string
    literal like ``'AKAMI (STAR)'`` breaks bracket counting, so this walks the
    text once: it tracks whether it is inside a quoted string and how deep it is
    in brackets, stops at the WHERE that belongs to this statement, and splits
    only on the commas that separate one assignment from the next.
    """
    depth = 0
    quote = ""
    out: list[str] = []
    piece: list[str] = []
    index = 0
    while index < len(rest):
        char = rest[index]
        if quote:
            piece.append(char)
            if char == quote:
                # '' inside a string is an escaped quote, not the end of it.
                if index + 1 < len(rest) and rest[index + 1] == quote:
                    piece.append(rest[index + 1])
                    index += 2
                    continue
                quote = ""
            index += 1
            continue
        if char in "'\"`":
            quote = char
            piece.append(char)
            index += 1
            continue
        if char == "[":
            depth += 1
            piece.append(char)
            index += 1
            continue
        if char == "]":
            depth -= 1
            piece.append(char)
            index += 1
            continue
        if char == "(":
            depth += 1
            piece.append(char)
            index += 1
            continue
        if char == ")":
            depth -= 1
            if depth < 0:
                return None  # brackets do not balance - do not guess
            piece.append(char)
            index += 1
            continue
        if depth == 0:
            if char == ",":
                out.append("".join(piece))
                piece = []
                index += 1
                continue
            if char == ";":
                break
            if rest[index:index + 6].upper() == " WHERE" and (
                index + 6 >= len(rest) or not rest[index + 6].isalnum()
            ):
                break
        piece.append(char)
        index += 1
    if quote or depth:
        return None  # ran out mid-string or mid-bracket
    out.append("".join(piece))
    stripped = [piece.strip() for piece in out]
    if not all(stripped):
        return None  # a trailing or doubled comma
    return stripped


class UpdateSetPatch(Patch):
    """UPDATE <table> SET <col>=<value>, ... WHERE <where>."""

    type = "update_set"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        self.table = data.get("table")
        self.set_values: dict[str, Any] = data.get("set") or {}
        self.where: str | None = data.get("where") or None
        self.expected_rows: int | None = data.get("expected_rows")

        label = f"patch #{index + 1} (update_set)"
        if not self.table or not isinstance(self.table, str):
            raise ModLoadError(mod_dir.name, f"{label} needs a 'table' string")
        if not isinstance(self.set_values, dict) or not self.set_values:
            raise ModLoadError(mod_dir.name, f"{label} needs a non-empty 'set' object")
        for column, value in self.set_values.items():
            if not isinstance(value, (int, float, str, bool, type(None))):
                raise ModLoadError(
                    mod_dir.name,
                    f"{label} sets {column!r} to an unsupported value type "
                    f"({type(value).__name__}); use a number, string, boolean or null",
                )
        if self.where is not None and not isinstance(self.where, str):
            raise ModLoadError(mod_dir.name, f"{label} has a non-string 'where'")
        if self.expected_rows is not None and not isinstance(self.expected_rows, int):
            raise ModLoadError(mod_dir.name, f"{label} has a non-integer 'expected_rows'")

    @property
    def columns(self) -> list[str]:
        return list(self.set_values)

    def summary(self) -> str:
        assignments = ", ".join(f"{k}={v!r}" for k, v in self.set_values.items())
        clause = f" WHERE {self.where}" if self.where else " (all rows)"
        return f"{self.table}: set {assignments}{clause}"

    def tables(self) -> set[str]:
        return {self.table}

    def targets(self) -> set[tuple[str, str]]:
        return {(self.table, column) for column in self.columns}

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        warnings: list[str] = []
        self._require_table(con, mod_id, self.table)
        self._require_columns(con, mod_id, self.table, self.columns)
        if not has_rowid(con, self.table):
            raise ValidationError(
                mod_id, f"table {self.table!r} has no rowid, so its rows cannot be snapshotted"
            )
        try:
            matched = count_where(con, self.table, self.where)
        except sqlite3.Error as exc:
            raise ValidationError(mod_id, f"WHERE clause is not valid SQL: {exc}") from exc
        if matched == 0:
            warnings.append(f"{self.summary()} matches 0 rows - this patch will do nothing")
        elif self.expected_rows is not None and matched != self.expected_rows:
            warnings.append(
                f"{self.table}: expected {self.expected_rows} rows, "
                f"this database matches {matched} (game version drift is normal)"
            )
        return warnings

    def estimate_rows(self, con: sqlite3.Connection) -> int | None:
        try:
            return count_where(con, self.table, self.where)
        except sqlite3.Error:
            return None

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        return [SnapshotSpec("rows", self.table, self.columns, self.where)]

    def touched_rows(self, con: sqlite3.Connection) -> dict[str, set[int] | None]:
        return {self.table: rows_matching(con, self.table, self.where)}

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        cols = ", ".join(quote_ident(c) for c in self.columns)
        sql = f"SELECT rowid AS _rowid, {cols} FROM {quote_ident(self.table)}"
        if self.where:
            sql += f" WHERE {self.where}"
        sql += f" LIMIT {PREVIEW_ROW_LIMIT}"
        total = self.estimate_rows(con) or 0
        rows: list[DiffRow] = []
        after = ", ".join(f"{c}={self.set_values[c]!r}" for c in self.columns)
        for row in con.execute(sql):
            before = ", ".join(f"{c}={row[c]!r}" for c in self.columns)
            rows.append(DiffRow(key=f"rowid {row['_rowid']}", before=before, after=after))
        note = ""
        if total > len(rows):
            note = f"... and {total - len(rows)} more row(s)"
        return DiffPreview(self.summary(), self.table, total, rows, note)

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        assignments = ", ".join(f"{quote_ident(c)} = ?" for c in self.columns)
        sql = f"UPDATE {quote_ident(self.table)} SET {assignments}"
        if self.where:
            sql += f" WHERE {self.where}"
        params = [self.set_values[c] for c in self.columns]
        try:
            cursor = con.execute(sql, params)
        except sqlite3.Error as exc:
            raise ApplyError(mod_id, f"{self.summary()} failed: {exc}") from exc
        warnings: list[str] = []
        if self.expected_rows is not None and cursor.rowcount != self.expected_rows:
            warnings.append(
                f"{self.table}: changed {cursor.rowcount} rows, mod expected {self.expected_rows}"
            )
        return PatchResult(rows_changed=max(cursor.rowcount, 0), warnings=warnings)


class TextReplacePatch(Patch):
    """Find/replace inside a text column of the rows a match dict selects."""

    type = "text_replace"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        self.table = data.get("table") or "master_text"
        self.match: dict[str, Any] = data.get("match") or {}
        self.column: str = data.get("column") or "txt"
        self.replacements: list[dict] = data.get("replace") or []
        self.require_find: bool = bool(data.get("require_find", False))

        label = f"patch #{index + 1} (text_replace)"
        if not isinstance(self.match, dict) or not self.match:
            raise ModLoadError(mod_dir.name, f"{label} needs a non-empty 'match' object")
        if not isinstance(self.replacements, list) or not self.replacements:
            raise ModLoadError(mod_dir.name, f"{label} needs a non-empty 'replace' array")
        for entry in self.replacements:
            if not isinstance(entry, dict) or "find" not in entry or "with" not in entry:
                raise ModLoadError(
                    mod_dir.name, f"{label} has a 'replace' entry without both 'find' and 'with'"
                )

    def _where(self) -> tuple[str, tuple[Any, ...]]:
        clause = " AND ".join(f"{quote_ident(k)} = ?" for k in self.match)
        return clause, tuple(self.match.values())

    def summary(self) -> str:
        selector = ", ".join(f"{k}={v!r}" for k, v in self.match.items())
        return f"{self.table}[{selector}].{self.column}: {len(self.replacements)} replacement(s)"

    def tables(self) -> set[str]:
        return {self.table}

    def targets(self) -> set[tuple[str, str]]:
        return {(self.table, self.column)}

    def text_keys(self) -> set[tuple]:
        """Identity of the rows this patch edits, for finer conflict detection."""
        return {(self.table, self.column, tuple(sorted(self.match.items())))}

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        warnings: list[str] = []
        self._require_table(con, mod_id, self.table)
        self._require_columns(con, mod_id, self.table, list(self.match) + [self.column])
        if not has_rowid(con, self.table):
            raise ValidationError(
                mod_id, f"table {self.table!r} has no rowid, so its rows cannot be snapshotted"
            )
        clause, params = self._where()
        rows = con.execute(
            f"SELECT {quote_ident(self.column)} AS txt FROM {quote_ident(self.table)} WHERE {clause}",
            params,
        ).fetchall()
        if not rows:
            message = f"{self.summary()} matches no rows"
            if self.require_find:
                raise ValidationError(mod_id, message)
            warnings.append(message)
            return warnings
        joined = "\n".join(str(row["txt"] or "") for row in rows)
        for entry in self.replacements:
            if str(entry["find"]) not in joined:
                message = (
                    f"{self.table}: text {entry['find']!r} is not present in the matched row(s) - "
                    "the mod may target a different game version"
                )
                if self.require_find:
                    raise ValidationError(mod_id, message)
                warnings.append(message)
        return warnings

    def estimate_rows(self, con: sqlite3.Connection) -> int | None:
        clause, params = self._where()
        return int(
            con.execute(
                f"SELECT COUNT(*) FROM {quote_ident(self.table)} WHERE {clause}", params
            ).fetchone()[0]
        )

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        clause, params = self._where()
        return [SnapshotSpec("rows", self.table, [self.column], clause, params)]

    def touched_rows(self, con: sqlite3.Connection) -> dict[str, set[int] | None]:
        clause, params = self._where()
        try:
            rows = con.execute(
                f"SELECT rowid FROM {quote_ident(self.table)} WHERE {clause}", params
            )
            return {self.table: {row[0] for row in rows}}
        except sqlite3.Error:
            return {self.table: None}

    def _rewrite(self, text: str) -> str:
        for entry in self.replacements:
            text = text.replace(str(entry["find"]), str(entry["with"]))
        return text

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        clause, params = self._where()
        sql = (
            f"SELECT rowid AS _rowid, {quote_ident(self.column)} AS txt "
            f"FROM {quote_ident(self.table)} WHERE {clause} LIMIT {PREVIEW_ROW_LIMIT}"
        )
        rows = []
        for row in con.execute(sql, params):
            before = str(row["txt"] or "")
            rows.append(
                DiffRow(key=f"rowid {row['_rowid']}", before=before, after=self._rewrite(before))
            )
        total = self.estimate_rows(con) or 0
        note = f"... and {total - len(rows)} more row(s)" if total > len(rows) else ""
        return DiffPreview(self.summary(), self.table, total, rows, note)

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        clause, params = self._where()
        try:
            rows = con.execute(
                f"SELECT rowid AS _rowid, {quote_ident(self.column)} AS txt "
                f"FROM {quote_ident(self.table)} WHERE {clause}",
                params,
            ).fetchall()
        except sqlite3.Error as exc:
            raise ApplyError(mod_id, f"{self.summary()} failed to read rows: {exc}") from exc

        changed = 0
        for row in rows:
            before = str(row["txt"] or "")
            after = self._rewrite(before)
            if after == before:
                continue
            try:
                con.execute(
                    f"UPDATE {quote_ident(self.table)} SET {quote_ident(self.column)} = ? "
                    "WHERE rowid = ?",
                    (after, row["_rowid"]),
                )
            except sqlite3.Error as exc:
                raise ApplyError(mod_id, f"{self.summary()} failed: {exc}") from exc
            changed += 1

        warnings: list[str] = []
        if rows and changed == 0:
            warnings.append(
                f"{self.summary()}: matched {len(rows)} row(s) but nothing changed "
                "(already applied, or the 'find' text is absent)"
            )
        return PatchResult(rows_changed=changed, warnings=warnings)


# Parsed scripts, shared between the copies of a mod: one with non-default
# settings is rebuilt on every call, and each copy would start from nothing.
# Kept by size, not by count: a mod list easily has more scripts than any small
# count, and the one 28 MB script is the last that should make room for them.
# Each entry is (length of the script, the parse), least recently used first.
_SHARED_PARSE_CACHE: dict = {}
_SHARED_PARSE_LIMIT = 200_000_000  # characters of SQL
_SHARED_PARSE_LOCK = threading.Lock()  # a save parses on its own thread


# One lock per script being scanned, so that a scan running ahead in the
# background (Manager.scan_ahead) is waited for rather than done twice.
_SCANNING: dict = {}


def _scan_lock(key: object) -> "threading.Lock":
    with _SHARED_PARSE_LOCK:
        return _SCANNING.setdefault(key, threading.Lock())


def _shared_parse(key: object) -> tuple | None:
    with _SHARED_PARSE_LOCK:
        found = _SHARED_PARSE_CACHE.pop(key, None)
        if found is None:
            return None
        _SHARED_PARSE_CACHE[key] = found  # back in as the newest
        return found[1]


def _share_parse(key: object, size: int, parsed: tuple) -> None:
    with _SHARED_PARSE_LOCK:
        _SHARED_PARSE_CACHE.pop(key, None)
        _SHARED_PARSE_CACHE[key] = (size, parsed)
        total = sum(entry[0] for entry in _SHARED_PARSE_CACHE.values())
        while total > _SHARED_PARSE_LIMIT and len(_SHARED_PARSE_CACHE) > 1:
            total -= _SHARED_PARSE_CACHE.pop(next(iter(_SHARED_PARSE_CACHE)))[0]


@lru_cache(maxsize=256)
def _settings_used(path: str, mtime_ns: int, size: int) -> frozenset[str]:
    """The settings a .sql file has placeholders for.

    The stamp is only there so an edited file is read again.
    """
    text = Path(path).read_text(encoding="utf-8-sig")
    return frozenset(match.group(1) for match in PLACEHOLDER.finditer(text))


class RawSqlPatch(Patch):
    """Inline SQL. Full escape hatch - anything SQLite accepts."""

    type = "raw_sql"

    # Set on the class so the file-backed subclass, which skips this one's
    # __init__, starts with a cache too. See _parsed().
    _parsed_cache: tuple[object, list[str], list[str], set[str], set[str], dict] | None = None

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        self.sql: str = data.get("sql") or ""
        if not isinstance(self.sql, str) or not self.sql.strip():
            raise ModLoadError(mod_dir.name, f"patch #{index + 1} (raw_sql) needs a non-empty 'sql'")

    def source_label(self) -> str:
        return "inline SQL"

    def sql_text(self) -> str:
        return self.sql

    def summary(self) -> str:
        if self.description:
            return f"{self.description} [{self.source_label()}]"
        first = " ".join(self.sql_text().split())
        return (first[:110] + "...") if len(first) > 110 else first

    def _cache_key(self) -> object:
        """What tells a stale parse from a good one. The SQL itself, here."""
        return self.sql_text()

    def _parsed(self) -> tuple[object, list[str], list[str], set[str], set[str], dict]:
        """Split and scan the script once, and keep it while the text is the same.

        One pass through the mod list asks a patch for its statements, its
        tables and the tables it creates several times over, and for a 24 MB
        dump of whole tables each of those is seconds of work on identical
        text. _cache_key() is what says the text has changed since last time.
        The dict at the end is for answers worked out from the statements later.
        """
        key = self._cache_key()
        cache = self._parsed_cache
        if cache is None or cache[0] != key:
            if key is None:
                cache = self._scan(key)[1]
            else:
                shared = (type(self).__name__, key)
                with _scan_lock(shared):
                    cache = _shared_parse(shared)
                    if cache is None:
                        size, cache = self._scan(key)
                        _share_parse(shared, size, cache)
        self._parsed_cache = cache
        return cache

    def _scan(self, key: object) -> tuple[int, tuple]:
        """(length of the script, what _parsed keeps of it)."""
        text = self.sql_text()
        run: list[str] = []
        control: list[str] = []
        for statement in split_statements(text):
            (control if is_transaction_control(statement) else run).append(statement)
        return len(text), (key, run, control, *tables_in_script(text), {})

    def statements(self) -> list[str]:
        """The statements that will actually run - transaction control removed."""
        return list(self._parsed()[1])

    def transaction_statements(self) -> list[str]:
        """The BEGIN/COMMIT/ROLLBACK lines that were dropped, for the warning."""
        return list(self._parsed()[2])

    def tables(self) -> set[str]:
        return set(self._parsed()[3])

    def creates_tables(self) -> set[str]:
        """Tables this patch brings into being, rather than writing to."""
        return set(self._parsed()[4])

    def targets(self) -> set[tuple[str, str]]:
        return {(table, "*") for table in self.tables()}

    def _check_on_a_schema_copy(
        self, con: sqlite3.Connection, mod_id: str, statements: list[str]
    ) -> None:
        """Run the script for real against an empty copy of the schema.

        Statements are normally compiled one at a time, which cannot work when a
        script builds on itself - an index over a table two lines above it has
        nothing to resolve against yet. So for a script that creates tables, the
        whole thing runs in memory over the database's schema with none of its
        data: cheap, thrown away, and a stricter check than compiling, because
        the statements really do execute.
        """
        scratch = sqlite3.connect(":memory:")
        try:
            for (definition,) in con.execute(
                "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL "
                "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END"
            ):
                try:
                    scratch.execute(definition)
                except sqlite3.Error:
                    continue  # a view or trigger over something we could not build
            for statement in statements:
                try:
                    scratch.execute(if_not_exists(statement))
                except sqlite3.Error as exc:
                    short = _statement_gist(statement)
                    raise ValidationError(
                        mod_id, f"SQL is not valid ({exc}) in: {short}"
                    ) from exc
        finally:
            scratch.close()

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        statements = self.statements()
        if not statements:
            raise ValidationError(mod_id, f"{self.source_label()} contains no SQL statements")
        if any(not table_exists(con, t) for t in self.creates_tables()):
            self._check_on_a_schema_copy(con, mod_id, statements)
        else:
            for statement in statements:
                try:
                    compile_only(con, if_not_exists(statement))
                except sqlite3.Error as exc:
                    short = _statement_gist(statement)
                    raise ValidationError(mod_id, f"SQL is not valid ({exc}) in: {short}") from exc

        warnings: list[str] = []
        # Content a mod adds can already be in the database - most often because
        # the same thing was installed by its own installer first. That is not a
        # problem and the apply will go through, but it explains why saving
        # changes nothing, so it is worth saying before it looks like a fault.
        # Not said about a script that recreates the tables it writes. That is
        # a dump of whole tables rather than a set of additions, and nearly
        # every row in one matches the database whatever the mod changes - so
        # "it is all there already" would be true of a clean database too, and
        # would tell somebody their rebalance was installed when it is not.
        checked, present = inserts_already_present(con, statements)
        if checked and present == checked and not self.creates_tables():
            warnings.append(
                f"{self.source_label()}: everything it adds is already in your "
                "database - something else appears to have installed this content "
                "already. Applying it is harmless and puts it under the manager's "
                "control, but nothing will visibly change."
            )
        relaxed = sum(1 for s in statements if if_not_exists(s) != s)
        if relaxed:
            warnings.append(
                f"{self.source_label()}: {relaxed} CREATE statement(s) read as "
                "CREATE ... IF NOT EXISTS, so the mod can be applied more than once"
            )
        dropped = self.transaction_statements()
        if dropped:
            words = ", ".join(sorted({" ".join(d.split()).rstrip(";").upper() for d in dropped}))
            warnings.append(
                f"{self.source_label()}: ignoring {words} - the manager already runs every "
                "enabled mod inside one transaction, and honouring these would break that"
            )

        tables = self.tables()
        if not tables:
            warnings.append(
                f"{self.source_label()}: could not work out which tables it writes to; "
                "revert will fall back to the .db backup"
            )
        # Only the ones that are genuinely new. A dump that opens with a
        # CREATE TABLE IF NOT EXISTS for a table already in the database is
        # creating nothing, and must not be described as if it were.
        created = {t for t in self.creates_tables() if not table_exists(con, t)}
        if created:
            warnings.append(
                f"{self.source_label()}: creates {len(created)} table(s) the database does "
                f"not have ({', '.join(sorted(created))}) - reverting will drop them again"
            )
        for table in sorted(tables):
            if table in created:
                continue  # it does not exist yet because this patch makes it
            if not table_exists(con, table):
                raise ValidationError(mod_id, f"table {table!r} does not exist in this database")
            if not has_rowid(con, table):
                warnings.append(f"table {table!r} has no rowid; it cannot be snapshotted for revert")
                continue
            rows = count_where(con, table, None)
            if rows > FULL_TABLE_SNAPSHOT_LIMIT:
                warnings.append(
                    f"table {table!r} has {rows} rows - too large to snapshot, "
                    "revert will fall back to the .db backup"
                )
        return warnings

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        specs: list[SnapshotSpec] = []
        created = self.creates_tables()
        for table in sorted(self.tables()):
            if table in created and not table_exists(con, table):
                specs.append(SnapshotSpec("absent", table))
                continue
            if not table_exists(con, table) or not has_rowid(con, table):
                continue
            if count_where(con, table, None) > FULL_TABLE_SNAPSHOT_LIMIT:
                continue
            specs.append(SnapshotSpec("table", table))
        return specs

    def touched_rows(self, con: sqlite3.Connection) -> dict[str, set[int] | None]:
        found: dict[str, set[int] | None] = {table: set() for table in self.tables()}
        statements = self.statements()
        if len(statements) > ROW_SCOPE_STATEMENT_LIMIT:
            return {table: None for table in found}

        for statement in statements:
            if tables_created_by(statement):
                # A CREATE changes no existing row, so it tells us nothing about
                # overlap. Shared dumps routinely open with a CREATE TABLE IF NOT
                # EXISTS for a table that is already there; treating that as
                # "unknown rows" would throw away the row-level precision that
                # stops two mods being reported as clashing when they never meet.
                continue
            scope = parse_row_scope(statement)
            if scope is None:
                # Something we cannot reason about (an INSERT, a trigger, ...).
                # Only the tables it writes become unknown, not every table.
                for table in tables_written_by(statement):
                    found[table] = None
                continue
            table, where = scope
            if found.get(table, set()) is None:
                continue
            matched = rows_matching(con, table, where)
            if matched is None:
                found[table] = None
            else:
                found.setdefault(table, set())
                found[table] |= matched
        return found

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        tables = sorted(self.tables())
        rows = [
            DiffRow(
                key=table,
                before=(
                    f"{count_where(con, table, None)} row(s) now"
                    if table_exists(con, table)
                    else "missing table"
                ),
                after="rewritten by raw SQL",
            )
            for table in tables
        ]
        note = self._statement_listing()
        return DiffPreview(self.summary(), ", ".join(tables) or "(unknown)", len(rows), rows, note)

    def _statement_listing(self) -> str:
        """The statements, as much of them as is worth putting on screen.

        Each line is shortened to its gist and the list stops at
        PREVIEW_STATEMENT_LIMIT. A preview is there to say what a mod does, and
        nobody reads 145,000 INSERTs off a panel - but the window had to lay
        them all out first, which is what looked like a crash.
        """
        statements = self.statements()
        shown = [_statement_gist(s) for s in statements[:PREVIEW_STATEMENT_LIMIT]]
        rest = len(statements) - len(shown)
        if rest > 0:
            shown.append(f"... and {rest} more statement(s)")
        return "Raw SQL - row-level preview is not available. Statements:\n" + "\n".join(shown)


    @staticmethod
    def _why(con: sqlite3.Connection, statement: str, exc: sqlite3.Error) -> str:
        """Plain words for a failure whose cause we can actually establish.

        Only ever added to a message. If the reason cannot be shown to be true,
        nothing is said - a confident wrong explanation is worse than a raw
        SQLite error, because it sends people off fixing the wrong thing.
        """
        if not isinstance(exc, sqlite3.IntegrityError):
            return ""
        try:
            already = row_already_there(con, statement)
        except sqlite3.Error:
            return ""
        if already:
            return (
                " - this row is already in your database, so this content looks "
                "like it was installed another way first; restoring the database "
                "to vanilla before enabling this mod would clear that up"
            )
        if "FOREIGN KEY" in str(exc).upper():
            return (
                " - a row this depends on is missing, so the mods above it in the "
                "load order may not have been applied"
            )
        return ""

    # UPDATE <table> SET <assignments> [WHERE ...]. The table and the assigned
    # column names are what is wanted; the assigned values can be anything,
    # because a value never says which cell is written.
    _UPDATE_HEAD = re.compile(
        rf"^UPDATE\s+(?:OR\s+\w+\s+)?(?P<table>{_IDENT})\s+SET\s+(?P<rest>.*)$",
        re.IGNORECASE | re.DOTALL,
    )
    _ASSIGNED_COLUMN = re.compile(rf"^\s*(?P<column>{_IDENT})\s*=\s*\S", re.DOTALL)
    # Statements that cannot overwrite a cell of an existing row, so they say
    # nothing about which columns a mod writes and must not make the whole patch
    # unreadable. A CREATE TABLE IF NOT EXISTS in front of 191 UPDATEs is how
    # generated .sql files normally start.
    _WRITES_NO_CELL = re.compile(
        r"^CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?"
        r"(?:TABLE|INDEX|UNIQUE\s+INDEX|VIEW|TRIGGER)\b",
        re.IGNORECASE,
    )

    def resolved_targets(self) -> set[tuple[str, str]] | None:
        """(table, column) pairs this writes, or None when it cannot be told.

        Raw SQL can do anything, but the common shape by far is a run of plain
        UPDATEs, and for those the columns are readable. That is what lets two
        mods touching the same rows in different columns stop being reported as
        a conflict - and, just as much, lets two mods writing the same column of
        the same row be reported when neither is an ``update_set`` patch.

        Conservative on purpose: one statement that could write a cell this
        cannot name - an INSERT, a DELETE, an unreadable SET - and the whole
        patch returns None rather than an answer that is only partly true.
        """
        worked_out = self._parsed()[5]
        if "resolved" not in worked_out:
            worked_out["resolved"] = self._resolve_targets()
        found = worked_out["resolved"]
        return None if found is None else set(found)

    def _resolve_targets(self) -> set[tuple[str, str]] | None:
        found: set[tuple[str, str]] = set()
        statements = [s for s in self.statements() if _statement_gist(s).strip()]
        if not statements:
            return None
        for statement in statements:
            text = " ".join(_statement_gist(statement, width=1_000_000).split())
            if self._WRITES_NO_CELL.match(text):
                continue
            match = self._UPDATE_HEAD.match(text)
            if not match:
                return None
            assignments = _set_clause(match.group("rest"))
            if assignments is None:
                return None
            table = _unquote_ident(match.group("table"))
            for assignment in assignments:
                column = self._ASSIGNED_COLUMN.match(assignment)
                if not column:
                    return None
                found.add((table, _unquote_ident(column.group("column"))))
        return found or None

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        changed = 0
        for statement in self.statements():
            # Every save re-runs the whole enabled list, so a bare CREATE would
            # fail the second time round on a table the mod itself made.
            statement = if_not_exists(statement)
            steps = _once_more(con, statement) if again else [(statement, True)]
            try:
                for step, counts in steps:
                    cursor = con.execute(step)
                    if counts and cursor.rowcount and cursor.rowcount > 0:
                        changed += cursor.rowcount
            except sqlite3.Error as exc:
                short = _statement_gist(statement)
                raise ApplyError(
                    mod_id,
                    f"{self.source_label()} failed ({exc}){self._why(con, statement, exc)}"
                    f" in: {short}",
                ) from exc
        return PatchResult(rows_changed=changed)


_AGAIN_TABLE = "_lid_again"
_CREATE_TABLE_NAME_RE = re.compile(
    r"^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:\"[^\"]+\"|\[[^\]]+\]|`[^`]+`|'[^']+'|\w+)",
    re.IGNORECASE,
)


def _once_more(con: sqlite3.Connection, statement: str) -> list[tuple[str, bool]]:
    """A statement to run on a database that already has this mod's rows, as
    (SQL, counts toward rows changed) steps.

    A plain INSERT is the one that cannot be run twice. Into a table with a
    key it would fail on its own rows from last time - ikibo's "UNIQUE
    constraint failed: master_quest.qid" on every save after the first, with
    Quality Of Death - so it becomes INSERT OR REPLACE, which writes those rows
    as they were. Into a table with no key it would add them all a second
    time, so its rows go into a temporary copy of the table first and only
    those not already there are added. Anything else runs as it is.
    """
    found = bare_insert(statement)
    if found is None:
        return [(statement, True)]
    keyed = any(row[5] for row in con.execute(f"PRAGMA table_info({quote_ident(found.table)})")) or any(
        row[2] for row in con.execute(f"PRAGMA index_list({quote_ident(found.table)})"))
    if keyed:
        return [(statement[:found.insert_end] + " OR REPLACE" + statement[found.insert_end:], True)]
    row = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ? COLLATE NOCASE",
                      (found.table,)).fetchone()
    clone = _CREATE_TABLE_NAME_RE.sub(f'CREATE TEMP TABLE "{_AGAIN_TABLE}"', row[0], count=1) if row else ""
    if not clone.startswith("CREATE TEMP TABLE"):
        return [(statement, True)]
    table, copy = quote_ident(found.table), f'temp."{_AGAIN_TABLE}"'
    same = " AND ".join(f"o.{quote_ident(c)} IS n.{quote_ident(c)}" for c in column_names(con, found.table))
    return [
        (f"DROP TABLE IF EXISTS {copy}", False),
        (clone, False),
        (statement[:found.ref_start] + copy + statement[found.ref_end:], False),
        (f"INSERT INTO {table} SELECT * FROM {copy} AS n "
         f"WHERE NOT EXISTS (SELECT 1 FROM {table} AS o WHERE {same})", True),
        (f"DROP TABLE {copy}", False),
    ]


class RawSqlFilePatch(RawSqlPatch):
    """SQL read from a file inside the mod folder."""

    type = "raw_sql_file"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        # Skip RawSqlPatch.__init__ - the SQL lives on disk, not in the JSON.
        Patch.__init__(self, data, mod_dir, index)
        raw_path = data.get("path")
        label = f"patch #{index + 1} (raw_sql_file)"
        if not raw_path or not isinstance(raw_path, str):
            raise ModLoadError(mod_dir.name, f"{label} needs a 'path' string")
        candidate = (mod_dir / raw_path).resolve()
        try:
            candidate.relative_to(mod_dir.resolve())
        except ValueError:
            raise ModLoadError(
                mod_dir.name, f"{label} points outside the mod folder: {raw_path}"
            ) from None
        self.path = candidate
        self.rel_path = raw_path
        self.sql = ""

    def source_label(self) -> str:
        return self.rel_path

    def _cache_key(self) -> object:
        """The file's stamp rather than its contents.

        A shared dump runs to tens of megabytes, and reading it back only to
        find it unchanged costs more than everything else a refresh of the mod
        list does. The chosen values go in too, as they are rendered into the
        text - but only those the file uses, so that changing any other setting
        does not mean scanning the same script again.
        """
        try:
            stat = self.path.stat()
            used = _settings_used(str(self.path), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None  # gone - sql_text() reads as empty, and says so again
        return (
            str(self.path),
            stat.st_mtime_ns,
            stat.st_size,
            tuple(sorted(
                (name, value) for name, value in self.setting_values.items()
                if name.partition(":")[0] in used  # "cost:label" belongs to "cost"
            )),
        )

    def sql_text(self) -> str:
        # Read at apply-time so editing the .sql file doesn't need a rescan.
        # A missing file reads as empty here; validate() and apply() are what
        # turn that into an error, so conflict analysis and the mod list keep
        # working on a half-broken mod folder.
        if not self.path.is_file():
            return ""
        text = self.path.read_text(encoding="utf-8-sig")
        if self.setting_values:
            text = render_text(text, self.setting_values)
        return text

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        if not self.path.is_file():
            raise ValidationError(
                mod_id, f"SQL file {self.rel_path!r} is missing from the mod folder"
            )
        return super().validate(con, mod_id)

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        if not self.path.is_file():
            raise ApplyError(mod_id, f"SQL file {self.rel_path!r} is missing from the mod folder")
        return super().apply(con, mod_id, again=again)


def _clean_game_relative(raw: str, label: str, mod_ref: str) -> str:
    """Validate a game-root-relative path from mod.json without a game folder.

    The real resolve()/relative_to() containment check happens in asset_runner
    once the game root is known; this catches the obvious escapes at load time -
    an absolute path, a drive letter, a ``..`` segment - and normalises
    separators to forward slashes.
    """
    text = str(raw or "").strip().replace("\\", "/")
    if not text:
        raise ModLoadError(mod_ref, f"{label} needs a non-empty 'target'")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        raise ModLoadError(
            mod_ref, f"{label} 'target' must be relative to the game folder: {raw!r}"
        )
    parts = [p for p in text.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ModLoadError(mod_ref, f"{label} 'target' may not contain '..': {raw!r}")
    if not parts:
        raise ModLoadError(mod_ref, f"{label} needs a non-empty 'target'")
    return "/".join(parts)


class AssetFilePatch(Patch):
    """Copy whole game files - .upk packages - into the game folder.

    ``source`` is a file or a directory inside the mod folder (default
    ``assets``). ``target`` is where it goes, relative to the game root (the
    folder that holds ``BrgGame``). A directory source mirrors every file under
    it into ``target/<relative path>``.

    This patch never touches the database: ``apply`` is a no-op. The manager
    copies the files in a separate step after the DB transaction commits.
    """

    type = "asset_file"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        label = f"patch #{index + 1} (asset_file)"
        self.source_rel = str(data.get("source") or "assets").strip().replace("\\", "/")
        self.target = _clean_game_relative(data.get("target"), label, mod_dir.name)

        candidate = (mod_dir / self.source_rel).resolve()
        try:
            candidate.relative_to(mod_dir.resolve())
        except ValueError:
            raise ModLoadError(
                mod_dir.name, f"{label} 'source' points outside the mod folder: {self.source_rel!r}"
            ) from None
        self.source_path = candidate

        # Refused at load, so the mod shows in the list as broken with the
        # reason beside it rather than looking installable until Save.
        reason = self.forbidden_reason()
        if reason:
            raise ModLoadError(mod_dir.name, f"{label} {reason}")

    def forbidden_reason(self) -> str:
        """The first file this patch would place that no mod may write, if any."""
        for target in [self.target, *(t for _, t in self.pairs())]:
            reason = forbidden_target_reason(target)
            if reason:
                return reason
        return ""

    # -- file list -----------------------------------------------------------

    def pairs(self) -> list[tuple[Path, str]]:
        """(file on disk, game-root-relative destination), read at call time.

        A missing source reads as an empty list here - validate() and the asset
        runner turn that into an error, so conflict analysis and the mod list
        keep working on a half-built mod folder.
        """
        if self.source_path.is_dir():
            out: list[tuple[Path, str]] = []
            # os.walk already knows what is a file; asking again for each of a
            # big pack's hundreds of files is felt on every refresh of the list.
            found = [Path(folder, name) for folder, _, names in os.walk(self.source_path)
                     for name in names]
            skip = len(str(self.source_path)) + 1
            for path in sorted(found):
                out.append((path, f"{self.target}/{str(path)[skip:].replace(os.sep, '/')}"))
            return out
        if self.source_path.is_file():
            return [(self.source_path, self.target)]
        return []

    def asset_targets(self) -> set[str]:
        return {target for _, target in self.pairs()}

    # -- hooks -------------------------------------------------------------

    def summary(self) -> str:
        files = self.pairs()
        if self.description:
            return f"{self.description} [{len(files)} game file(s)]"
        if len(files) == 1:
            return f"game file {files[0][1]}"
        return f"{len(files)} game file(s) -> {self.target}"

    def tables(self) -> set[str]:
        return set()

    def targets(self) -> set[tuple[str, str]]:
        return set()

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        if not self.source_path.exists():
            raise ValidationError(
                mod_id, f"asset source {self.source_rel!r} is missing from the mod folder"
            )
        files = self.pairs()
        if not files:
            raise ValidationError(
                mod_id, f"asset source {self.source_rel!r} contains no files to copy"
            )
        # Again here: a file dropped into the mod folder after it was loaded
        # would otherwise slip past the load-time check.
        reason = self.forbidden_reason()
        if reason:
            raise ValidationError(mod_id, f"refused - {reason}")
        warnings: list[str] = []
        non_upk = sorted({t for _, t in files if not t.lower().endswith(".upk")})
        if non_upk:
            shown = ", ".join(non_upk[:3]) + (" ..." if len(non_upk) > 3 else "")
            warnings.append(
                f"{len(non_upk)} target(s) are not .upk files ({shown}) - copied as-is anyway"
            )
        return warnings

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        return []

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        files = self.pairs()
        rows = [
            DiffRow(key=target, before="(game file)", after="replaced by this mod")
            for _, target in files[:PREVIEW_ROW_LIMIT]
        ]
        note = ""
        if len(files) > len(rows):
            note = f"... and {len(files) - len(rows)} more file(s)"
        return DiffPreview(self.summary(), self.target, len(files), rows, note)

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        # Files are copied by asset_runner after the DB transaction commits;
        # nothing happens against the connection.
        return PatchResult(rows_changed=0)


class ExeChecksumPatch(Patch):
    """Change one hash in the game executable's table of expected file hashes.

    The game carries a SHA-1 for most of its own packages and refuses one that
    does not match. A mod replacing a listed package therefore cannot work
    unless that hash is updated too - which is a real need, and also exactly
    what someone would want in order to slip a modified file past the check.

    So this patch takes no hashes, no package name and no target. It takes the
    name of a recording that ships with the manager, and everything else comes
    from there. An unknown name does not load::

        {"type": "exe_checksum_entry", "recipe": "exe-buttons-1.2"}

    The edit itself is twenty bytes inside a resource, and ``exe_checksums``
    proves after every one that the length is unchanged, that nothing outside
    those bytes moved, and that the executable's code section still hashes to
    what it did. See vetted.py for why this is a list and not a capability.
    """

    type = "exe_checksum_entry"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        label = f"patch #{index + 1} (exe_checksum_entry)"
        name = str(data.get("recipe") or "").strip()
        if not name:
            raise ModLoadError(mod_dir.name, f"{label} needs a 'recipe' name")
        for rejected in ("package", "checksum_before", "checksum_after", "target"):
            if rejected in data:
                raise ModLoadError(
                    mod_dir.name,
                    f"{label} may not set {rejected!r} - everything about the change "
                    "comes from the named recording, which is the point of it",
                )
        try:
            self.recipe = vetted.exe_recipe(name)
        except vetted.VettedError as exc:
            raise ModLoadError(mod_dir.name, f"{label} {exc}") from None
        self.recipe_name = name

    # -- hooks -------------------------------------------------------------

    def summary(self) -> str:
        return (
            f"{self.description or self.recipe.summary}: updates the game's expected "
            f"hash for {self.recipe.package}"
        )

    def tables(self) -> set[str]:
        return set()

    def targets(self) -> set[tuple[str, str]]:
        return set()

    def asset_targets(self) -> set[str]:
        # Declared so two mods changing the executable read as a conflict.
        return {self.recipe.target}

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        # The replacement package has to be in the mod beside this patch: the
        # hash being written is that file's, so without it the game would be
        # told to expect something that is not there.
        supplied = self._supplied_package()
        if supplied is None:
            raise ValidationError(
                mod_id,
                f"this mod updates the game's hash for {self.recipe.package} but does "
                "not contain that file - the two only make sense together",
            )
        actual = sha256_file(supplied)
        if actual != self.recipe.asset_sha256:
            raise ValidationError(
                mod_id,
                f"the {self.recipe.package} in this mod is not the one the recording "
                f"was made from (it hashes to {actual[:12]}..., expected "
                f"{self.recipe.asset_sha256[:12]}...)",
            )
        return [
            "changes one hash inside the game executable so the game accepts "
            f"{self.recipe.package}; the executable's code is not changed"
        ]

    def _supplied_package(self) -> Path | None:
        """The replacement package inside this mod folder, if it is there."""
        wanted = self.recipe.package.lower()
        for found in self.mod_dir.rglob("*"):
            if found.is_file() and found.name.lower() == wanted:
                return found
        return None

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        return []

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        return DiffPreview(
            rows=[DiffRow(
                key=self.recipe.target,
                before=f"expects {self.recipe.package} to hash to "
                       f"{self.recipe.checksum_before[:12]}...",
                after=f"expects {self.recipe.checksum_after[:12]}...",
            )],
            note="Twenty bytes in a table of file hashes. No code is changed.",
        )

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        # Nothing happens in the database transaction; the asset runner carries
        # this out after it commits, like every other game-file change.
        return PatchResult(rows_changed=0)

    def transform(self, original: bytes) -> bytes:
        """The executable's bytes with this one hash changed.

        Unless the game no longer checks that file at all. Switching the file
        check off takes the package out of the executable's list, and a file
        that is not listed is never verified - so the replacement this mod
        installs already works, and there is no hash left to keep in step.
        Writing one is then neither possible nor needed, and the executable is
        handed back exactly as it came.
        """
        if not exe_check_off.is_checked(original, self.recipe.package):
            return original
        return exe_checksums.apply_entry(
            original, self.recipe.package,
            self.recipe.checksum_before, self.recipe.checksum_after,
        )

    def to_pristine(self, raw: bytes) -> bytes:
        """The executable as it was before this change, whoever made it.

        Someone may have installed this mod by hand, or with a copy of this
        manager whose records were lost, so the file found on disk can already
        carry the change. The stock hash is part of the recording, which is what
        makes putting it back possible without ever having seen the file before
        - and without it, the copy kept as the way back would itself be modified.
        """
        if not exe_check_off.is_checked(raw, self.recipe.package):
            return raw  # no entry to put back - see transform()
        return exe_checksums.restore_entry(
            raw, self.recipe.package,
            self.recipe.checksum_before, self.recipe.checksum_after,
        )


class TfcInstallerPatch(Patch):
    """Install a mod made for TFC Installer: package patches and a texture pack.

    The format is FCH823's, from TFC Installer
    (https://www.nexusmods.com/site/mods/587), and the install logic is a port
    of theirs, used with their permission, for LET IT DIE only. ``source`` is
    the folder inside this mod holding the TFC Installer mod as it was
    distributed - GameProfile.xml, Game/, TexturePack/::

        {"type": "tfc_installer", "source": "tfc"}

    Nothing is copied from the mod as it stands. Each package it changes is
    rebuilt from the game's stock copy every time - a patch applied, textures
    pointed at the pack - and the pack's .tfc goes in as the next free
    Texture2D_N.tfc. Which packages it changes is only known with the game in
    front of it, since a texture pack reaches every package holding a copy of
    its textures: the asset runner calls ``bind`` first. Switching the mod off
    puts every one of them back, like any other game file.
    """

    type = "tfc_installer"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        from .upk import tfcmod
        label = f"patch #{index + 1} (tfc_installer)"
        self.source_rel = str(data.get("source") or "tfc").strip().replace("\\", "/")
        folder = (mod_dir / self.source_rel).resolve()
        try:
            folder.relative_to(mod_dir.resolve())
        except ValueError:
            raise ModLoadError(mod_dir.name,
                               f"{label} 'source' points outside the mod folder") from None
        if not folder.is_dir():
            raise ModLoadError(mod_dir.name, f"{label} {self.source_rel!r} is not a folder")
        try:
            self.tfc = tfcmod.load(folder)
        except (tfcmod.TfcModError, ValueError) as problem:
            raise ModLoadError(mod_dir.name, f"{label} {problem}") from None
        self._packages: list[str] | None = None
        self._installed_as: dict[int, int] = {}
        self._changed: dict[str, dict[tuple, str]] | None = None

    # -- tied to a game folder ------------------------------------------------

    def bind(self, packages: list[str], installed_as: dict[int, int]) -> None:
        """Which packages this changes, and the numbers its caches go in under."""
        self._packages = list(packages)
        self._installed_as = dict(installed_as)

    @property
    def cache_count(self) -> int:
        return len(self.tfc.caches)

    def _cooked(self, name: str) -> str:
        from .upk.tfcmod import COOKED
        return f"{COOKED}/{name}"

    def transform_targets(self) -> list[str]:
        """The packages this rebuilds - all of them, once bound."""
        names = (self._packages if self._packages is not None
                 else [p.name[:-len(".PackagePatch")] for p in self.tfc.patches.values()])
        return [self._cooked(name) for name in names]

    def pairs(self) -> list[tuple[Path, str]]:
        """The pack's caches, under the numbers they were given. Empty until bound."""
        if not self._installed_as:
            return []
        from .upk import tfcmod
        return tfcmod.cache_targets(self.tfc, self._installed_as)

    def asset_targets(self) -> set[str]:
        return set(self.transform_targets()) | {target for _, target in self.pairs()}

    def transform_target(self, target: str, stock: bytes, pristine: bytes | None = None) -> bytes:
        """``pristine`` is the game's own package, when ``stock`` holds other mods' changes."""
        from .upk import tfcmod
        return tfcmod.transform(self.tfc, Path(target).name, stock, self._installed_as, pristine)

    def changed_objects(self) -> dict[str, dict[tuple, str]]:
        """package name (lower case) -> {object it replaces: its name}.

        Read from the .PackagePatch files alone, so it needs no game folder. A
        patch names the objects it relies on, which usually includes the ones it
        replaces; where it does not, the object is named by its number.
        """
        if self._changed is None:
            from .upk import packagepatch as PP
            found: dict[str, dict[tuple, str]] = {}
            for package, patch_file in self.tfc.patches.items():
                try:
                    patch = PP.read(patch_file)
                except (PP.PatchError, OSError):
                    continue  # validation says why; nothing to compare here
                paths = {ref.index - 1: ref.full_path
                         for ref in patch.object_references if ref.index > 0}
                found[package.lower()] = {
                    ("export", update.export_index):
                        paths.get(update.export_index) or f"object #{update.export_index}"
                    for update in patch.objects
                }
            self._changed = found
        return self._changed

    def changed_bodies(self) -> dict[str, dict[tuple, bytes]]:
        """package name (lower case) -> {object it replaces: the new data}.

        So the conflict check can ask whether two mods' versions of one function
        combine - see upk/scriptmerge.py.
        """
        from .upk import packagepatch as PP
        found: dict[str, dict[tuple, bytes]] = {}
        for package, patch_file in self.tfc.patches.items():
            try:
                patch = PP.read(patch_file)
            except (PP.PatchError, OSError):
                continue
            found[package.lower()] = {("export", update.export_index): update.data
                                      for update in patch.objects if not update.offset_records}
        return found

    def changed_textures(self) -> dict[str, str]:
        """Texture path (lower case) -> as the pack writes it, for every texture it replaces."""
        if not self.tfc.has_textures:
            return {}
        return {entry.texture_id.replace("/", "\\").lower(): entry.texture_id
                for entry in self.tfc.mapping.entries}

    def to_pristine(self, raw: bytes) -> bytes:
        # There is no working backwards from a patched package; the stock copy
        # is the one the asset runner keeps the first time it replaces it.
        return raw

    # -- hooks ----------------------------------------------------------------

    def summary(self) -> str:
        parts = []
        if self.tfc.patches:
            parts.append(f"{len(self.tfc.patches)} package patch(es)")
        if self.tfc.has_textures:
            parts.append(f"{len(self.tfc.mapping.entries)} texture(s)")
        detail = ", ".join(parts)
        if self.description:
            return f"{self.description} [{detail}]"
        return f"TFC Installer mod: {detail}"

    def tables(self) -> set[str]:
        return set()

    def targets(self) -> set[tuple[str, str]]:
        return set()

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        # Read again here: a file changed in the mod folder since it was loaded
        # would otherwise only surface halfway through saving.
        from .upk import tfcmod
        try:
            tfcmod.load(self.tfc.root)
        except (tfcmod.TfcModError, ValueError) as problem:
            raise ValidationError(mod_id, f"the TFC Installer mod no longer reads: {problem}")
        return ["rebuilds game packages from their stock copies each time the mod list "
                "is saved, which takes a little while for large packages"]

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        return []

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        targets = self.transform_targets()
        rows = [DiffRow(key=target, before="(game file)", after="rebuilt by this mod")
                for target in targets[:PREVIEW_ROW_LIMIT]]
        note = "" if len(targets) <= len(rows) else \
            f"... and {len(targets) - len(rows)} more package(s)"
        return DiffPreview(self.summary(), "BrgGame/CookedPCConsole", len(targets), rows, note)

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        # Game files are rebuilt by the asset runner after the database commits.
        return PatchResult(rows_changed=0)


class ConfigIniPatch(Patch):
    """Keys set in one of the game's ``.ini`` config files.

    A few of the game's numbers live in neither the database nor a package: an
    Unreal ``config`` class reads them from ``BrgGame/Config`` at startup, and
    falls back to its compiled defaults when the file is not there. Several of
    those files are never shipped, so writing one supplies values the game was
    always ready to take without editing anything it came with.

        {
          "type": "config_ini",
          "target": "BrgGame/Config/BrgUIDebugEditParams.ini",
          "section": "BrgGame.BrgUIDebugEditParams",
          "values": {"mCoin_SpawnWait": "{{stagger}}", "mCoin_FullAutoMode": 1}
        }

    Only the keys named are written. Anything else in the file is left where it
    was, byte for byte, so a config a player wrote themselves survives a mod
    being switched on and off - and two mods writing different keys of the same
    file both get what they asked for instead of the later one winning the
    whole file. The file's own encoding and line endings are kept; see
    configini.py for why that matters here.

    The game keeps a checksum for the config files as well as the packages, so
    a mod using this says ``requires_check_off`` for its target.
    """

    type = "config_ini"

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        label = f"patch #{index + 1} (config_ini)"
        self.target = _clean_game_relative(data.get("target"), label, mod_dir.name)
        if not self.target.lower().endswith(".ini"):
            raise ModLoadError(mod_dir.name, f"{label} 'target' has to be a .ini file")
        self.section = str(data.get("section") or "").strip()
        if not self.section:
            raise ModLoadError(mod_dir.name, f"{label} needs a 'section'")
        if self.section.startswith("[") or self.section.endswith("]"):
            raise ModLoadError(
                mod_dir.name,
                f"{label} 'section' is the name inside the brackets, without them: "
                f"{self.section!r}",
            )
        raw_values = data.get("values")
        if not isinstance(raw_values, dict) or not raw_values:
            raise ModLoadError(mod_dir.name, f"{label} needs a non-empty 'values' object")
        self.values: dict[str, str] = {}
        for key, value in raw_values.items():
            name = str(key).strip()
            if not name or "=" in name or name.startswith(("[", ";", "#")):
                raise ModLoadError(mod_dir.name, f"{label} has an unusable key {key!r}")
            if isinstance(value, bool):
                value = "True" if value else "False"
            elif value is None:
                raise ModLoadError(mod_dir.name, f"{label} key {name!r} has no value")
            text = str(value)
            # A value is one line of a config file. A newline in it would write
            # a second key nobody declared, so it is refused rather than
            # stripped - silently writing something other than what the mod
            # asked for is the thing this avoids everywhere else too.
            if "\n" in text or "\r" in text:
                raise ModLoadError(
                    mod_dir.name, f"{label} key {name!r} has a line break in its value"
                )
            self.values[name] = text

        reason = forbidden_target_reason(self.target)
        if reason:
            raise ModLoadError(mod_dir.name, f"{label} {reason}")

    # -- game files -----------------------------------------------------------

    def ini_entries(self) -> list[tuple[str, str, str]]:
        """(section, key, value) for every key this patch sets, in file order."""
        return [(self.section, key, value) for key, value in self.values.items()]

    def asset_targets(self) -> set[str]:
        return {self.target}

    # -- hooks ----------------------------------------------------------------

    def summary(self) -> str:
        detail = f"{Path(self.target).name}: {len(self.values)} setting(s)"
        return f"{self.description} [{detail}]" if self.description else detail

    def tables(self) -> set[str]:
        return set()

    def targets(self) -> set[tuple[str, str]]:
        return set()

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        return [
            f"writes {len(self.values)} setting(s) into {Path(self.target).name}, a game "
            "config file - the game checks that file, so its check has to be off"
        ]

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        return []

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        items = list(self.values.items())
        rows = [DiffRow(key=key, before="(the game's own default)", after=value)
                for key, value in items[:PREVIEW_ROW_LIMIT]]
        note = "" if len(items) <= len(rows) else f"... and {len(items) - len(rows)} more"
        return DiffPreview(self.summary(), Path(self.target).name, len(items), rows, note)

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        # The config file is written by the asset runner after the database
        # commits, so it goes through the same backup and rollback as the rest.
        return PatchResult(rows_changed=0)


class PackageBytesPatch(Patch):
    """A few bytes changed inside a game package, found by what surrounds them.

    Some numbers are not in ``masters.db``: they are compiled into the
    UnrealScript bytecode inside a package. The wait before a dead enemy drops
    its reward is one. Changing it means rewriting bytes in BrgGame.upk, which
    is what this does - see upk/bytepatch.py for how one chunk of a 179 MB file
    is rebuilt without touching the rest.

        {
          "type": "package_bytes",
          "target": "BrgGame/CookedPCConsole/BrgGame.upk",
          "edits": [
            {
              "name": "Item Drop Delay Time",
              "find": [{"hex": "2c061f"}, {"text": "Item Drop Delay Time"},
                       {"hex": "00282c"}],
              "follows": [{"hex": "251ecdcccc3d16"}],
              "write": {"type": "u8", "value": 0}
            }
          ]
        }

    ``find`` is the bytes just BEFORE the value and ``follows`` the bytes just
    after it, so a site is still found once it has been changed - which is what
    lets the mod be re-applied, or read back, without putting the file back
    first. Every write is fixed-width, so nothing in the package moves.

    The game keeps a checksum for most packages and refuses a changed one at
    startup, so a mod using this says ``requires_check_off`` for its target.
    """

    type = "package_bytes"

    WIDTHS = {"u8": 1, "i32": 4}

    def __init__(self, data: dict, mod_dir: Path, index: int):
        super().__init__(data, mod_dir, index)
        label = f"patch #{index + 1} (package_bytes)"
        self.target = _clean_game_relative(data.get("target"), label, mod_dir.name)
        if not self.target.lower().endswith(".upk"):
            raise ModLoadError(mod_dir.name, f"{label} 'target' has to be a .upk package")
        raw_edits = data.get("edits")
        if not isinstance(raw_edits, list) or not raw_edits:
            raise ModLoadError(mod_dir.name, f"{label} needs a non-empty 'edits' list")
        self.edits = [self._read_edit(entry, mod_dir, label, n)
                      for n, entry in enumerate(raw_edits)]

    def _read_edit(self, entry, mod_dir: Path, label: str, number: int) -> dict:
        where = f"{label} edit #{number + 1}"
        if not isinstance(entry, dict):
            raise ModLoadError(mod_dir.name, f"{where} is not a JSON object")
        write = entry.get("write")
        if not isinstance(write, dict):
            raise ModLoadError(mod_dir.name, f"{where} needs a 'write'")
        kind = str(write.get("type") or "u8")
        if kind not in self.WIDTHS:
            raise ModLoadError(
                mod_dir.name,
                f"{where} writes {kind!r}, which is not one of: "
                + ", ".join(sorted(self.WIDTHS)))
        try:
            value = int(write.get("value"))
        except (TypeError, ValueError):
            raise ModLoadError(mod_dir.name, f"{where} 'value' is not a whole number") from None
        limits = {"u8": (0, 255), "i32": (-2**31, 2**31 - 1)}[kind]
        if not limits[0] <= value <= limits[1]:
            raise ModLoadError(mod_dir.name,
                               f"{where} value {value} does not fit in {kind}")
        # Two numbers can share one signature - a launch speed and the cap on
        # it sit two bytes apart behind the same label - so an edit may step
        # past bytes it is not changing rather than needing a signature of its
        # own that would have to include a value that moves.
        try:
            skip = int(entry.get("skip") or 0)
        except (TypeError, ValueError):
            raise ModLoadError(mod_dir.name, f"{where} 'skip' is not a whole number") from None
        if skip < 0:
            raise ModLoadError(mod_dir.name, f"{where} 'skip' cannot be negative")
        return {
            "name": str(entry.get("name") or "").strip() or f"edit #{number + 1}",
            "find": _signature(entry.get("find"), mod_dir, where, "find"),
            "follows": _signature(entry.get("follows") or [], mod_dir, where, "follows"),
            "skip": skip,
            "type": kind,
            "value": value,
        }

    # -- game files -----------------------------------------------------------

    def transform_targets(self) -> list[str]:
        return [self.target]

    def asset_targets(self) -> set[str]:
        return {self.target}

    def changed_objects(self) -> dict[str, dict[tuple, str]]:
        """package name (lower case) -> {what it changes: how to name it}.

        A spot is its signature and how far past it the value sits - two mods
        naming the same spot write the same bytes. Used to tell two mods in one
        package apart from two mods on the same thing.
        """
        return {Path(self.target).name.lower(): {
            ("bytes", edit["find"], edit["follows"], edit["skip"]): edit["name"]
            for edit in self.edits
        }}

    def transform_target(self, target: str, stock: bytes) -> bytes:
        from .upk import bytepatch

        data = stock
        for edit in self.edits:
            try:
                site = bytepatch.find(data, edit["find"], follows=edit["follows"])
            except bytepatch.SiteError as problem:
                raise ValueError(f"{edit['name']}: {problem}") from None
            raw = bytearray(site.raw)
            at = site.at + edit["skip"]
            width = self.WIDTHS[edit["type"]]
            if at + width > len(raw):
                raise ValueError(f"{edit['name']}: the value runs past the end of the chunk")
            if edit["type"] == "u8":
                raw[at] = edit["value"]
            else:
                struct.pack_into("<i", raw, at, edit["value"])
            data = bytepatch.rewrite(data, site, bytes(raw))
        return data

    def to_pristine(self, raw: bytes) -> bytes:
        # A changed package cannot be read backwards to the stock one; the copy
        # the asset runner keeps the first time is the way back.
        return raw

    # -- hooks ----------------------------------------------------------------

    def summary(self) -> str:
        names = ", ".join(edit["name"] for edit in self.edits)
        detail = f"{Path(self.target).name}: {names}"
        return f"{self.description} [{detail}]" if self.description else detail

    def tables(self) -> set[str]:
        return set()

    def targets(self) -> set[tuple[str, str]]:
        return set()

    def validate(self, con: sqlite3.Connection, mod_id: str) -> list[str]:
        return ["changes bytes inside a game package, so the game's file check has to "
                "be off for it - and the package is rebuilt on every save"]

    def snapshot_specs(self, con: sqlite3.Connection) -> list[SnapshotSpec]:
        return []

    def preview(self, con: sqlite3.Connection) -> DiffPreview:
        rows = [DiffRow(key=edit["name"], before="(as the game ships it)",
                        after=str(edit["value"]))
                for edit in self.edits[:PREVIEW_ROW_LIMIT]]
        return DiffPreview(self.summary(), Path(self.target).name, len(self.edits), rows, "")

    def apply(self, con: sqlite3.Connection, mod_id: str, *, again: bool = False) -> PatchResult:
        # Game files are written by the asset runner after the database commits.
        return PatchResult(rows_changed=0)


def _signature(parts, mod_dir: Path, where: str, field: str) -> bytes:
    """Bytes from a list of {"hex": ...} and {"text": ...} pieces.

    Two ways of saying it because a signature is normally both: bytecode around
    a readable label. Written out rather than as one hex blob so a reader can
    see which part is which.
    """
    if isinstance(parts, (str, bytes)):
        parts = [{"hex": parts}]
    if not isinstance(parts, list):
        raise ModLoadError(mod_dir.name, f"{where} '{field}' is not a list")
    out = bytearray()
    for piece in parts:
        if not isinstance(piece, dict) or len(piece) != 1:
            raise ModLoadError(
                mod_dir.name,
                f"{where} '{field}' takes pieces of one key: 'hex' or 'text'")
        kind, value = next(iter(piece.items()))
        if kind == "text":
            out += str(value).encode("latin-1", "strict")
        elif kind == "hex":
            try:
                out += bytes.fromhex(str(value).replace(" ", ""))
            except ValueError:
                raise ModLoadError(mod_dir.name,
                                   f"{where} '{field}' has hex that is not hex: {value!r}") from None
        else:
            raise ModLoadError(mod_dir.name,
                               f"{where} '{field}' has an unknown piece {kind!r}")
    if field == "find" and not out:
        raise ModLoadError(mod_dir.name, f"{where} needs a 'find'")
    return bytes(out)


_PATCH_TYPES: dict[str, type[Patch]] = {
    UpdateSetPatch.type: UpdateSetPatch,
    TextReplacePatch.type: TextReplacePatch,
    RawSqlPatch.type: RawSqlPatch,
    RawSqlFilePatch.type: RawSqlFilePatch,
    AssetFilePatch.type: AssetFilePatch,
    ExeChecksumPatch.type: ExeChecksumPatch,
    TfcInstallerPatch.type: TfcInstallerPatch,
    PackageBytesPatch.type: PackageBytesPatch,
    ConfigIniPatch.type: ConfigIniPatch,
}

PATCH_TYPE_NAMES = tuple(sorted(_PATCH_TYPES))
