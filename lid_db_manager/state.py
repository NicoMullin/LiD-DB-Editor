"""``state.json`` - the enabled mod list, modpacks and last-seen DB fingerprint.

The fingerprint (sha256 + mtime) is stamped on "Save Mod List". The watchdog
compares the live database against it to decide whether the mods on disk are
still the ones in the file.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .browse import SORTS, SORT_ORDER
from .settings import is_setting_value
from .textsize import clamp_scale
from .sqlutil import sha256_file


def _a_sort(raw, fallback: str) -> str:
    """A sort name this build knows, or the default.

    A state.json written by a newer version, or edited by hand, must not leave
    the list sorted by something that no longer exists.
    """
    text = str(raw or "").strip().lower()
    return text if text in SORTS else (fallback if fallback in SORTS else SORT_ORDER)

STATE_VERSION = 1


@dataclass
class AppliedRecord:
    """What a mod did the last time it was applied successfully."""

    applied_at: str = ""
    rows_changed: int = 0
    tables: list[str] = field(default_factory=list)
    version: str = ""
    name: str = ""
    # The keys of the patches that actually ran. Switching a part off later has
    # to undo what it wrote, and that means knowing what was in the mod then.
    parts: list[str] = field(default_factory=list)
    # The values it was applied with, all of them, defaults included - what the
    # database actually holds, whatever the player has chosen since.
    values: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "AppliedRecord":
        return AppliedRecord(
            applied_at=data.get("applied_at", ""),
            rows_changed=int(data.get("rows_changed", 0) or 0),
            tables=list(data.get("tables", []) or []),
            version=data.get("version", ""),
            name=data.get("name", ""),
            parts=list(data.get("parts", []) or []),
            values={
                str(key): value
                for key, value in (data.get("values") or {}).items()
                if is_setting_value(value)
            }
            if isinstance(data.get("values"), dict)
            else {},
        )


@dataclass
class Settings:
    # Both off by default: the manager must not act, or even watch, unless the
    # player explicitly turns it on. auto_reapply was on under A3.3; changed
    # after it fired mid Steam file-verify, silently racing a game-owned file
    # operation. watchdog_enabled followed it off the same day, at the user's
    # request, rather than leave background polling running with nothing
    # acted on to show for it.
    auto_reapply: bool = False
    watchdog_enabled: bool = False
    poll_seconds: int = 5
    dark_mode: bool = True
    keep_backups: int = 5
    # A folder of item artwork to show in the builder. Nothing ships with the
    # program - game artwork belongs to its owners - so this points at a copy
    # the player already has on their own machine, and stays empty otherwise.
    icon_folder: str = ""
    # Which clean database to measure against, by its build ("5.0.3.0.0 - 1.87")
    # or by the folder it sits in. Empty means "whichever matches my database",
    # which is what almost everyone wants - see vanilla_library.
    vanilla_choice: str = ""
    # Switch the game's file check off for a blocked mod's files without
    # asking. On, unlike the two above, at the user's decision: without it a
    # mod that replaces a checked file simply refuses to apply, and the only
    # way forward is a panel the person has to be told about first. The change
    # is one byte per file, no program code, the executable is copied before
    # it is touched, and Tools > Hash Patcher puts it back - so the thing being
    # done without asking is both small and undoable. It is still written to
    # the log and said in the status bar, never done quietly, and the box
    # unticks it for anyone who would rather be asked each time.
    auto_switch_file_check_off: bool = True
    # Give a decal a free number when it shares one with another decal - two
    # decal packs starting at the same list number, as Kaos' Decals and the
    # Crossover pack did. On at the user's request (2026-12-17). It only ever
    # happens as part of a save the player starts, only to decals a mod put on
    # a shared number, the mod list says beforehand what will move, and the
    # log lists every move. A decal's number is only its place in the list:
    # saves keep decals by id, so nobody's decals are touched.
    fix_decal_numbers: bool = True
    # How the mod list is sorted. Remembered because somebody who prefers to
    # read the list by name wants that every time. The search box and the
    # category and tag filters are deliberately NOT remembered: a filter left on
    # from last time hides mods, and "where did my mods go" is a worse first
    # five minutes than retyping a search.
    mod_sort: str = "order"
    # How big the text is, in percent. Remembered because somebody who needs
    # larger type needs it every time, not once.
    text_scale: int = 100
    # Ask GitHub for a newer version each time the program starts. Off until
    # the player switches it on, like everything else that goes online; Help >
    # Check for updates asks whenever they click it.
    check_for_updates: bool = False
    # A version the player said to skip, so the check at start stays quiet
    # about it. A manual check still offers it.
    skipped_update: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "Settings":
        defaults = Settings()
        return Settings(
            auto_reapply=bool(data.get("auto_reapply", defaults.auto_reapply)),
            watchdog_enabled=bool(data.get("watchdog_enabled", defaults.watchdog_enabled)),
            poll_seconds=max(1, int(data.get("poll_seconds", defaults.poll_seconds) or 5)),
            dark_mode=bool(data.get("dark_mode", defaults.dark_mode)),
            keep_backups=max(1, int(data.get("keep_backups", defaults.keep_backups) or 5)),
            icon_folder=str(data.get("icon_folder", defaults.icon_folder) or ""),
            vanilla_choice=str(data.get("vanilla_choice", defaults.vanilla_choice) or ""),
            auto_switch_file_check_off=bool(
                data.get(
                    "auto_switch_file_check_off", defaults.auto_switch_file_check_off
                )
            ),
            fix_decal_numbers=bool(data.get("fix_decal_numbers", defaults.fix_decal_numbers)),
            mod_sort=_a_sort(data.get("mod_sort"), defaults.mod_sort),
            text_scale=clamp_scale(
                data.get("text_scale", defaults.text_scale)
            ),
            check_for_updates=bool(data.get("check_for_updates", defaults.check_for_updates)),
            skipped_update=str(data.get("skipped_update", defaults.skipped_update) or ""),
        )


@dataclass
class State:
    path: Path
    db_path: str = ""
    db_sha256_at_last_save: str = ""
    db_mtime_at_last_save: float = 0.0
    last_saved_at: str = ""
    # Explicit game folder (the one holding BrgGame), used for asset_file mods
    # when it cannot be derived from db_path - a loose masters.db, a test setup.
    game_root_override: str = ""
    # Set once the database has been scanned for mods already in it, so the
    # offer is made on a first run and never nags afterwards.
    adoption_offered: bool = False
    # Builds whose clean copy the player has already been asked about, so
    # saying no once is not asked again on every start.
    clean_copy_asked: list[str] = field(default_factory=list)
    enabled_mods: list[str] = field(default_factory=list)
    modpacks: dict[str, list[str]] = field(default_factory=dict)
    applied: dict[str, AppliedRecord] = field(default_factory=dict)
    # mod id -> the keys of that mod's patches the player has switched off.
    # Lets one imported rework stay a single mod whose parts toggle.
    disabled_patches: dict[str, list[str]] = field(default_factory=dict)
    # Parts that ship switched off and have been switched on. Kept apart from
    # disabled_patches rather than folded into one map of choices, so a
    # state.json written by an older build still reads exactly as it did.
    enabled_patches: dict[str, list[str]] = field(default_factory=dict)
    # mod id -> {setting id: the number the player chose}. Only choices that
    # differ from the mod's default are kept, so a mod whose author later
    # changes a default carries players who never touched it along.
    mod_settings: dict[str, dict] = field(default_factory=dict)
    # The mod list as it was last applied to this install - which mods, their
    # settings and parts - as the saves' own notes (savelink.py) record it, so
    # a save arriving from another PC can be told apart from what is here.
    # Empty until the first Save Mod List with this version.
    applied_choice: dict = field(default_factory=dict)
    settings: Settings = field(default_factory=Settings)
    # Set once state.json has been replaced from outside - by bringing an older
    # copy's history over - so this now out-of-date copy can never write its
    # own over it. Not saved.
    read_only: bool = field(default=False, compare=False)

    # -- persistence -----------------------------------------------------

    @staticmethod
    def load(path: Path) -> "State":
        path = Path(path)
        state = State(path=path)
        if not path.is_file():
            return state
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A corrupt state file is not worth crashing over: start clean and
            # keep the old one around so the user can look at it.
            try:
                path.replace(path.with_suffix(".json.corrupt"))
            except OSError:
                pass
            return state
        if not isinstance(data, dict):
            return state

        state.db_path = str(data.get("db_path", "") or "")
        state.db_sha256_at_last_save = str(data.get("db_sha256_at_last_save", "") or "")
        state.db_mtime_at_last_save = float(data.get("db_mtime_at_last_save", 0.0) or 0.0)
        state.last_saved_at = str(data.get("last_saved_at", "") or "")
        state.game_root_override = str(data.get("game_root_override", "") or "")
        state.adoption_offered = bool(data.get("adoption_offered", False))
        state.clean_copy_asked = [str(b) for b in data.get("clean_copy_asked", []) or []]
        state.enabled_mods = [str(m) for m in data.get("enabled_mods", []) or []]
        state.modpacks = {
            str(name): [str(m) for m in mods]
            for name, mods in (data.get("modpacks") or {}).items()
            if isinstance(mods, list)
        }
        state.applied = {
            str(mod_id): AppliedRecord.from_dict(record)
            for mod_id, record in (data.get("applied") or {}).items()
            if isinstance(record, dict)
        }
        state.enabled_patches = {
            str(mod_id): [str(k) for k in (keys or [])]
            for mod_id, keys in (data.get("enabled_patches") or {}).items()
        }
        state.disabled_patches = {
            str(mod_id): [str(k) for k in keys]
            for mod_id, keys in (data.get("disabled_patches") or {}).items()
            if isinstance(keys, list)
        }
        state.mod_settings = {
            str(mod_id): {
                str(key): value
                for key, value in chosen.items()
                if is_setting_value(value)
            }
            for mod_id, chosen in (data.get("mod_settings") or {}).items()
            if isinstance(chosen, dict)
        }
        choice = data.get("applied_choice")
        state.applied_choice = choice if isinstance(choice, dict) else {}
        state.settings = Settings.from_dict(data.get("settings") or {})
        return state

    def save(self) -> None:
        if self.read_only:
            return
        payload = {
            "version": STATE_VERSION,
            "db_path": self.db_path,
            "db_sha256_at_last_save": self.db_sha256_at_last_save,
            "db_mtime_at_last_save": self.db_mtime_at_last_save,
            "last_saved_at": self.last_saved_at,
            "game_root_override": self.game_root_override,
            "adoption_offered": self.adoption_offered,
            "clean_copy_asked": self.clean_copy_asked,
            "enabled_mods": self.enabled_mods,
            "modpacks": self.modpacks,
            "applied": {mod_id: record.to_dict() for mod_id, record in self.applied.items()},
            "disabled_patches": {k: v for k, v in self.disabled_patches.items() if v},
            "enabled_patches": {k: v for k, v in self.enabled_patches.items() if v},
            "mod_settings": {k: v for k, v in self.mod_settings.items() if v},
            "applied_choice": self.applied_choice,
            "settings": self.settings.to_dict(),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    # -- enabled list ----------------------------------------------------

    def is_enabled(self, mod_id: str) -> bool:
        return mod_id in self.enabled_mods

    def set_enabled(self, mod_id: str, enabled: bool) -> None:
        if enabled and mod_id not in self.enabled_mods:
            self.enabled_mods.append(mod_id)
        elif not enabled and mod_id in self.enabled_mods:
            self.enabled_mods.remove(mod_id)

    def is_part_enabled(self, mod_id: str, patch_key: str) -> bool:
        """Parts are on unless switched off, so an ordinary mod needs no entry."""
        return patch_key not in self.disabled_patches.get(mod_id, ())

    def is_part_on(self, mod_id: str, patch_key: str, ships_on: bool) -> bool:
        """Is this part active, given how it ships and what the player chose?"""
        if ships_on:
            return patch_key not in self.disabled_patches.get(mod_id, ())
        return patch_key in self.enabled_patches.get(mod_id, ())

    def set_part_enabled(
        self, mod_id: str, patch_key: str, enabled: bool, *, ships_on: bool = True
    ) -> None:
        """Record what the player chose for one part.

        Which map it goes in depends on how the part ships, so that in both
        cases the map holds only choices that differ from the mod as written -
        and a part left alone is recorded nowhere at all.
        """
        which = self.disabled_patches if ships_on else self.enabled_patches
        wanted = (not enabled) if ships_on else enabled
        keys = list(which.get(mod_id, ()))
        if wanted and patch_key not in keys:
            keys.append(patch_key)
        elif not wanted and patch_key in keys:
            keys.remove(patch_key)
        if keys:
            which[mod_id] = keys
        else:
            which.pop(mod_id, None)

    def order_of(self, mod_id: str) -> int | None:
        """1-based position in the load order, or None when disabled."""
        if mod_id not in self.enabled_mods:
            return None
        return self.enabled_mods.index(mod_id) + 1

    def move(self, mod_id: str, delta: int) -> bool:
        """Shift a mod up (-1) or down (+1) the load order. False if it cannot."""
        if mod_id not in self.enabled_mods:
            return False
        old = self.enabled_mods.index(mod_id)
        new = old + delta
        if not 0 <= new < len(self.enabled_mods):
            return False
        self.enabled_mods.insert(new, self.enabled_mods.pop(old))
        return True

    def set_position(self, mod_id: str, position: int) -> bool:
        """Put a mod at a 1-based position in the load order.

        A position off either end is pulled to the nearest end rather than
        refused: typing 99 into the box plainly means "last", and a mod that
        would not move is not an error worth a beep.
        """
        if mod_id not in self.enabled_mods:
            return False
        old = self.enabled_mods.index(mod_id)
        new = max(0, min(position - 1, len(self.enabled_mods) - 1))
        if new == old:
            return False
        self.enabled_mods.insert(new, self.enabled_mods.pop(old))
        return True

    def set_order(self, mod_ids: list[str]) -> None:
        """Replace the load order, keeping any enabled mod not mentioned."""
        wanted = [m for m in mod_ids if m in self.enabled_mods]
        self.enabled_mods = wanted + [m for m in self.enabled_mods if m not in wanted]

    def prune_missing(self, installed_ids: set[str]) -> list[str]:
        """Drop enabled ids whose folder is gone. Returns the dropped ids."""
        gone = [mod_id for mod_id in self.enabled_mods if mod_id not in installed_ids]
        for mod_id in gone:
            self.enabled_mods.remove(mod_id)
        return gone

    # -- DB fingerprint --------------------------------------------------

    def stamp_db(self, db_path: Path) -> None:
        """Record the current hash/mtime as 'this is what our mods are on'."""
        db_path = Path(db_path)
        self.db_path = str(db_path)
        self.db_sha256_at_last_save = sha256_file(db_path)
        self.db_mtime_at_last_save = os.path.getmtime(db_path)
        self.last_saved_at = datetime.now().isoformat(timespec="seconds")

    # -- applied records -------------------------------------------------

    def record_applied(self, mod_id: str, record: AppliedRecord) -> None:
        self.applied[mod_id] = record

    def forget_applied(self, mod_id: str) -> None:
        self.applied.pop(mod_id, None)

    # -- modpacks --------------------------------------------------------

    def save_modpack(self, name: str, mod_ids: list[str] | None = None) -> None:
        self.modpacks[name] = list(mod_ids if mod_ids is not None else self.enabled_mods)

    def load_modpack(self, name: str) -> list[str]:
        if name not in self.modpacks:
            raise KeyError(name)
        self.enabled_mods = list(self.modpacks[name])
        return self.enabled_mods

    def delete_modpack(self, name: str) -> None:
        self.modpacks.pop(name, None)
