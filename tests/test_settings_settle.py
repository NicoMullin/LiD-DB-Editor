"""Choosing a value must not wait for the mod list to be rebuilt."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed")

from lid_db_manager.manager import Manager  # noqa: E402
from lid_db_manager.paths import AppPaths  # noqa: E402
from lid_db_manager.ui import main_window as mw  # noqa: E402

MOD = {
    "id": "m", "name": "M", "description": "x", "version": "1.0.0", "author": "test",
    "settings": [
        {"id": "a", "label": "A", "type": "toggle", "default": True},
        {"id": "b", "label": "B", "default": 1, "min": 1, "max": 9, "when": {"a": True}},
    ],
    "patches": [{"type": "raw_sql", "sql": "UPDATE t SET a = {{b}};"}],
}


class SettingsSettle(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "mods" / "m").mkdir(parents=True)
        (root / "mods" / "m" / "mod.json").write_text(json.dumps(MOD), encoding="utf-8")
        self.manager = Manager(AppPaths(root))
        self.manager.state.settings.check_for_updates = False
        with mock.patch.object(mw.MainWindow, "_first_run_checks"):
            self.window = mw.MainWindow(self.manager)
            QTest.qWait(1)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.window.diff_view.show_mod("m")
        spy = mock.patch.object(
            self.window.mod_list, "refresh", wraps=self.window.mod_list.refresh)
        self.refresh = spy.start()
        self.addCleanup(spy.stop)

    def test_the_list_catches_up_once_after_several_changes(self):
        self.window._settings_settle.setInterval(50)
        for value in (2, 3, 4):
            self.window._on_setting_changed("m", "b", value)
        self.refresh.assert_not_called()
        QTest.qWait(300)
        self.assertEqual(self.refresh.call_count, 1)
        self.assertIn("B is now 4", self.window.statusBar().currentMessage())

    def test_the_value_itself_is_taken_and_shown_at_once(self):
        self.window._on_setting_changed("m", "b", 7)
        self.assertEqual(self.manager.state.mod_settings["m"], {"b": 7})
        self.assertEqual(self.window.diff_view._editors["b"].value(), 7)

    def test_a_full_refresh_leaves_nothing_to_catch_up(self):
        self.window._on_setting_changed("m", "b", 5)
        self.window.refresh()
        self.assertFalse(self.window._settings_settle.isActive())


if __name__ == "__main__":
    unittest.main()
