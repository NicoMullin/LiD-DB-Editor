"""The Unbreakable Gear mod: no wear for the player, and gear costs more.

The .PackagePatch (tools/build_unbreakable_gear.py) changes the four checks the
game asks before taking durability off: IsWeaponDurabilityDown,
IsWeaponShotDurabilityDown, IsWeaponDurabilityDownBySkillMove and
IsArmorDurabilityDown. Each answers "no wear" when CheckNeoBuffAttribute() (the
game's own "is this the player?") is true. The SQL multiplies master_part.price_s,
the Choku-Funsha buy price, and leaves price_b, the sell price, alone. It is run
on a copy of the real vanilla database.
"""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from lid_db_manager.mod_loader import load_mod_folder
from lid_db_manager.upk import packagepatch as PP

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MOD = PROJECT_ROOT / "mods" / "Unbreakable Gear"
VANILLA_DB = PROJECT_ROOT / "LiD Vanilla DB" / "5.0.6.0" / "masters.db"
PATCH = MOD / "tfc" / "Game" / "BrgGame" / "CookedPCConsole" / "BrgGame.upk.PackagePatch"
CHANGED = {
    "BrgCommonPawn_CustomChara\\IsWeaponDurabilityDown",
    "BrgCommonPawn_CustomChara\\IsWeaponShotDurabilityDown",
    "BrgCommonPawn_CustomChara\\IsWeaponDurabilityDownBySkillMove",
    "BrgCommonPawn_CustomChara\\IsArmorDurabilityDown",
}
GEAR = ("PTTP_ARM", "PTTP_HEAD", "PTTP_BODY", "PTTP_LEGS")


def run(con: sqlite3.Connection, mod) -> None:
    for patch in mod.patches:
        if patch.type == "raw_sql":
            con.executescript(patch.sql)


class TheMod(unittest.TestCase):
    def test_one_price_setting_and_the_package_change(self) -> None:
        mod = load_mod_folder(MOD)
        self.assertEqual([(s.id, s.kind, s.default) for s in mod.settings], [("price", "integer", 10)])
        self.assertEqual([p.type for p in mod.patches], ["raw_sql", "tfc_installer"])
        self.assertIn("BrgGame.upk", mod.requires_check_off)

    def test_the_sell_price_is_never_touched(self) -> None:
        sql = next(p for p in load_mod_folder(MOD).patches if p.type == "raw_sql").sql
        self.assertNotIn("price_b", sql)

    def test_the_package_change_is_the_four_wear_checks(self) -> None:
        patch = PP.read(PATCH.read_bytes())
        self.assertEqual(len(patch.objects), len(CHANGED))
        paths = {ref.full_path for ref in patch.object_references}
        self.assertTrue(CHANGED <= paths, CHANGED - paths)
        self.assertIn("BrgPawn_BaseNative\\mDurabilityDownDisable", paths)     # the stock check, kept
        names = {ref.text for ref in patch.name_references}
        self.assertIn("CheckNeoBuffAttribute", names)


@unittest.skipUnless(VANILLA_DB.is_file(), "needs the vanilla database")
class OnTheVanillaDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._run = tempfile.TemporaryDirectory()
        self.db = Path(self._run.name) / "masters.db"
        shutil.copy2(VANILLA_DB, self.db)
        self.addCleanup(self._run.cleanup)
        self.con = sqlite3.connect(str(self.db))
        self.addCleanup(self.con.close)

    def prices(self) -> dict[str, tuple]:
        return {r[0]: r[1:] for r in self.con.execute("SELECT id, type, price_s, price_b FROM master_part")}

    def test_gear_costs_ten_times_by_default(self) -> None:
        before = self.prices()
        run(self.con, load_mod_folder(MOD))
        after = self.prices()
        changed = 0
        for pid, (kind, buy, sell) in before.items():
            self.assertEqual(after[pid][2], sell, pid)
            if kind in GEAR:
                self.assertEqual(after[pid][1], buy * 10, pid)
                changed += buy > 0
            else:
                self.assertEqual(after[pid][1], buy, pid)
        self.assertGreater(changed, 1300)

    def test_x1_is_stock(self) -> None:
        before = self.prices()
        run(self.con, load_mod_folder(MOD).with_settings({"price": 1}))
        self.assertEqual(before, self.prices())

    def test_the_dearest_piece_at_x100_still_fits_the_game(self) -> None:
        run(self.con, load_mod_folder(MOD).with_settings({"price": 100}))
        dearest = self.con.execute("SELECT MAX(price_s) FROM master_part").fetchone()[0]
        self.assertLess(dearest, 2**31 - 1)
        self.assertLess(dearest, 999_999_999)       # BRG_GAME_MONEY_MAX


if __name__ == "__main__":
    unittest.main()
