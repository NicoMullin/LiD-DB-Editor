"""Two decal packs giving decals the same number, found and moved on save.

Kaos' Decals added its decals at list numbers 330-341 - the same numbers the
Crossover pack gives the 37 console-only decals it unlocks - so only one decal
per number showed up in the game. The mod list now says so before a save, and a
save moves the later pack's decals to free numbers (decal_numbers).
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from fixtures import build_db, query, write_mod

from lid_db_manager import adopt, decal_numbers
from lid_db_manager.conflict import KIND_DECAL_NUMBER
from lid_db_manager.dbdiff import DbDelta, TableDelta
from lid_db_manager.manager import Manager
from lid_db_manager.paths import AppPaths

# The clean database: list numbers 1-3, and SKL_POWER_01 console-only (0).
CLEAN = {"SKL_EXPUP_01": (1, 1), "SKL_EXPUP_02": (2, 2), "SKL_POWER_01": (3, 0),
         "SKL_FREE_01": (4, 3)}

# Like Crossover: unlock the console-only decal at list number 4.
UNLOCK_SQL = "UPDATE master_skill SET no_steam = 4 WHERE id = 'SKL_POWER_01';"
# Like Kaos' Decals: two new decals at list numbers 4 and 5 (4 is taken above).
PACK_SQL = """
INSERT INTO master_skill (id, name, buy_money, val0, no, no_steam) VALUES ('SKL_NEW_A', 'A', 1, 0, 5, 4);
INSERT INTO master_skill (id, name, buy_money, val0, no, no_steam) VALUES ('SKL_NEW_B', 'B', 1, 0, 6, 5);
"""


def add_numbers(db: Path) -> None:
    con = sqlite3.connect(str(db))
    con.execute("ALTER TABLE master_skill ADD COLUMN no INTEGER")
    con.execute("ALTER TABLE master_skill ADD COLUMN no_steam INTEGER")
    for decal, (no, no_steam) in CLEAN.items():
        con.execute("UPDATE master_skill SET no = ?, no_steam = ? WHERE id = ?", (no, no_steam, decal))
    con.commit()
    con.close()


class Ranges(unittest.TestCase):
    def test_numbers_read_as_ranges(self) -> None:
        self.assertEqual(decal_numbers.number_ranges([330, 331, 332, 340]), "330-332, 340")
        self.assertEqual(decal_numbers.number_ranges([7]), "7")
        self.assertEqual(decal_numbers.number_ranges([]), "")


class Fixing(unittest.TestCase):
    def setUp(self) -> None:
        run = tempfile.TemporaryDirectory()
        self.addCleanup(run.cleanup)
        self.db = build_db(Path(run.name) / "masters.db")
        add_numbers(self.db)
        self.vanilla = decal_numbers.read_vanilla(self.db)

    def con(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db))
        self.addCleanup(con.close)
        return con

    def test_nothing_shared_moves_nothing(self) -> None:
        self.assertEqual(decal_numbers.fix(self.con(), self.vanilla), [])

    def test_zero_is_not_a_number(self) -> None:
        con = self.con()
        con.execute("UPDATE master_skill SET no_steam = 0 WHERE id = 'SKL_EXPUP_01'")
        self.assertEqual(decal_numbers.fix(con, self.vanilla), [])

    def test_a_game_decal_keeps_its_own_number_and_the_added_one_moves(self) -> None:
        con = self.con()
        con.execute("INSERT INTO master_skill (id, no, no_steam) VALUES ('SKL_NEW_A', 9, 2)")
        moves = decal_numbers.fix(con, self.vanilla)
        self.assertEqual(moves, [decal_numbers.Move("SKL_NEW_A", "no_steam", 2, 4)])
        self.assertEqual(
            con.execute("SELECT no_steam FROM master_skill WHERE id IN ('SKL_EXPUP_02', 'SKL_NEW_A') "
                        "ORDER BY id").fetchall(), [(2,), (4,)])

    def test_a_game_decal_beats_an_added_one_and_added_ones_keep_their_order(self) -> None:
        con = self.con()
        con.execute(UNLOCK_SQL)
        con.executescript(PACK_SQL.replace("INSERT", "INSERT OR REPLACE"))
        con.execute("INSERT INTO master_skill (id, no, no_steam) VALUES ('SKL_NEW_C', 7, 4)")
        moves = decal_numbers.fix(con, self.vanilla)
        # 4 is held by the game's own SKL_POWER_01 (unlocked there); A and C were
        # added, A first, so they go to the next free numbers in that order.
        self.assertEqual([(m.decal, m.old, m.new) for m in moves],
                         [("SKL_NEW_A", 4, 6), ("SKL_NEW_C", 4, 7)])


class Saving(unittest.TestCase):
    def setUp(self) -> None:
        run = tempfile.TemporaryDirectory()
        self.addCleanup(run.cleanup)
        self.root = Path(run.name)
        self.paths = AppPaths(self.root / "manager").ensure()
        self.db = build_db(self.root / "game" / "masters.db")
        add_numbers(self.db)
        self.manager = Manager(self.paths)
        self.manager.set_db_path(self.db)

    def mod(self, mod_id: str, sql: str) -> None:
        write_mod(self.paths.mods_dir, mod_id, {"patches": [{"type": "raw_sql_file", "path": "mod.sql"}]},
                  **{"mod.sql": sql})
        self.manager.rescan()
        self.manager.set_enabled(mod_id, True)

    def save(self):
        report = self.manager.save_mod_list()
        self.assertTrue(report.ok, report.error)
        return report

    def numbers(self) -> dict:
        return dict(query(self.db, "SELECT id, no_steam FROM master_skill"))

    def test_the_second_pack_moves_and_stays_moved(self) -> None:
        self.mod("unlock", UNLOCK_SQL)
        self.mod("pack", PACK_SQL)
        self.save()
        # The list can say it now: the clean copy exists after the first save.
        notes = [c for c in self.manager.conflicts().conflicts if c.kind == KIND_DECAL_NUMBER]
        self.assertEqual(len(notes), 1)
        self.assertIn("pack and unlock both use decal list number 4", notes[0].message())
        self.assertIn("the decal from pack moves to 6", notes[0].message())
        self.assertEqual(self.manager.conflicts().severity_for("pack"), "warning")

        self.assertEqual(self.numbers()["SKL_NEW_A"], 6)
        self.assertEqual(self.numbers()["SKL_NEW_B"], 5)
        self.assertEqual(self.numbers()["SKL_POWER_01"], 4)
        first = self.numbers()
        report = self.save()
        self.assertEqual(self.numbers(), first)
        self.assertIn("moved 1 decal(s)", report.summary_line())

    def test_unticking_the_pack_takes_its_decals_away(self) -> None:
        before = self.numbers()
        self.mod("unlock", UNLOCK_SQL)
        self.mod("pack", PACK_SQL)
        self.save()
        self.manager.set_enabled("pack", False)
        self.save()
        self.assertEqual(self.numbers(), {**before, "SKL_POWER_01": 4})
        self.manager.set_enabled("unlock", False)
        self.save()
        self.assertEqual(self.numbers(), before)

    def test_switched_off_it_leaves_the_numbers_and_says_how_to_fix_them(self) -> None:
        self.manager.state.settings.fix_decal_numbers = False
        self.mod("unlock", UNLOCK_SQL)
        self.mod("pack", PACK_SQL)
        report = self.save()
        self.assertEqual(report.decal_moves, [])
        self.assertEqual(self.numbers()["SKL_NEW_A"], 4)
        notes = [c.message() for c in self.manager.conflicts().conflicts
                 if c.kind == KIND_DECAL_NUMBER]
        self.assertEqual(len(notes), 1)
        self.assertIn('Tick "Fix decal numbers"', notes[0])

    def test_a_mod_not_touching_decals_is_never_measured(self) -> None:
        self.mod("prices", "UPDATE master_shop_product_price SET price = 1 WHERE id = 'PRD_CONTINUE_G1';")
        self.save()
        self.assertEqual(self.manager.decal_clashes(), [])
        self.assertFalse(self.manager._writes_decal_numbers(self.manager.enabled_mods()[0]))


class Adopting(unittest.TestCase):
    def test_a_moved_decal_is_still_the_packs(self) -> None:
        columns = ["id", "name", "no", "no_steam"]
        mod_delta = DbDelta([TableDelta("master_skill", ["id"], columns,
                                        inserts=[("SKL_NEW_A", "A", 5, 4)])])
        theirs = DbDelta([TableDelta("master_skill", ["id"], columns,
                                     inserts=[("SKL_NEW_A", "A", 5, 6)])])
        self.assertEqual(adopt.match_mod("pack", "pack", mod_delta, theirs).inserts_present, 1)
        other = DbDelta([TableDelta("master_skill", ["id"], columns,
                                    inserts=[("SKL_NEW_A", "Changed", 5, 6)])])
        self.assertEqual(adopt.match_mod("pack", "pack", mod_delta, other).inserts_present, 0)


if __name__ == "__main__":
    unittest.main()
