"""The Armor and Weapon Skins mod: its SQL, and the BrgGame.upk change it carries.

The .PackagePatch (tools/build_skins.py) changes nine functions: the Lab's skin
menu (SetupTopMenu, TickASync, AddArmorSkinItemsSelectPanel, GetArmorSkinCount,
CheckNewMark, SetButtonGuide, Render) and both RefreshEquipPartMesh. The SQL adds
the Weapon Skins menu text, the weapon type tabs' texts (names, type ids, family
lists), each family's look group and the weapons left out as the same look as
another. It is run on a copy of the real vanilla database.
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
MOD = PROJECT_ROOT / "mods" / "Armor and Weapon Skins"
VANILLA_DB = PROJECT_ROOT / "LiD Vanilla DB" / "5.0.5.0" / "masters.db"
PATCH = MOD / "tfc" / "Game" / "BrgGame" / "CookedPCConsole" / "BrgGame.upk.PackagePatch"
ARMOR = ("PTTP_HEAD", "PTTP_BODY", "PTTP_LEGS")
CHANGED = {
    "BrgUIMenu_PartShop\\SetupTopMenu",
    "BrgUIMenu_PartShop\\TickASync",
    "BrgUIMenu_PartShop\\AddArmorSkinItemsSelectPanel",
    "BrgUIMenu_PartShop\\GetArmorSkinCount",
    "BrgUIMenu_PartShop\\CheckNewMark",
    "BrgUIMenu_PartShop\\SetButtonGuide",
    "BrgUIMenu_PartShop\\Render",
    "BrgCommonPawn_CustomChara\\RefreshEquipPartMesh",
    "BrgUIActor_Chara_Base\\RefreshEquipPartMesh",
}


def run(con: sqlite3.Connection, mod) -> None:
    for patch in mod.patches:
        if patch.type == "raw_sql":
            con.executescript(patch.sql)


class TheMod(unittest.TestCase):
    def test_nothing_to_set(self) -> None:
        # 0.4.0 had a setting adding 312 armor pieces to the list; every one of
        # them was the same look as a skin the game already offers.
        mod = load_mod_folder(MOD)
        self.assertEqual(mod.settings, [])
        self.assertEqual([p.type for p in mod.patches], ["raw_sql", "tfc_installer"])
        self.assertIn("TXT_WSKN", mod.patches[0].sql)
        self.assertIn("BrgGame.upk", mod.requires_check_off)

    def test_the_package_change_is_the_nine_skin_functions(self) -> None:
        patch = PP.read(PATCH.read_bytes())
        self.assertEqual(len(patch.objects), len(CHANGED))
        paths = {ref.full_path for ref in patch.object_references}
        self.assertTrue(CHANGED <= paths, CHANGED - paths)
        names = {ref.text for ref in patch.name_references}
        self.assertTrue({"GetPartList", "GetArmorSkinPart", "CheckArmorSkinTarget", "GetLocalizeTextST",
                         "AddPlaySoundCue", "GetPtArmTypeIcon", "Draw_Image_UseGuide", "AllOnlyDispItemTab",
                         "ClearArmorSkin", "GetArmorSkin"} <= names)
        self.assertIn("BrgUIMenuPart_ItemSelect\\mDispTypeString", paths)     # the tab's name
        texts = PATCH.read_bytes()
        for text_id in (b"SHOP.TXT_WSKN_N", b"SHOP.TXT_WSKN_T", b"SHOP.TXT_WSKN_F", b"SHOP.TXT_WSKN_P",
                        b"SHOP.TXT_WSKN_I_", b"SHOP.TXT_WSKN_G_", b"SHOP.TXT_WSKN_X", b"LID_WSKN_",
                        b"TUB.TXT_COMMON_ALL"):
            self.assertIn(text_id + b"\0", texts)


@unittest.skipUnless(VANILLA_DB.is_file(), "needs the vanilla database")
class OnTheVanillaDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._run = tempfile.TemporaryDirectory()
        self.db = Path(self._run.name) / "masters.db"
        shutil.copy2(VANILLA_DB, self.db)
        self.addCleanup(self._run.cleanup)
        self.con = sqlite3.connect(str(self.db))
        self.addCleanup(self.con.close)

    def skins(self) -> dict[str, int]:
        return dict(self.con.execute("SELECT id, skin FROM master_part"))

    def test_the_menu_text_in_every_language(self) -> None:
        run(self.con, load_mod_folder(MOD))
        rows = self.con.execute("SELECT lang, txt FROM master_text WHERE sct = 'SHOP' AND id = 'TXT_WSKN'").fetchall()
        self.assertEqual(len(rows), 10)
        self.assertIn(("int", "Weapon Skins"), rows)

    def texts(self, lang: str) -> dict[str, str]:
        return dict(self.con.execute("SELECT id, txt FROM master_text WHERE sct = 'SHOP' AND id GLOB 'TXT_WSKN_*' "
                                     "AND lang = ?", (lang,)))

    def shown(self) -> list[str]:
        """the weapons the Weapon Skins list shows"""
        return [pid for (pid,) in self.con.execute(
            "SELECT p.id FROM master_part AS p WHERE p.id GLOB 'PT_ARM_WP*' "
            "AND EXISTS (SELECT 1 FROM master_part_asset AS pa WHERE pa.id = p.id)")]

    def test_the_type_tab_texts(self) -> None:
        run(self.con, load_mod_folder(MOD))
        english = self.texts("int")
        count = int(english["TXT_WSKN_N"])
        self.assertEqual(count, 54)
        families = {pid[:12] for pid in self.shown()}
        self.assertEqual(len(self.shown()), 381)
        # N, T0..Tn, P1..Pn, F1..Fn, I_<type> for each type, G_<family> for each family, X
        self.assertEqual(len(english), 1 + (count + 1) + 3 * count + len(families) + 1)
        self.assertEqual(english["TXT_WSKN_T0"], "All")              # the game's own All tab name
        self.assertEqual(english["TXT_WSKN_T1"], "Machete")             # PTARMTP_01, the first type
        self.assertEqual(english["TXT_WSKN_P1"], "PTARMTP_01")
        self.assertEqual(english["TXT_WSKN_I_PTARMTP_01"], "1")
        self.assertEqual(english["TXT_WSKN_T17"], "Landmine")           # its type has no name: the weapon's
        self.assertTrue(all(english[f"TXT_WSKN_T{n}"] for n in range(count + 1)))
        for n in range(1, count + 1):
            self.assertEqual(english["TXT_WSKN_I_" + english[f"TXT_WSKN_P{n}"]], str(n))
        for lang in ("jpn", "deu", "kor"):
            self.assertEqual(len(self.texts(lang)), len(english), lang)

    def test_weapons_held_and_modelled_alike_share_a_look(self) -> None:
        run(self.con, load_mod_folder(MOD))
        english = self.texts("int")
        count = int(english["TXT_WSKN_N"])
        # each weapon is worn under its own type's slot, "LID_WSKN_" then the type id
        slot = {k[len("TXT_WSKN_G_"):]: v for k, v in english.items() if k.startswith("TXT_WSKN_G_")}
        self.assertEqual(set(slot), {pid[:12] for pid in self.shown()})
        type_of = dict(self.con.execute("SELECT substr(id, 1, 12), subtype FROM master_ptarm WHERE id GLOB 'PT_ARM_WP*'"))
        for family, key in slot.items():
            self.assertEqual(key, "LID_WSKN_" + type_of[family], family)
        self.assertEqual(len(set(slot.values())), count)                 # one per type
        self.assertNotEqual(slot["PT_ARM_WP031"], slot["PT_ARM_WP025"])   # KAMAS and sniper: their own
        # the looks a type's tab offers: its look group, the same list for every type in it
        offers = {english[f"TXT_WSKN_P{n}"]: frozenset(english[f"TXT_WSKN_F{n}"].split(","))
                  for n in range(1, count + 1)}
        self.assertEqual(len(set(offers.values())), 22)
        for tid, families in offers.items():
            self.assertIn(tid, {type_of[f] for f in families}, tid)       # its own weapons are in it
            for f in families:                                           # and the group is closed
                self.assertEqual(offers[type_of[f]], families, (tid, f))
        # KAMAS rifles and sniper rifles; bats and machetes - not rifles and bats
        self.assertIn("PT_ARM_WP025", offers[type_of["PT_ARM_WP031"]])
        self.assertIn("PT_ARM_WP005", offers[type_of["PT_ARM_WP001"]])
        self.assertNotIn("PT_ARM_WP001", offers[type_of["PT_ARM_WP031"]])

    def looks(self) -> dict[str, tuple]:
        """each weapon the list could show -> its models, which is what you see"""
        out: dict[str, list] = {}
        for pid, asset in self.con.execute("SELECT id, asset FROM master_part_asset WHERE id GLOB 'PT_ARM_WP*' "
                                           "ORDER BY id, asset"):
            out.setdefault(pid, []).append(asset)
        return {pid: tuple(models) for pid, models in out.items()}

    def test_each_look_is_listed_once(self) -> None:
        # "Beam Katana 1" to "4" are one model five times; Jackal Sword and
        # Jackal Sword R are one model. Every look but the first is left out.
        run(self.con, load_mod_folder(MOD))
        hidden_text = self.texts("int")["TXT_WSKN_X"]
        self.assertTrue(hidden_text.startswith(",") and hidden_text.endswith(","))
        hidden = set(filter(None, hidden_text.split(",")))
        looks = self.looks()
        shown = [pid for pid in self.shown() if pid not in hidden]
        self.assertTrue(hidden <= set(self.shown()))
        self.assertEqual(len(shown), len(set(looks[pid] for pid in self.shown())))   # one per look
        self.assertEqual(len({looks[pid] for pid in shown}), len(shown))
        self.assertEqual((len(self.shown()), len(shown), len(hidden)), (381, 275, 106))
        self.assertIn("PT_ARM_WP001_0N1", shown)                     # Beam Katana 1 stands for all five
        self.assertTrue({"PT_ARM_WP001_0N2", "PT_ARM_WP001_0N5"} <= hidden)
        # A look with a named weapon is shown under a name.
        named = {pid for (pid,) in self.con.execute(
            "SELECT p.id FROM master_part AS p JOIN master_text AS t ON t.sct || '.' || t.id = p.name "
            "AND t.lang = 'int' WHERE p.id GLOB 'PT_ARM_WP*'")}
        for pid in shown:
            if pid not in named:
                self.assertFalse(any(looks.get(o) == looks[pid] for o in named), pid)
        for lang in ("jpn", "deu", "kor"):
            self.assertEqual(self.texts(lang)["TXT_WSKN_X"], hidden_text, lang)

    def test_the_texts_are_rewritten_not_added_twice(self) -> None:
        mod = load_mod_folder(MOD)
        run(self.con, mod)
        first = self.texts("int")
        run(self.con, mod)
        self.assertEqual(self.texts("int"), first)

    def test_no_part_is_changed(self) -> None:
        before = self.skins()
        run(self.con, load_mod_folder(MOD))
        self.assertEqual(before, self.skins())

    def test_the_games_armor_skins_are_each_look_once(self) -> None:
        # What the Armor Skins list shows: every head, body and legs piece the
        # game marks as a skin. Their models never repeat, so nothing is left out.
        run(self.con, load_mod_folder(MOD))
        shown = [pid for (pid,) in self.con.execute(
            "SELECT id FROM master_part WHERE skin >= 1 AND type IN (?, ?, ?)", ARMOR)]
        models: dict[str, list] = {}
        for pid, asset in self.con.execute("SELECT id, asset FROM master_part_asset ORDER BY id, tp, asset"):
            models.setdefault(pid, []).append(asset)
        types = dict(self.con.execute("SELECT id, type FROM master_part"))
        looks = {(types[pid], tuple(models.get(pid, ()))) for pid in shown}
        self.assertEqual(len(shown), 661)
        self.assertEqual(len(looks), len(shown))

class TheSaveEditorLeavesSkinsOn(unittest.TestCase):
    """With the mod on, a worn armor skin does not need research, so lowering a
    research line in the save editor no longer takes the skin off."""

    def rules_from(self, with_mod: bool):
        from lid_db_manager import saveresearch as R

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "masters.db"
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE master_text (sct TEXT, id TEXT, snd TEXT, lang TEXT, txt TEXT, type INT)")
        if with_mod:
            con.execute("INSERT INTO master_text VALUES ('SHOP', 'TXT_WSKN', '', 'int', 'Weapon Skins', 1)")
        con.commit()
        con.close()
        return R.ResearchRules.read(db, catalog=R.Catalog.read(None))

    def test_it_knows_the_mod_is_on(self) -> None:
        self.assertTrue(self.rules_from(True).skins_free)
        self.assertFalse(self.rules_from(False).skins_free)

    def test_a_worn_skin_stays(self) -> None:
        from types import SimpleNamespace

        from lid_db_manager import saveresearch as R

        worn = [{"slot": "PTTP_HEAD", "ptid": "PT_MIL_HEAD_001"}]
        save = SimpleNamespace(doc={"soul": {"armorskin": worn}}, note=lambda *a: None)
        rules = self.rules_from(True)
        R._check_skins(save, rules, {}, {})
        self.assertEqual(len(worn), 1)
        self.assertEqual(R.skins_lost(save, rules, {"PT_MIL_HEAD_001": 1}), [])


if __name__ == "__main__":
    unittest.main()
