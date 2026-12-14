"""The Stew Multi-Pull mod: "Purchase xN" in the Mushroom Club's stew menu.

It is a .PackagePatch that replaces eight functions in BrgGame.upk with longer
copies - seven of the stew menu, BrgUIMenu_SkillExchange, and one of the box
stew's lineup grid - one patch for each count the player can choose. Since
0.7.0 the menu also lets the player pick a pity decal in a stew's Check
Lineup (Triangle), and the mod writes each stew's pity pull count for
lid-stewpull.dll.
A patch carries both functions whole, so most of what can go wrong - a jump
landing mid-statement, a token the engine cannot read, a table the patch would
have to grow - is checked here without the game.
"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lid_db_manager.asset_runner import _wanted_transforms
from lid_db_manager.mod_loader import load_mod_folder

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "tools"))
from ue3dis import Dis  # noqa: E402

TARGET = "BrgGame/CookedPCConsole/BrgGame.upk"
# Stew Multi Pull goes with a plugin, so it lives in its own repository
# (LiD-Stew-Multi-Pull), not in mods/. Found beside this checkout, or where
# LID_STEW_MULTI_PULL says; without it these tests are skipped.
MOD = Path(os.environ.get(
    "LID_STEW_MULTI_PULL",
    PROJECT_ROOT.parent / "LiD Stew Multi Pull" / "mods" / "Stew Multi Pull"))
if not MOD.is_dir():
    raise unittest.SkipTest(f"needs the LiD Stew Multi Pull repository ({MOD})")
COUNTS = (5, 10, 15, 20, 25)
PATCH_PATH = Path("Game") / "BrgGame" / "CookedPCConsole" / "BrgGame.upk.PackagePatch"
PATCHES = {n: MOD / "tfc" / f"x{n}" / PATCH_PATH for n in COUNTS}
TOOL = MOD.parent.parent / "tools" / "build_stew_multi_pull.py"
GAME_PACKAGE = Path(os.environ.get(
    "LID_GAME_UPK",
    r"C:\Program Files (x86)\Steam\steamapps\common\LET IT DIE"
    r"\BrgGame\CookedPCConsole\BrgGame.upk"))
# Fighter Class Passives needs a plugin, so it lives in its own repository
# (LiD-Fighter-Class-Passives), not in mods/. Found beside this checkout, or
# where LID_FIGHTER_PASSIVES says; without it these tests are skipped.
FIGHTER_PASSIVES = Path(os.environ.get(
    "LID_FIGHTER_PASSIVES",
    PROJECT_ROOT.parent / "LiD Fighter Mod" / "LiD Fighter Mod" / "mods" / "fighter-passives"))
DROP_DELAY = b"\x2c\x06\x1f" + b"Item Drop Delay Time" + b"\x00\x28\x2c"
MENU = "BrgUIMenu_SkillExchange\\SetGachaTopMenuType"
TICK = "BrgUIMenu_SkillExchange\\Tick"
DRAW = "BrgUIMenu_SkillExchange_BoxGachaLineup\\DrawList"
CHECK = "BrgUIMenu_SkillExchange\\GetStateAfterGacha"
PRICE_LINE = "BrgUIMenu_SkillExchange\\RenderGachaMenu"
REQUEST = "BrgUIMenu_SkillExchange\\NetGacha"
RENDER = "BrgUIMenu_SkillExchange\\Render"
GUIDE = "BrgUIMenu_SkillExchange\\SetButtonGuide"
PICKED = "I:BrgUIMenu_SkillExchange\\mGachaResultSkillId"
COST = "(I:BrgUIMenu_SkillExchange\\mCurrentGachaProperty).BrgUIMenu_SkillExchange\\SkillExchange_GachaProperty\\mCost"
GRID_LIST = ("I:BrgUIMenu_SkillExchange\\mBOXGachaLineup.{skip=0x9,BrgUIMenu_SkillExchange_BoxGachaLineup"
             "\\mBoxGachaSkillList,0}I:BrgUIMenu_SkillExchange_BoxGachaLineup\\mBoxGachaSkillList")
COUNT_BYTE = "I:BrgUIMenu_SkillExchange\\mReturnState"
MATINEE = "L:BrgUIMenu_SkillExchange\\Tick\\Matinee"
HEADER = 48


def read_script(data: bytes, refs: dict[int, str] | None = None, names: dict[int, str] | None = None):
    """A function's export data -> (statements, the reader that read them)."""
    mem, disk = struct.unpack_from("<ii", data, HEADER - 8)
    refs, names = refs or {}, names or {}
    reader = Dis(data[HEADER:HEADER + disk], obj_of=lambda r: refs.get(r, f"#{r}"),
                 name_of=lambda i: names.get(i, f"name#{i}"))
    lines = reader.run()
    return lines, reader, mem, disk


def script_text(data: bytes, refs: dict[int, str], names: dict[int, str] | None = None) -> str:
    lines, *_ = read_script(data, refs, names)
    return "\n".join(line[4] for line in lines)


class TheMod(unittest.TestCase):
    def test_it_is_one_package_patch_for_brggame_upk_and_the_pity_rows(self) -> None:
        mod = load_mod_folder(MOD)
        self.assertEqual([p.type for p in mod.patches], ["tfc_installer"] + ["raw_sql"] * 4)
        self.assertEqual(mod.patches[0].transform_targets(), [TARGET])
        self.assertEqual([p.key for p in mod.patches[1:]],
                         ["pity-button", "pity-regular", "pity-dm", "pity-fest"])
        self.assertEqual(mod.requires_check_off, ["BrgGame.upk"])

    def test_each_stew_has_its_own_pity(self) -> None:
        mod = load_mod_folder(MOD)
        for stew, key, needs in (("regular", "LID_PITY_NORMAL", ()), ("dm", "LID_PITY_DM", ("Death Metals",)),
                                 ("fest", "LID_PITY_FEST", ("Events and Seasons",))):
            with self.subTest(stew=stew):
                switch, pulls = mod.setting(f"pity_{stew}"), mod.setting(f"pity_{stew}_pulls")
                self.assertEqual((switch.default, pulls.default, pulls.minimum, pulls.maximum), (1, 100, 10, 500))
                self.assertEqual(switch.needs_mods, needs)
                self.assertEqual(pulls.needs_mods, needs)
                self.assertEqual(pulls.when, ((f"pity_{stew}", (1,)),))
                chosen = mod.with_settings({f"pity_{stew}_pulls": 250})
                (row,) = [p for p in chosen.patches if p.key == f"pity-{stew}"]
                self.assertIn(f"('{key}', 250)", row.sql)
                off = mod.with_settings({f"pity_{stew}": False})
                self.assertNotIn(f"pity-{stew}", [p.key for p in off.patches])

    def test_the_pity_button_has_a_word_in_every_language(self) -> None:
        (button,) = [p for p in load_mod_folder(MOD).patches if p.key == "pity-button"]
        for lang in ("int", "esn", "deu", "fra", "ita", "ptb", "jpn", "chn", "kan", "kor"):
            for key in ("TXT_LID_PITY", "TXT_LID_PITY_LEFT", "TXT_LID_PITY_NONE"):
                self.assertIn(f"('MSHR_KAIKAN', '{key}', '', '{lang}', ", button.sql)
        self.assertEqual(button.sql.count("#0/#1"), 10)
        self.assertEqual(button.sql.count("#2"), 10)

    def test_ten_unless_the_player_chooses(self) -> None:
        mod = load_mod_folder(MOD)
        self.assertEqual(mod.patches[0].source_rel, "tfc/x10")
        self.assertIn("Purchase x10", mod.description)

    def test_each_choice_picks_its_own_patch(self) -> None:
        mod = load_mod_folder(MOD)
        self.assertEqual([o.value for o in mod.setting("count").options], [str(n) for n in COUNTS])
        for n in COUNTS:
            chosen = mod.with_settings({"count": str(n)})
            self.assertEqual(chosen.patches[0].source_rel, f"tfc/x{n}")
            self.assertIn(f"Purchase x{n}", chosen.description)

    def test_there_is_a_patch_for_every_choice_and_no_other(self) -> None:
        folders = sorted(p.name for p in (MOD / "tfc").iterdir())
        self.assertEqual(folders, sorted(f"x{n}" for n in COUNTS))
        for n, path in PATCHES.items():
            self.assertTrue(path.is_file(), n)


class ThePatches(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from lid_db_manager.upk import packagepatch
        cls.patches, cls.refs, cls.names, cls.functions = {}, {}, {}, {}
        for n, path in PATCHES.items():
            patch = packagepatch.read(path)
            refs = {r.index: r.full_path for r in patch.object_references}
            cls.patches[n], cls.refs[n] = patch, refs
            cls.names[n] = {r.index: r.text for r in patch.name_references}
            cls.functions[n] = {refs[o.export_index + 1]: o.data for o in patch.objects}

    def each(self):
        for n in COUNTS:
            with self.subTest(count=n):
                yield n, self.functions[n], self.refs[n]

    def test_they_change_no_table(self) -> None:
        from lid_db_manager.upk import apply
        for n, _, _ in self.each():
            self.assertEqual(apply.unsupported(self.patches[n]), "")

    def test_they_replace_the_eight_functions_and_nothing_else(self) -> None:
        for n, functions, _ in self.each():
            self.assertEqual(sorted(functions), sorted([MENU, TICK, CHECK, PRICE_LINE, REQUEST, RENDER, DRAW, GUIDE]))

    def test_both_read_back_to_their_end(self) -> None:
        for n, functions, refs in self.each():
            for path, data in functions.items():
                lines, reader, mem, disk = read_script(data, refs)
                self.assertEqual(lines[-1][4], "END", path)
                self.assertEqual((reader.pos, reader.mem), (disk, mem), path)

    def test_every_jump_lands_on_a_statement(self) -> None:
        for n, functions, refs in self.each():
            for path, data in functions.items():
                lines, reader, *_ = read_script(data, refs)
                starts = {line[1] for line in lines}
                for _, kind, to in reader.targets:
                    self.assertIn(to, starts, f"{path}: a {kind} to {to:#x}")

    def test_they_name_everything_the_new_code_relies_on(self) -> None:
        # Otherwise a game update that moved one of them would not be caught,
        # and the function would quietly use the wrong object.
        for n, functions, refs in self.each():
            for path, data in functions.items():
                _, reader, *_ = read_script(data, refs)
                used = {ref for _, ref in reader.objs if ref}
                self.assertEqual(used - set(refs), set(), path)

    def test_the_count_lives_in_the_unused_byte(self) -> None:
        for n, functions, refs in self.each():
            text = script_text(functions[TICK], refs)
            self.assertIn(f"{COUNT_BYTE} = {n}b", text)
            self.assertIn(f"{COUNT_BYTE} = 0b", text)
            # a repeat pull is one where 0 < count < N
            self.assertIn(f"N150(pcast0x3a({COUNT_BYTE}), {n})", text)

    def test_repeat_pulls_skip_the_animation_whatever_the_decal(self) -> None:
        # 0.2.0 kept the super-rare animation for 4- and 5-star decals; in game
        # it zoomed the camera out mid-run, so no pull's stars are looked at
        for n, functions, refs in self.each():
            self.assertNotIn(f"pcast0x3a({MATINEE})", script_text(functions[TICK], refs))

    def test_ten_is_the_patch_this_version_ships(self) -> None:
        # 0.2.1's x10 (b48bb365...a293), proven in game, showed a card for
        # every decal; 0.3.0 (6eb28676...5f1c, proven) showed them all in the
        # grid; 0.4.0 (e0a460ee...1973, proven) asks for the run's whole price and
        # can do it in one request; 0.4.1 raises the grid a little (8d4f280d...c7d4, proven); 0.5.2 is
        # the same code rebuilt for game 1.92, whose new names moved every number
        # (2b49bd3f...9441); 0.7.0 adds the pity pick and the pity line (ae9ed851...ab96);
        # 0.7.1 is 0.7.0 rebuilt for game 1.93, whose new names moved every number again
        # (39b8c993...7b92); 0.7.2 is the same code rebuilt for game 1.94, which moved them once more
        # (1ee356ea...c7be); 0.7.3 is the same code rebuilt for game 1.95 (7 new names)
        import hashlib
        self.assertEqual(hashlib.sha256(PATCHES[10].read_bytes()).hexdigest(),
                         "dbca8802682dc5e0fee31accb4f7fb6a3eddb4915ad2c539f74008a6dbda5e12")

    def test_triangle_in_check_lineup_picks_the_pity_decal(self) -> None:
        for n, functions, refs in self.each():
            tick = script_text(functions[TICK], refs, self.names[n])
            self.assertIn("mEdgeInput, 128), 0))", tick)
            self.assertIn(f"{PICKED} = N112(N112(N112('LID_PITY=', (I:BrgUIMenu_SkillExchange\\mCurrentGachaProperty)"
                          ".BrgUIMenu_SkillExchange\\SkillExchange_GachaProperty\\mGachaid[0,0]), '|'), ", tick)
            self.assertIn("mSkillListDetailFiltered[", tick)
            guide = script_text(functions[GUIDE], refs, self.names[n])
            self.assertIn("mIcon[0,1] = 3b", guide)
            self.assertIn("'MSHR_KAIKAN.TXT_LID_PITY'", guide)
            self.assertIn("pcast0x3a(I:BrgUIMenu_Base\\mState), 24)", guide)

    def test_the_pick_goes_with_the_next_pull_and_draws_no_card(self) -> None:
        for n, functions, refs in self.each():
            request = script_text(functions[REQUEST], refs, self.names[n])
            self.assertIn(f"N122(N128({PICKED}, 9), 'LID_PITY=')", request)
            self.assertIn(f"{PICKED} = ''", request)
            render = script_text(functions[RENDER], refs, self.names[n])
            self.assertIn(f"N123(N128({PICKED}, 9), 'LID_PITY=')", render)

    def test_the_stew_menu_shows_how_far_the_pity_is(self) -> None:
        # in the box stews' "Remaining" line: lid-stewpull.dll's LID_PITY_<stew>
        # entry, the pick still waiting before the saved one
        entry = "(I:BrgUIMenu_SkillExchange\\mNowBoxgachas[L:BrgUIMenu_SkillExchange\\RenderGachaMenu\\I])"
        for n, functions, refs in self.each():
            line = script_text(functions[PRICE_LINE], refs, self.names[n])
            self.assertIn("mNowBoxgachas.find(name:mGacha_id,N112('LID_PITY_', ", line)
            self.assertIn("'MSHR_KAIKAN.TXT_GACHA_LEFT'", line)       # box stews keep theirs
            self.assertIn("'MSHR_KAIKAN.TXT_LID_PITY_LEFT'", line)
            self.assertIn("'MSHR_KAIKAN.TXT_LID_PITY_NONE'", line)
            self.assertIn("'MSHR_KAIKAN.TXT_GACHA_LINEUP'", line)
            self.assertIn("l__text_v01_num[0,0], ", line)
            self.assertIn(f"{entry}.BrgGameBase\\BrgNetworkDeclStruct\\BrgDbUserBoxGacha\\mContents[0,0][1])"
                          ".BrgGameBase\\BrgNetworkDeclStruct\\BrgDbUserBoxGachaContent\\mRest[0,0]", line)
            self.assertIn(f"N128({PICKED}, N125(N112(N112('LID_PITY=', ", line)
            self.assertIn("GetSkillNameLocalizeText(", line)

    def test_a_run_fills_the_grid_instead_of_showing_cards(self) -> None:
        for n, functions, refs in self.each():
            text = script_text(functions[TICK], refs, self.names[n])
            # emptied when a run starts, and again when the grid closes
            self.assertEqual(text.count("mBOXGachaLineup.{skip=0xa,None,0}ClearLineup()"), 3)
            self.assertIn(f"len({GRID_LIST}) = N146(len({GRID_LIST}), 1)", text)
            self.assertIn("SkillID[0,1] = L:BrgUIMenu_SkillExchange\\Tick\\gachaSkillId", text)
            self.assertIn("StartWait(0.0f, 19)", text)
            # every decal of the reply joins the grid
            self.assertIn("mResult).BrgGameBase\\BrgNetworkDeclStruct\\BrgDbSkillGachaResult\\mSklids[0,0][L:BrgUIMenu_SkillExchange\\Tick\\gachaIndex]", text)
            # a plain Purchase still shows its card: the card's own call stays, beside the grid's
            self.assertEqual(text.count("F:BrgUIMenu_SkillExchange\\InitializeGachaResult("), 2)

    def test_a_box_stew_still_goes_back_to_its_own_menu(self) -> None:
        for n, functions, refs in self.each():
            text = script_text(functions[TICK], refs, self.names[n])
            self.assertEqual(text.count("StartWait(0.0f, 18)"), 3)

    def test_a_run_asks_for_its_whole_price(self) -> None:
        run_times = f"(N151(pcast0x3a({COUNT_BYTE}), 0) ? pcast0x3a({COUNT_BYTE}) : 1)"
        for n, functions, refs in self.each():
            check = script_text(functions[CHECK], refs, self.names[n])
            self.assertIn(f"N152(N144({COST}[0,0], {run_times}), L:", check)
            line = script_text(functions[PRICE_LINE], refs, self.names[n])
            # Purchase xN's price while the cursor is on it, and back after the line
            self.assertIn(f"{COST}[0,1] = N144({COST}[0,0], (N154(pcast0x3a(I:BrgUIMenu_SkillExchange\\mGachaMenu), 1) ? ", line)
            self.assertIn(f" ? {n} : 1) : 1))", line)
            self.assertIn(f"{COST}[0,1] = N145({COST}[0,0], ", line)

    def test_the_request_marks_a_run_for_the_plugin(self) -> None:
        for n, functions, refs in self.each():
            text = script_text(functions[REQUEST], refs, self.names[n])
            self.assertIn("'LID_MULTI_LEFT='", text)
            self.assertIn("'LID_MULTI_ALL='", text)
            self.assertIn(f"N154(pcast0x3a({COUNT_BYTE}), {n})", text)

    def test_the_grid_shows_three_rows_and_its_page(self) -> None:
        for n, functions, refs in self.each():
            tick = script_text(functions[TICK], refs, self.names[n])
            self.assertIn("mListH,0}I:BrgUIMenu_SkillExchange_BoxGachaLineup\\mListH = 3", tick)
            self.assertIn("mListH,0}I:BrgUIMenu_SkillExchange_BoxGachaLineup\\mListH = 2", tick)
            render = script_text(functions[RENDER], refs, self.names[n])
            self.assertIn("DrawText_UseImgPos(", render)
            self.assertIn("'/'", render)

    def test_the_grid_rows_follow_the_cursor(self) -> None:
        grid = "BrgUIMenu_SkillExchange_BoxGachaLineup\\"
        for n, functions, refs in self.each():
            text = script_text(functions[DRAW], refs)
            self.assertIn(f"F:{grid}DrawListCursor(L:{grid}DrawList\\inHUD, N147(I:{grid}mCursorPos, "
                          f"N147(L:{grid}DrawList\\Index, N144(I:{grid}mListH, I:{grid}mListW))))", text)

    def test_the_menu_reads_purchase_xn_in_the_games_own_words(self) -> None:
        for n, functions, refs in self.each():
            text = script_text(functions[MENU], refs)
            self.assertIn(f"'MSHR_KAIKAN.TXT_GACHA_TIMES', pcast0x53({n})", text)
            self.assertIn("I:BrgUIMenu_SkillExchange\\mGachaMenuSelectItemNum = 3", text)

    def test_they_differ_only_in_the_count(self) -> None:
        # The count is written six times: in the menu label, in
        # `mReturnState = N`, in `count < N`, twice in the price line's
        # Purchase xN (the price times N, then back) and in the request's
        # `count == N`.
        base = PATCHES[10].read_bytes()
        for n in COUNTS:
            other = PATCHES[n].read_bytes()
            self.assertEqual(len(other), len(base), n)
            self.assertEqual(sum(a != b for a, b in zip(base, other)), 0 if n == 10 else 6, n)


@unittest.skipUnless(GAME_PACKAGE.is_file(), "needs LET IT DIE installed (set LID_GAME_UPK)")
class AgainstTheRealPackage(unittest.TestCase):
    """LID_GAME_UPK has to be a STOCK BrgGame.upk."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.game = GAME_PACKAGE.read_bytes()

    def test_the_reader_reads_every_function_of_the_stew_menu(self) -> None:
        from lid_db_manager.upk import package as P
        pkg = P.read(self.game)
        count = 0
        for i, e in enumerate(pkg.exports):
            path = pkg.full_path(i + 1)
            if not path.startswith("BrgUIMenu_SkillExchange.") or path.count(".") != 1:
                continue
            if pkg.object_name(e.class_index) != "Function":
                continue
            lines, reader, mem, disk = read_script(pkg.export_data(i))
            self.assertEqual((lines[-1][4], reader.pos, reader.mem), ("END", disk, mem), path)
            count += 1
        self.assertGreater(count, 60)

    def test_the_tool_makes_the_shipped_patches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(TOOL), "--manager", str(PROJECT_ROOT), "--upk", str(GAME_PACKAGE), "--out", tmp],
                           check=True, capture_output=True)
            for n, path in PATCHES.items():
                self.assertEqual((Path(tmp) / f"x{n}" / PATCH_PATH).read_bytes(), path.read_bytes(), n)

    def test_it_lands_beside_instant_drops_and_the_passives_hook(self) -> None:
        from lid_db_manager.upk import package as P
        from lid_db_manager.upk import packagepatch
        stew = load_mod_folder(MOD).with_settings({"count": "25"})
        mods = [stew, load_mod_folder(PROJECT_ROOT / "mods" / "instant-drops")]
        if FIGHTER_PASSIVES.is_dir():
            mods.append(load_mod_folder(FIGHTER_PASSIVES))
        plan, _ = _wanted_transforms(mods)[TARGET]
        out = P.read(plan.transform_target(TARGET, self.game))

        for o in packagepatch.read(PATCHES[25]).objects:
            e = out.exports[o.export_index]
            self.assertEqual(out.data[e.serial_offset:e.serial_offset + e.serial_size], o.data)
        self.assertEqual(out.data[out.data.find(DROP_DELAY) + len(DROP_DELAY)], 0,
                         "the drop wait was lost")
        if FIGHTER_PASSIVES.is_dir():
            self.assertEqual(out.data.count(b"SKL_FTYPE_\x00"), 1, "the passives hook was lost")


if __name__ == "__main__":
    unittest.main()
