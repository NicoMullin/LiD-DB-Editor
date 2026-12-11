"""Building a package once per save, and not at all when nothing changed.

Every mod changing BrgGame.upk used to unpack the package the mod before it had
packed, read its 173,000-entry export table twice, make its change and pack it
all again. With a dozen mods that was minutes of the same work. Now the package
is decoded once, every change goes into that one buffer in the old order, and
it is packed once (upk/stackbuild.py). What comes out must decode to exactly
what the old chain made.

And a save that changes nothing about a package leaves it alone: the last
save's recipe for it - the stock file and every part laid on it - is kept, and
when both it and the game's file still match, it is not rebuilt.
"""

from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fixtures import write_mod
from test_asset_file import COOKED, build_game_tree

from lid_db_manager import asset_runner
from lid_db_manager.asset_runner import _Stacked, _wanted_transforms
from lid_db_manager.mod_loader import load_mod_folder
from lid_db_manager.upk import bytepatch
from lid_db_manager.upk import package as P

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TARGET = f"{COOKED}/BrgGame.upk"
GAME_PACKAGE = Path(os.environ.get(
    "LID_GAME_UPK",
    r"C:\Program Files (x86)\Steam\steamapps\common\LET IT DIE"
    r"\BrgGame\CookedPCConsole\BrgGame.upk"))

DROP_DELAY = b"\x2c\x06\x1f" + b"Item Drop Delay Time" + b"\x00\x28\x2c"
MUSHROOM_DELAY = b"\x2c\x07\x1f" + b"Start Mushroom Delay Time" + b"\x00\x28\x2c"
TAIL = b"\x25\x1e\xcd\xcc\xcc\x3d\x16"
SPEED_Z = b"\x2c\x09\x1f" + b"Speed Z" + b"\x00\x27\x2c"
SPEED_XY = b"\x2c\x0a\x1f" + b"Speed XY" + b"\x00\x27\x1d"
MAX_MOVE = b"\x2c\x12\x1f" + b"Max Move Time" + b"\x00\x28\x2c"


def a_readable_package(chunks: list[bytes]) -> bytes:
    """A small package whose (empty) tables read, so the one-pass build takes it.

    Laid out as the game's are: the body's offsets count from where the header
    would end without its chunk table, and the tables sit at the body's start.
    """
    head = bytearray()
    head += struct.pack("<I", P.TAG)
    head += struct.pack("<HH", P.FILE_VERSION, P.LICENSEE_VERSION)
    head += struct.pack("<i", 0)                    # total header size, filled in below
    head += struct.pack("<i", 1) + b"\x00"           # folder name
    head += struct.pack("<I", 0)                    # package flags
    counts_at = len(head)
    head += b"\x00" * (11 * 4)                      # counts and offsets, filled in below
    head += b"\x00" * 16                            # guid
    head += struct.pack("<i", 0)                    # no generations
    head += struct.pack("<ii", 0, 0)                # engine, cooker
    head += struct.pack("<I", P.COMPRESS_LZO)
    table_at = len(head)
    head += struct.pack("<i", len(chunks))
    head += b"\x00" * (16 * len(chunks))
    body_flat_at = table_at + 4                     # the header without its chunk table
    for slot in (1, 3, 5, 6, 7, 10):                # name/export/import/depends/guids/thumbs
        struct.pack_into("<i", head, counts_at + slot * 4, body_flat_at)

    out = bytearray(head)
    flat_at, entries = body_flat_at, []
    for raw in chunks:
        blob = bytepatch.encode_chunk(raw, 512)
        entries.append((flat_at, len(raw), len(out), len(blob)))
        out += blob
        flat_at += len(raw)
    for number, entry in enumerate(entries):
        struct.pack_into("<4I", out, table_at + 4 + number * 16, *entry)
    struct.pack_into("<i", out, 8, len(head))
    return bytes(out)


def decoded(data: bytes) -> bytes:
    return P.decompressed(data)[1]


def drops_body(fill: bytes = b"pad") -> bytes:
    return (fill * 60
            + DROP_DELAY + b"\x14" + TAIL
            + MUSHROOM_DELAY + b"\x14" + TAIL
            + SPEED_Z + b"\x28\x2c\x5a"
            + SPEED_XY + struct.pack("<i", -15) + b"\x2c\x0f"
            + MAX_MOVE + b"\x28" + TAIL
            + fill * 60)


def old_chain(patch, target: str, data: bytes) -> bytes:
    with mock.patch.object(_Stacked, "_one_pass_parts", lambda self, target: None):
        return patch.transform_target(target, data)


class OnePassMatchesTheOldChain(unittest.TestCase):
    def setUp(self) -> None:
        # As loaded, with every part in it - the coin part too - so every edit runs.
        self.drops = load_mod_folder(PROJECT_ROOT / "mods" / "instant-drops")

    def stacked(self):
        patch, _mod_id = _wanted_transforms([self.drops])[TARGET]
        self.assertIsInstance(patch, _Stacked)
        return patch

    def test_byte_edits_decode_the_same_either_way(self) -> None:
        data = a_readable_package([b"first chunk " * 100, drops_body(), b"last chunk " * 80])
        patch = self.stacked()
        self.assertIsNotNone(patch._one_pass_parts(TARGET), "the one-pass build was not used")
        self.assertEqual(decoded(patch.transform_target(TARGET, data)),
                         decoded(old_chain(patch, TARGET, data)))

    def test_the_drop_wait_lands(self) -> None:
        data = a_readable_package([b"first chunk " * 100, drops_body(), b"last chunk " * 80])
        out = decoded(self.stacked().transform_target(TARGET, data))
        self.assertEqual(out[out.find(DROP_DELAY) + len(DROP_DELAY)], 0)
        self.assertEqual(out[out.find(MUSHROOM_DELAY) + len(MUSHROOM_DELAY)], 0)

    def test_chunks_nobody_changed_are_copied_across_as_they_were(self) -> None:
        data = a_readable_package([b"first chunk " * 100, drops_body(), b"last chunk " * 80])
        out = self.stacked().transform_target(TARGET, data)
        before, after = P.read_summary(data), P.read_summary(out)

        def blob(raw, chunk):
            return raw[chunk.compressed_offset:chunk.compressed_offset + chunk.compressed_size]

        self.assertEqual(blob(out, after.chunks[0]), blob(data, before.chunks[0]))
        self.assertEqual(blob(out, after.chunks[2]), blob(data, before.chunks[2]))
        self.assertNotEqual(blob(out, after.chunks[1]), blob(data, before.chunks[1]))
        # And no left-over copy of the changed chunk: the file holds three.
        self.assertEqual(len(out), len(data) - len(blob(data, before.chunks[1]))
                         + len(blob(out, after.chunks[1])))

    def test_a_failure_still_names_the_mod(self) -> None:
        data = a_readable_package([b"nothing to find here " * 50])
        with self.assertRaisesRegex(ValueError, "instant-drops's change could not be made"):
            self.stacked().transform_target(TARGET, data)

    def test_a_package_without_readable_tables_falls_back_to_the_old_way(self) -> None:
        from test_package_bytes import a_package, decoded as decoded_by_chunks

        data, _flat = a_package([drops_body()])
        out = decoded_by_chunks(self.stacked().transform_target(TARGET, data))
        self.assertEqual(out[out.find(DROP_DELAY) + len(DROP_DELAY)], 0)

    def test_it_says_what_it_is_doing(self) -> None:
        from lid_db_manager.progress import Progress

        said = []
        data = a_readable_package([drops_body()])
        self.stacked().transform_target(TARGET, data,
                                        progress=Progress(lambda text, value: said.append(text)))
        self.assertTrue(any("instant-drops" in text for text in said), said)
        self.assertTrue(any("packing" in text for text in said), said)


@unittest.skipUnless(GAME_PACKAGE.is_file(), "needs LET IT DIE installed (set LID_GAME_UPK)")
class AgainstTheRealPackage(unittest.TestCase):
    def test_package_patches_and_byte_edits_decode_the_same_either_way(self) -> None:
        mods = [load_mod_folder(PROJECT_ROOT / "mods" / name)
                for name in ("Animation Speed", "instant-drops", "Skip Intro", "Quest Limit")]
        patch, _mod_id = _wanted_transforms(mods)[TARGET]
        self.assertIsNotNone(patch._one_pass_parts(TARGET))
        game = GAME_PACKAGE.read_bytes()
        try:
            new = patch.transform_target(TARGET, game)
        except ValueError as exc:
            self.skipTest(f"these mods are not for this game build ({exc})")
        self.assertEqual(decoded(new), decoded(old_chain(patch, TARGET, game)))
        self.assertLess(len(new), len(old_chain(patch, TARGET, game)))


class SameRecipeLeftAlone(unittest.TestCase):
    """The second save of an unchanged package does not rebuild it."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.game = build_game_tree(self.root)
        self.cooked = self.game / "BrgGame" / "CookedPCConsole"
        self.backups = self.root / "backups"
        self.store = self.backups / "game_files"
        self.mods = self.root / "mods"
        self.mods.mkdir()
        self.stock = a_readable_package([b"lead " * 200, drops_body()])
        (self.cooked / "BrgGame.upk").write_bytes(self.stock)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def a_mod(self, value: int = 0):
        edits = [{"name": "Item Drop Delay Time",
                  "find": [{"hex": DROP_DELAY.hex()}], "follows": [{"hex": TAIL.hex()}],
                  "write": {"type": "u8", "value": value}},
                 {"name": "Start Mushroom Delay Time",
                  "find": [{"hex": MUSHROOM_DELAY.hex()}], "follows": [{"hex": TAIL.hex()}],
                  "write": {"type": "u8", "value": value}}]
        folder = write_mod(self.mods, "waits", {
            "requires_check_off": ["BrgGame.upk"],
            "patches": [{"type": "package_bytes", "target": TARGET, "edits": edits[:1]},
                        {"type": "package_bytes", "target": TARGET, "edits": edits[1:]}]})
        return load_mod_folder(folder)

    def save(self, mod):
        return asset_runner.apply_asset_patches([mod], self.game, self.backups)

    def built(self) -> dict:
        return json.loads((self.store / "built.json").read_text(encoding="utf-8"))

    def test_the_first_save_builds_it_and_notes_the_recipe(self) -> None:
        report = self.save(self.a_mod())
        self.assertTrue(report.ok, report.error)
        self.assertEqual(report.copied, [TARGET])
        self.assertIn(TARGET, self.built())

    def test_a_second_save_with_nothing_changed_leaves_it_alone(self) -> None:
        self.assertTrue(self.save(self.a_mod()).ok)
        written = (self.cooked / "BrgGame.upk").read_bytes()
        with mock.patch("lid_db_manager.upk.stackbuild.build",
                        side_effect=AssertionError("rebuilt")):
            report = self.save(self.a_mod())
        self.assertTrue(report.ok, report.error)
        self.assertEqual(report.copied, [])
        self.assertEqual(report.skipped, 1)
        self.assertEqual((self.cooked / "BrgGame.upk").read_bytes(), written)

    def test_a_changed_setting_rebuilds_it(self) -> None:
        self.assertTrue(self.save(self.a_mod(0)).ok)
        report = self.save(self.a_mod(7))
        self.assertTrue(report.ok, report.error)
        self.assertEqual(report.copied, [TARGET])
        out = decoded((self.cooked / "BrgGame.upk").read_bytes())
        self.assertEqual(out[out.find(DROP_DELAY) + len(DROP_DELAY)], 7)

    def test_a_game_file_replaced_since_is_rebuilt(self) -> None:
        self.assertTrue(self.save(self.a_mod()).ok)
        (self.cooked / "BrgGame.upk").write_bytes(self.stock)   # as Steam's Verify would
        report = self.save(self.a_mod())
        self.assertTrue(report.ok, report.error)
        self.assertEqual(report.copied, [TARGET])
        out = decoded((self.cooked / "BrgGame.upk").read_bytes())
        self.assertEqual(out[out.find(DROP_DELAY) + len(DROP_DELAY)], 0)

    def test_a_different_engine_version_rebuilds_it(self) -> None:
        from lid_db_manager.upk import stackbuild

        self.assertTrue(self.save(self.a_mod()).ok)
        with mock.patch.object(asset_runner, "BUILD_ENGINE", "something newer"), \
                mock.patch.object(stackbuild, "build", wraps=stackbuild.build) as spy:
            report = self.save(self.a_mod())
        self.assertTrue(report.ok, report.error)
        self.assertTrue(spy.called, "it was not rebuilt")

    def test_the_record_is_written_whole(self) -> None:
        # So a package no mod rebuilds any more drops out of it.
        self.assertTrue(self.save(self.a_mod()).ok)
        asset_runner._remember_built(self.backups, {"built": {}})
        self.assertEqual(self.built(), {})

    def test_a_part_that_cannot_say_what_it_adds_is_always_rebuilt(self) -> None:
        class Mark:
            def to_pristine(self, raw):
                return raw

            def transform(self, raw):
                return raw + b" mark"

        self.assertIsNone(asset_runner._recipe(Mark(), "m", TARGET, b"stock"))


if __name__ == "__main__":
    unittest.main()
