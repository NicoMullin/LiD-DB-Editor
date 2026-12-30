"""A SQL file is scanned once, however many copies of its mod are built."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from lid_db_manager import manager as manager_module  # noqa: E402
from lid_db_manager import patch as patch_module  # noqa: E402
from lid_db_manager.manager import Manager  # noqa: E402
from lid_db_manager.mod import load_mod_json  # noqa: E402
from lid_db_manager.paths import AppPaths  # noqa: E402

MOD = {
    "id": "cache_test",
    "name": "Cache test",
    "description": "x",
    "version": "1.0.0",
    "author": "test",
    "settings": [
        {"id": "cost", "label": "Cost", "type": "choice", "default": "low",
         "options": [{"value": "low", "label": "Low"},
                     {"value": "high", "label": "High"}]},
        {"id": "other", "label": "Other", "default": 1, "min": 1, "max": 9},
    ],
    "patches": [{"type": "raw_sql_file", "path": "a.sql"}],
}


class ParseCache(unittest.TestCase):
    def setUp(self):
        patch_module._SHARED_PARSE_CACHE.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "mod.json").write_text(json.dumps(MOD), encoding="utf-8")
        self.sql = self.folder / "a.sql"
        self.sql.write_text("UPDATE t SET a = {{cost}};", encoding="utf-8")
        self.mod = load_mod_json(self.folder)
        spy = mock.patch.object(
            patch_module, "split_statements", wraps=patch_module.split_statements)
        self.scan = spy.start()
        self.addCleanup(spy.stop)

    def statement(self, **chosen) -> str:
        (patch,) = self.mod.with_settings(chosen).patches
        return patch.statements()[0]

    def test_a_rebuilt_copy_is_not_scanned_again(self):
        self.statement(cost="high")
        self.statement(cost="high")
        self.assertEqual(self.scan.call_count, 1)

    def test_a_setting_the_file_does_not_use_is_not_a_new_scan(self):
        self.statement(cost="high", other=2)
        self.statement(cost="high", other=3)
        self.assertEqual(self.scan.call_count, 1)

    def test_a_setting_the_file_uses_is(self):
        self.assertIn("= low", self.statement(cost="low", other=2))
        self.assertIn("= high", self.statement(cost="high", other=2))
        self.assertIn("= low", self.statement(cost="low", other=2))

    def test_a_label_placeholder_counts_as_using_the_setting(self):
        self.sql.write_text("UPDATE t SET a = '{{cost:label}}';", encoding="utf-8")
        self.assertIn("'Low'", self.statement(cost="low", other=2))
        self.assertIn("'High'", self.statement(cost="high", other=2))

    def test_an_edited_file_is_read_again(self):
        self.statement(other=2)
        self.sql.write_text("UPDATE t SET b = {{other}};", encoding="utf-8")
        later = self.sql.stat().st_mtime_ns + 5_000_000_000
        os.utime(self.sql, ns=(later, later))
        self.assertIn("b = 2", self.statement(other=2))
        self.assertIn("b = 3", self.statement(other=3))

    def test_a_missing_file_reads_as_empty(self):
        self.sql.unlink()
        (patch,) = self.mod.with_settings({"other": 2}).patches
        self.assertEqual(patch.statements(), [])

    def test_many_other_scripts_do_not_push_one_out(self):
        self.statement(other=2)
        for number in range(300):
            patch_module._share_parse(("other", number), 1000, ())
        self.statement(other=2)
        self.assertEqual(self.scan.call_count, 1)

    def test_past_the_size_limit_the_least_recently_used_goes(self):
        with mock.patch.object(patch_module, "_SHARED_PARSE_LIMIT", 100):
            for name in ("a", "b"):
                patch_module._share_parse(name, 40, (name,))
            patch_module._shared_parse("a")
            patch_module._share_parse("c", 40, ("c",))
        self.assertEqual(list(patch_module._SHARED_PARSE_CACHE), ["a", "c"])

    def test_the_columns_written_are_not_shared_by_reference(self):
        (patch,) = self.mod.with_settings({"other": 2}).patches
        patch.resolved_targets().clear()
        self.assertEqual(patch.resolved_targets(), {("t", "a")})

    def test_a_scan_already_running_is_waited_for(self):
        copies = [self.mod.with_settings({"other": 2}).patches[0] for _ in range(4)]
        threads = [threading.Thread(target=copy.tables) for copy in copies]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.scan.call_count, 1)


class ScanAhead(unittest.TestCase):
    def setUp(self):
        patch_module._SHARED_PARSE_CACHE.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        mod = dict(MOD, patches=[
            {"type": "raw_sql_file", "path": "a.sql", "when": {"cost": "high"}}])
        (root / "mods" / "cache_test").mkdir(parents=True)
        (root / "mods" / "cache_test" / "mod.json").write_text(json.dumps(mod), encoding="utf-8")
        (root / "mods" / "cache_test" / "a.sql").write_text("UPDATE t SET a = 1;", encoding="utf-8")
        self.manager = Manager(AppPaths(root))

    def test_a_big_script_behind_a_setting_is_read_before_it_is_chosen(self):
        with mock.patch.object(manager_module, "SCAN_AHEAD_SIZE", 5):
            self.manager.scan_ahead("cache_test").join()
        self.manager.set_mod_setting("cache_test", "cost", "high")
        with mock.patch.object(patch_module, "split_statements") as scan:
            self.assertEqual(self.manager.configured_mod("cache_test").tables(), {"t"})
        scan.assert_not_called()

    def test_small_scripts_are_left_alone(self):
        self.assertIsNone(self.manager.scan_ahead("cache_test"))


if __name__ == "__main__":
    unittest.main()
