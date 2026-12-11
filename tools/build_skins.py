"""Build the Armor and Weapon Skins mod's change to BrgGame.upk (.PackagePatch).

A maintenance tool, not something a player runs. It writes

    mods/Armor and Weapon Skins/tfc/Game/BrgGame/CookedPCConsole/BrgGame.upk.PackagePatch

How the game's Armor Skins work (all UnrealScript, BrgGame.upk 1.92):

- The Lab's top menu (BrgUIMenu_PartShop.SetupTopMenu) has an "Armor Skins"
  entry at mTopMenuArmorSkinIndex. Picking it goes to state 18 of TickASync,
  which fills the list with AddArmorSkinItemsSelectPanel: every research entry
  that CanDisplayArmorSkinItem allows (level +4, master_part.skin 1, head/body/
  legs). The parts listed are kept in mArmorSkinParts.
- State 19: confirming entry N takes mArmorSkinParts[N]. If it is already worn,
  ClearArmorSkin(part.mType); otherwise SetArmorSkin(part.mType, part.Mid).
  The skin list in BrgUserData takes any slot name: SetArmorSkin finds an entry
  by that text or adds one, and the offline server stores it as it is.
- Drawing: RefreshEquipPartMesh (BrgCommonPawn_CustomChara for the fighter,
  BrgUIActor_Chara_Base for the menus' preview) goes through the five slots,
  and for head (0), body (3) and legs (4) asks GetArmorSkinPart(slot, part);
  when one is set its models are drawn instead. Arms (1, 2) get -1.

The change:

1. The Skin lists come from every part in masters.db (GetPartList), not from
   your research: the armor list is every part CheckArmorSkinTarget allows at
   level 5 (master_part.skin 1, head/body/legs: the game's own 661, one per look), the
   weapon list every PT_ARM_WP part with a model, each look once: the weapons
   the SQL lists in SHOP.TXT_WSKN_X (the same models as another) are left out.
2. A "Weapon Skins" entry is added under "Armor Skins" (text SHOP.TXT_WSKN, which
   the mod's SQL adds to master_text), going to the same states.
3. A weapon skin is worn under a weapon type's name ("LID_WSKN_PTARMTP_25"):
   the type of the tab it was picked on, or on ALL the look's own type. Every
   type keeps its own skin; its tab offers the looks of its look group (the
   mod's SQL puts weapons held, aimed and modelled the same way in one group, 22
   of them). A held weapon finds its slot as SHOP.TXT_WSKN_G_<family>, in either
   hand. A weapon the SQL did not see (another mod's) uses its family's name,
   the first 12 letters of its id.
4. Both RefreshEquipPartMesh functions ask for that skin for the two hands.
   Only your fighter and its previews draw skins; enemies are not affected.
5. GetArmorSkinCount answers 1, so the menu entry is never greyed out, and the
   Skin menu's "new" marks are left alone (they index your research list).
6. Weapon type tabs in Weapon Skins: ALL and the 54 weapon types, each listing
   the looks of its group. The list opens on the type in your hand; L1/R1 step
   the tabs and rebuild the list. Render draws the tab bar the way the game
   draws its own (which is cut to ALL in that list) with the game's weapon type
   icons; SetButtonGuide names the tab in the button bar ("L1 R1 Assault
   Rifle"). Names, icons ids and family lists are master_text rows the mod's
   SQL writes (SHOP.TXT_WSKN_*).

Every function is checked against the sizes it was written for and every changed
statement against its text, and the patch is applied to a copy of the package to
prove it lands where its export entry says. Reads the stock BrgGame.upk only:

    py -3 tools/build_skins.py --upk PATH/TO/stock/BrgGame.upk
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
from upkpatch import Kit, cstr, intb, u16          # noqa: E402

PATCH_PATH = (REPO / "mods" / "Armor and Weapon Skins" / "tfc" / "Game" / "BrgGame" / "CookedPCConsole"
              / "BrgGame.upk.PackagePatch")
WEAPON_TEXT = "SHOP.TXT_WSKN"          # as long as SHOP.TXT_SKIN, so no skip changes
FAMILY_LEN = 12                         # "PT_ARM_WP031"

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--upk", required=True, type=Path, help="the game's stock BrgGame.upk")
parser.add_argument("--out", type=Path, default=PATCH_PATH)
parser.add_argument("--listing", type=Path, help="also write the changed code, disassembled, here")
args = parser.parse_args()

kit = Kit(REPO, args.upk)
ref = kit.ref_of
o = lambda r: struct.pack("<i", r)                  # noqa: E731
L = lambda path: b"\x00" + o(ref(path))             # noqa: E731  local variable
I = lambda path: b"\x01" + o(ref(path))             # noqa: E731  instance variable
END_PARMS = b"\x16"
INT_ZERO, INT_ONE = b"\x25", b"\x26"


def native(index: int, *params: bytes) -> bytes:
    return bytes([index]) + b"".join(params) + END_PARMS


def let(lhs: bytes, rhs: bytes) -> bytes:
    return b"\x0f" + lhs + rhs


def element(index: bytes, array: bytes) -> bytes:
    return b"\x10" + index + array


def length(array: bytes) -> bytes:
    return b"\x36" + array


def remove(array: bytes, index: bytes, count: bytes) -> bytes:
    return b"\x40" + array + index + count + END_PARMS


def member(struct_path: str, name: str, of: bytes, write: bool = False) -> bytes:
    return (b"\x35" + o(ref(f"{struct_path}.{name}")) + o(ref(struct_path))
            + b"\x00" + (b"\x01" if write else b"\x00") + of)


def context(obj: bytes, call: bytes, return_value: int = 0) -> bytes:
    """obj.call - the skip is the call's length in memory."""
    return b"\x19" + obj + u16(kit.mem_len(call)) + o(return_value) + b"\x00" + call


def virtual(name: str, *params: bytes) -> bytes:
    return b"\x1b" + struct.pack("<ii", kit.name_index(name), 0) + b"".join(params) + END_PARMS


def logical(index: int, a: bytes, b: bytes) -> bytes:
    """&& (130) or || (132): the second operand is skipped over when it can be."""
    return bytes([index]) + a + b"\x18" + u16(kit.mem_len(b) + 1) + b + END_PARMS


LT, GT, GE, EQ, NE, ADD, SUB, BIT_AND = 0x96, 0x97, 0x99, 0x9A, 0x9B, 0x92, 0x93, 0x9C
STR_EQ, LEFT, CONCAT, INSTR = 0x7A, 0x80, 0x70, 0x7E
AND, OR = 0x82, 0x84
EMPTY = b"\x4a"                                     # an optional parameter left out
DBPART = "BrgGameBase.BrgNetworkDeclStruct.BrgDbPart"


def family_of(part: bytes) -> bytes:
    """Left(part.Mid, 12)"""
    return native(LEFT, member(DBPART, "Mid", part), intb(FAMILY_LEN))


def int_const(value: int) -> bytes:
    return b"\x1d" + struct.pack("<i", value)


def to_string(value: bytes) -> bytes:
    """string(int)"""
    return b"\x38\x53" + value


def to_int(text: bytes) -> bytes:
    """int(string)"""
    return b"\x38\x4a" + text


def localize(text_id: bytes) -> bytes:
    """Class'BrgUIManager'.static.GetLocalizeTextST(text_id) - master_text in the player's language."""
    call = virtual("GetLocalizeTextST", text_id, *[EMPTY] * 6)
    return (b"\x12\x20" + o(ref("BrgUIManager")) + u16(kit.mem_len(call))
            + o(ref("BrgGameBase.BrgUIManagerBase.GetLocalizeTextST.ReturnValue")) + b"\x00" + call)


def float_const(value: float) -> bytes:
    return b"\x1e" + struct.pack("<f", value)


def byte_const(value: int) -> bytes:
    return b"\x24" + bytes([value])


def static_element(index: bytes, array: bytes) -> bytes:
    """array[index] for a fixed-size array"""
    return b"\x1a" + index + array


def prop_of(obj: bytes, path: str) -> bytes:
    """obj.property"""
    return context(obj, I(path), ref(path))


def call_on(obj: bytes, name: str, *params: bytes, returns: str | None = None) -> bytes:
    """obj.name(params)"""
    return context(obj, virtual(name, *params), ref(returns) if returns else 0)


# Which weapons share a look, and the Weapon Skins list's weapon type tabs. The
# mod's SQL writes, in every language:
#   SHOP.TXT_WSKN_N    how many weapon types have skins (54 in 1.92)
#   SHOP.TXT_WSKN_T0   "ALL";  SHOP.TXT_WSKN_T<n>  the name of type n (in type id order)
#   SHOP.TXT_WSKN_P<n> type n's id, "PTARMTP_31", for its icon
#   SHOP.TXT_WSKN_F<n> the families whose looks fit type n: every family of its
#                      look group, "PT_ARM_WP025,PT_ARM_WP031"
#   SHOP.TXT_WSKN_I_<type id>  n, to open on the type of the weapon in your hand
#   SHOP.TXT_WSKN_G_<family>   the family's skin slot: its type, "LID_WSKN_PTARMTP_25"
#                      (each type keeps its own skin; its tab offers its group's looks)
# The tab shown is kept in mResearchMenuSelectIndex_Prev: the Research list only
# uses it to compare two frames in a row (state 9 sets it before reading it).
# Opening Weapon Skins sets it to -1, and the list's first frame picks the type of
# the weapon in your right hand (left if none, else ALL).
WEAPON_TYPE = I("BrgUIMenu_PartShop.mResearchMenuSelectIndex_Prev")
TYPE_COUNT = to_int(localize(cstr("SHOP.TXT_WSKN_N")))
TYPE_NAME = localize(native(CONCAT, cstr("SHOP.TXT_WSKN_T"), to_string(WEAPON_TYPE)))
TYPE_FAMILIES = localize(native(CONCAT, cstr("SHOP.TXT_WSKN_F"), to_string(WEAPON_TYPE)))
GROUP_PREFIX = "LID_WSKN_"
L1, R1 = 1 << 8, 1 << 9                             # EGamePadInput_L1 / _R1 bits of mEdgeInput
BUTTON_L1, BUTTON_R1 = 4, 8                         # EBrgUIHUD_ButtonDef_L1 / _R1
TABS_SHOWN = 9                                      # the game's widest tab layout
CLAMP, OBJ_NE = 0xFB, 0x77


def look_group(part: bytes) -> bytes:
    """GetLocalizeTextST("SHOP.TXT_WSKN_G_" $ Left(part.Mid, 12))"""
    return localize(native(CONCAT, cstr("SHOP.TXT_WSKN_G_"), family_of(part)))


def in_a_group(key: bytes) -> bytes:
    """Left(key, 9) == "LID_WSKN_" - false for a weapon the SQL did not see (another mod's)"""
    return native(STR_EQ, native(LEFT, key, intb(len(GROUP_PREFIX))), cstr(GROUP_PREFIX))


def replace_once(data: bytes, old: bytes, new: bytes, what: str) -> bytes:
    if data.count(old) != 1:
        sys.exit(f"{what}: found {data.count(old)} time(s), not once")
    return data.replace(old, new)


functions = []
SHOP = "BrgUIMenu_PartShop"
SHOP_TOP_INDEX = I(f"{SHOP}.mTopMenuArmorSkinIndex")
SHOP_SELECTED = I(f"{SHOP}.mTopMenuSelectIndex")
WEAPON_MENU = native(ADD, SHOP_TOP_INDEX, INT_ONE)          # the entry under Armor Skins

# -- 1. SetupTopMenu: a "Weapon Skins" entry under "Armor Skins" ------------------
fn = kit.fn(f"{SHOP}.SetupTopMenu", (24, 886, 610))
add_unit = fn.stmt_bytes(0x26A, f"L:{SHOP}.SetupTopMenu.lUnitArray.add(1)")
icon = fn.stmt_bytes(0x276, f"(L:{SHOP}.SetupTopMenu.lUnitArray[I:{SHOP}.mTopMenuArmorSkinIndex])")
name = fn.stmt_bytes(0x29F, f"(L:{SHOP}.SetupTopMenu.lUnitArray[I:{SHOP}.mTopMenuArmorSkinIndex])")
if "mIcon" not in fn.by_mem[0x276][4] or "'SHOP.TXT_SKIN'" not in fn.by_mem[0x29F][4]:
    sys.exit("SetupTopMenu: not the Armor Skins entry this was written for")
at_index = b"\x10" + SHOP_TOP_INDEX
icon = replace_once(icon, at_index, b"\x10" + WEAPON_MENU, "SetupTopMenu icon index")
name = replace_once(name, at_index, b"\x10" + WEAPON_MENU, "SetupTopMenu name index")
name = replace_once(name, cstr("SHOP.TXT_SKIN"), cstr(WEAPON_TEXT), "SetupTopMenu text")
set_units = fn.stmt_bytes(0x336, "I:BrgUIBase.mUIManager.{skip=0x9,BrgUIManager.mCommonTopMenu2,0}")
fn.divert(0x336, "I:BrgUIBase.mUIManager.{skip=0x9,BrgUIManager.mCommonTopMenu2,0}", kit.asm()
          .code(add_unit).code(icon).code(name).code(set_units).jump(0x373))
fn.stmt(0x373, "return nothing")
functions.append(fn)

# -- 2. TickASync: the new entry opens the skin list; weapons wear by look group --
fn = kit.fn(f"{SHOP}.TickASync", (324, 8689, 6385))
start_skins = fn.stmt_bytes(0x634, "StartWait(0.0f, 18)")
buy_only = fn.stmt_bytes(0x593, f"jumpifnot 0x64b (bool(I:{SHOP}.mBuyOnly))")
fn.stmt(0x5A0, "switch<BrgUIMenu_CommonTop2.GetSelectIndex.ReturnValue,0>(")
fn.stmt(0x6E0, f"I:{SHOP}.mPartShopStamp.")
fn.divert(0x593, f"jumpifnot 0x64b (bool(I:{SHOP}.mBuyOnly))", kit.asm()
          .jumpifnot("not_weapons", native(EQ, SHOP_SELECTED, WEAPON_MENU))
          .code(let(WEAPON_TYPE, int_const(-1)))
          .code(start_skins)
          .jump(0x6E0)
          .label("not_weapons")
          .code(buy_only)
          .jump(0x5A0))

tick_part = L(f"{SHOP}.TickASync.lDbPart")
fn.stmt(0x2067, f"L:{SHOP}.TickASync.lDbPart = I:{SHOP}.mArmorSkinParts[")
find_skin = fn.stmt_bytes(0x2084, "jumpifnot 0x2153 (")
if "FindArmorSkin(" not in fn.by_mem[0x2084][4]:
    sys.exit("TickASync @0x2084: not the FindArmorSkin check")
fn.stmt(0x20D7, "I:BrgUIBase.mUIManager.{skip=0x9,BrgUIManager.mUserData,0}")
if "ClearArmorSkin(" not in fn.by_mem[0x20D7][4] or "SetArmorSkin(" not in fn.by_mem[0x2153][4]:
    sys.exit("TickASync: not the Clear/SetArmorSkin pair this was written for")
UI_MANAGER = I("BrgUIBase.mUIManager")
USER_DATA = prop_of(UI_MANAGER, "BrgUIManager.mUserData")
# A weapon skin is worn under a weapon TYPE's name, "LID_WSKN_PTARMTP_25": the
# type of the tab it was picked on, or on ALL the look's own type (SHOP.TXT_WSKN_G_
# <family>). So every type keeps its own skin, chosen from its group's looks.
# Picking the look that type already wears takes it off: GetArmorSkin(slot, out)
# for that slot alone - the game's FindArmorSkin(ptid) would find the same look
# worn by another type. The out string is lDbPart.mName (a copy; nothing after
# the pick reads it). An entry 0.1.0/0.2.0 saved under the family's name is
# cleared first. A weapon the SQL did not see (another mod's) keeps the game's
# check, under its family's name.
tick_type = member(DBPART, "mType", tick_part)
tick_slot = member(DBPART, "mType", tick_part, write=True)
tick_out = member(DBPART, "mName", tick_part, write=True)
tab_slot = native(CONCAT, cstr(GROUP_PREFIX),
                  localize(native(CONCAT, cstr("SHOP.TXT_WSKN_P"), to_string(WEAPON_TYPE))))
fn.divert(0x2084, "jumpifnot 0x2153 (", kit.asm()
          .jumpifnot("armor", native(STR_EQ, tick_type, cstr("PTTP_ARM")))
          .jumpifnot("all_tab", native(GT, WEAPON_TYPE, INT_ZERO))
          .code(let(tick_slot, tab_slot))
          .jump("type_slot")
          .label("all_tab")
          .code(let(tick_slot, look_group(tick_part)))
          .jumpifnot("own_family", in_a_group(tick_type))
          .label("type_slot")
          .code(call_on(USER_DATA, "ClearArmorSkin", family_of(tick_part),
                        returns="BrgUserData.ClearArmorSkin.ReturnValue"))
          .code(let(tick_out, cstr("")))
          .code(call_on(USER_DATA, "GetArmorSkin", tick_type, tick_out,
                        returns="BrgUserData.GetArmorSkin.ReturnValue"))
          .jumpifnot(0x2153, native(STR_EQ, member(DBPART, "mName", tick_part), member(DBPART, "Mid", tick_part)))
          .jump(0x20D7)
          .label("own_family")
          .code(let(tick_slot, family_of(tick_part)))
          .label("armor")
          .code(find_skin)
          .jump(0x20D7))

# State 19 (the list): in Weapon Skins, its first frame opens the tab of the weapon
# in your hand, and L1/R1 step the tabs. Each rebuilds the list the way state 18
# builds it - not by going back to state 18, which would take a new "skins
# before" snapshot and lose a skin changed before the step. The game's own tabs
# are cut to ALL, so its L1/R1 do nothing (they step only with 2 or more).
ITEM_SELECT = "I:BrgUIMenu_ShopBase.mItemSelect."
clear_list = fn.stmt_bytes(0x1C90, ITEM_SELECT + "{skip=0xa,None,0}Clear()")
sort_set = fn.stmt_bytes(0x1CAF, ITEM_SELECT + "{skip=0xc,None,0}ChangeSelectUnitSortTypeSet(3b)")
fill = fn.stmt_bytes(0x1CD0, f"F:{SHOP}.AddArmorSkinItemsSelectPanel()")
refresh = fn.stmt_bytes(0x1CDA, ITEM_SELECT + "{skip=0xb,None,0}RefreshUnits(")
list_type = fn.stmt_bytes(0x1CFA, ITEM_SELECT + "{skip=0xc,None,0}SetItemSelectType(5b)")
guide = fn.stmt_bytes(0x1DCE, "SetButtonGuide(1b)")
shown = fn.stmt_bytes(0x1E0F, ITEM_SELECT + "{skip=0xc,None,0}AllSetVisibleSelectUnit(true, ")
selectable = fn.stmt_bytes(0x1E30, ITEM_SELECT + "{skip=0xc,None,0}SetEnableSelect(true, ")
new_marks = fn.stmt_bytes(0x1E8E, "CheckNewMark(2)")
cancel = fn.stmt_bytes(0x1E9A, "jumpifnot 0x1fee (N155(N156(")
fn.stmt(0x21EE, "return nothing")
CANCEL_BIT = b"\x2c\x20\x16\x25\x16"                # ..., 32), 0)
if not cancel.endswith(CANCEL_BIT):
    sys.exit("TickASync @0x1E9A: not the cancel button check")


def pressed(bit: int) -> bytes:
    """(mUIManager.mEdgeInput & bit) != 0"""
    return cancel[3:-len(CANCEL_BIT)] + int_const(bit) + b"\x16\x25\x16"


page_sound = call_on(UI_MANAGER, "AddPlaySoundCue", I("BrgUIMenu_ShopBase.mPageSC"), EMPTY)
ITEM_SELECT_OBJ = I("BrgUIMenu_ShopBase.mItemSelect")
first_tab = let(prop_of(ITEM_SELECT_OBJ, "BrgUIMenuPart_ItemSelect.mDispItem"), byte_const(0))
only_all = call_on(ITEM_SELECT_OBJ, "AllOnlyDispItemTab")

# mUIManager.mPlayerCommonPawn.mEquipPartInfo[slot].mDbPsPartAutoInfo.mDbPartArm.mSubtype,
# the struct chain copied from BrgCommonPawn_CustomChara.RefreshEquipPartMesh
mesh = kit.fn("BrgCommonPawn_CustomChara.RefreshEquipPartMesh", (398, 10887, 7671))
subtype_ref = o(ref("BrgGameBase.BrgNetworkDeclStruct.BrgDbPartArm.mSubtype"))
chain = next(bytes(mesh.code[d:d + dl]) for d, m, dl, ml, t in mesh.lines if ".mSubtype" in t and "mDbPartArm" in t)
chain = chain[chain.index(b"\x35" + subtype_ref):]
chain = chain[:3 * 11]                                     # three struct member steps
equip = o(ref("BrgCommonPawn_CustomCharaNative.mEquipPartInfo"))
if chain.count(b"\x35") != 3 or not mesh.code.find(chain + b"\x1a") >= 0:
    sys.exit("RefreshEquipPartMesh: the mEquipPartInfo[...].mDbPartArm.mSubtype chain is not as expected")
player = prop_of(UI_MANAGER, "BrgUIManager.mPlayerCommonPawn")


def held_type(slot: int) -> bytes:
    """int(GetLocalizeTextST("SHOP.TXT_WSKN_I_" $ <the subtype of the weapon in that hand>))"""
    subtype = chain + static_element(intb(slot), prop_of(player, "BrgCommonPawn_CustomCharaNative.mEquipPartInfo"))
    return to_int(localize(native(CONCAT, cstr("SHOP.TXT_WSKN_I_"), subtype)))


fn.divert(0x1E8E, "CheckNewMark(2)", kit.asm()
          .code(new_marks)
          .jumpifnot("as_before", native(EQ, SHOP_SELECTED, WEAPON_MENU))
          .jumpifnot("not_first", native(LT, WEAPON_TYPE, INT_ZERO))
          .code(let(WEAPON_TYPE, held_type(1)))                # right hand
          .jumpifnot("rebuild", native(EQ, WEAPON_TYPE, INT_ZERO))
          .code(let(WEAPON_TYPE, held_type(2)))                # left hand, else 0 = ALL
          .jump("rebuild")
          .label("not_first")
          .jumpifnot("not_back", pressed(L1))
          .code(let(WEAPON_TYPE, native(SUB, WEAPON_TYPE, INT_ONE)))
          .jumpifnot("stepped", native(LT, WEAPON_TYPE, INT_ZERO))
          .code(let(WEAPON_TYPE, TYPE_COUNT))
          .jump("stepped")
          .label("not_back")
          .jumpifnot("as_before", pressed(R1))
          .code(let(WEAPON_TYPE, native(ADD, WEAPON_TYPE, INT_ONE)))
          .jumpifnot("stepped", native(GT, WEAPON_TYPE, TYPE_COUNT))
          .code(let(WEAPON_TYPE, INT_ZERO))
          .label("stepped")
          .code(page_sound)
          .label("rebuild")
          .code(clear_list).code(sort_set).code(fill).code(first_tab).code(refresh).code(list_type)
          .code(only_all).code(shown).code(selectable).code(guide)
          .jump(0x21EE)
          .label("as_before")
          .jump(0x1E9A))
functions.append(fn)

# -- 3. AddArmorSkinItemsSelectPanel: every part, not your research ---------------
F = f"{SHOP}.AddArmorSkinItemsSelectPanel"
fn = kit.fn(F, (22, 685, 449))
clear = fn.stmt_bytes(0x0, f"I:{SHOP}.mArmorSkinParts.remove(0,len(")
add_unit = fn.stmt_bytes(0x106, f"L:{F}.lIndex = I:BrgUIMenu_ShopBase.mItemSelect.")
enable = fn.stmt_bytes(0x25C, "I:BrgUIMenu_ShopBase.mItemSelect.{skip=0x15,None,0}SetUnitDisableSelect(")
get_part = fn.stmt_bytes(0xC0, "I:BrgUIBase.mUIManager.{skip=0x9,BrgUIManager.mDatabase,0}")
get_part_call = get_part.index(b"\x1b" + struct.pack("<ii", kit.name_index("GetPart"), 0))
database = get_part[1:get_part_call - 2 - 4 - 1]     # mUIManager.mDatabase
check_ref = ref("BrgDatabase.CheckArmorSkinTarget.ReturnValue")

parts = I(f"{SHOP}.mArmorSkinParts")
i, part, index, level = L(f"{F}.I"), L(f"{F}.lDbPart"), L(f"{F}.lIndex"), L(f"{F}.lPtLv")
armor_ok = context(database, virtual("CheckArmorSkinTarget", member(DBPART, "Mid", part), intb(5)), check_ref)
weapon_id = native(STR_EQ, native(LEFT, member(DBPART, "Mid", part), intb(9)), cstr("PT_ARM_WP"))
weapon_model = native(GT, length(member(DBPART, "mAssets", part)), INT_ZERO)
# Many weapons are the same model at another grade or rarity ("Beam Katana 1"
# to "4", "Jackal Sword" and "Jackal Sword R"): 381 weapons, 275 looks. The
# mod's SQL lists every one but the first of each look in SHOP.TXT_WSKN_X,
# comma-separated with a comma at each end, so ",<id>," cannot match inside a
# longer id another mod adds. Those are left out of the list; a weapon the SQL
# never saw is not in it, so it stays.
one_of_a_look = native(EQ, native(INSTR, localize(cstr("SHOP.TXT_WSKN_X")),
                                  native(CONCAT, native(CONCAT, cstr(","), member(DBPART, "Mid", part)),
                                         cstr(",")),
                                  EMPTY, EMPTY, EMPTY),
                       int_const(-1))

fn.divert(0x0, f"I:{SHOP}.mArmorSkinParts.remove(0,len(", kit.asm()
          .code(clear)
          .code(context(database, virtual("GetPartList", parts)))
          .code(let(i, native(SUB, length(parts), INT_ONE)))
          # keep only what this list shows, walking back so removing is safe
          .label("filter")
          .jumpifnot("show", native(GE, i, INT_ZERO))
          .code(let(part, element(i, parts)))
          .jumpifnot("weapons", native(EQ, SHOP_SELECTED, SHOP_TOP_INDEX))
          .jumpifnot("drop", armor_ok)
          .jump("next")
          .label("weapons")
          .jumpifnot("drop", weapon_id)
          .jumpifnot("drop", weapon_model)
          .jumpifnot("drop", one_of_a_look)
          # the type tab: ALL (0) keeps every weapon, type n only its families
          .jumpifnot("next", native(GT, WEAPON_TYPE, INT_ZERO))
          .jumpifnot("drop", native(NE, native(INSTR, TYPE_FAMILIES, family_of(part), EMPTY, EMPTY, EMPTY),
                                    int_const(-1)))
          .jump("next")
          .label("drop")
          .code(remove(parts, i, INT_ONE))
          .label("next")
          .code(let(i, native(SUB, i, INT_ONE)))
          .jump("filter")
          # one unit per part, in the same order, so unit N is mArmorSkinParts[N]
          .label("show")
          .code(let(level, INT_ONE))
          .code(let(i, INT_ZERO))
          .label("unit")
          .jumpifnot("done", native(LT, i, length(parts)))
          .code(let(part, element(i, parts)))
          .code(add_unit)
          .jumpifnot("shown", native(LT, index, INT_ZERO))
          .code(remove(parts, i, INT_ONE))
          .jump("unit")
          .label("shown")
          .code(enable)
          .code(let(i, native(ADD, i, INT_ONE)))
          .jump("unit")
          .label("done")
          .code(b"\x04\x0b"))
functions.append(fn)

# -- 4. GetArmorSkinCount: there is always something to show ----------------------
fn = kit.fn(f"{SHOP}.GetArmorSkinCount", (10, 128, 84))
fn.divert(0x16, "jumpifnot 0x6b (N150(", kit.asm().code(b"\x04" + INT_ONE))
functions.append(fn)

# -- 5. CheckNewMark: leave the research list's marks alone in the Skin lists -----
fn = kit.fn(f"{SHOP}.CheckNewMark", (14, 430, 290))
fn.stmt(0x1A8, "jump 0x1ab")
fn.divert(0x10D, f"jumpifnot 0x1a8 (N154(I:{SHOP}.mTopMenuArmorSkinIndex, ", kit.asm().jump(0x1AB))
functions.append(fn)


# -- 6. Both RefreshEquipPartMesh: a skin for the hands too ------------------------
def hands(cls: str, sizes: tuple, head_at: int, default_at: int, after: int) -> None:
    path = f"{cls}.RefreshEquipPartMesh"
    fn = kit.fn(path, sizes)
    head = fn.stmt_bytes(head_at, f"L:{path}.lArmorSkinIndex = cast<BrgGameInfo>(")
    if "GetArmorSkinPart('PTTP_HEAD', " not in fn.by_mem[head_at][4]:
        sys.exit(f"{path} @{head_at:#x}: not the head skin lookup")
    none = fn.stmt_bytes(default_at, f"L:{path}.lArmorSkinIndex = -1")
    fn.stmt(after, f"jumpifnot ")
    part = L(f"{path}.lDbPart")
    # The lookup's own context skip covers its call, which the new argument changes.
    call_name = struct.pack("<ii", kit.name_index("GetArmorSkinPart"), 0)
    call_at = head.index(b"\x1b" + call_name)
    skip_at = call_at - 1 - 4 - 2
    if struct.unpack_from("<H", head, skip_at)[0] != kit.mem_len(head[call_at:]):
        sys.exit(f"{path}: the lookup's context is not laid out as expected")
    def lookup(slot_name: bytes) -> bytes:
        call = replace_once(head[call_at:], cstr("PTTP_HEAD"), slot_name, f"{path} slot name")
        return head[:skip_at] + u16(kit.mem_len(call)) + head[skip_at + 2:call_at] + call

    slot = L(f"{path}.I")
    fn.divert(default_at, f"L:{path}.lArmorSkinIndex = -1", kit.asm()
              .jumpifnot("not_hands", logical(OR, native(EQ, slot, INT_ONE), native(EQ, slot, intb(2))))
              .jumpifnot("by_family", in_a_group(look_group(part)))
              .code(lookup(look_group(part)))
              .jump(after)
              .label("by_family")                 # a weapon another mod added
              .code(lookup(family_of(part)))
              .jump(after)
              .label("not_hands")
              .code(none)
              .jump(after))
    functions.append(fn)


hands("BrgCommonPawn_CustomChara", (398, 10887, 7671), 0x68B, 0x833, 0x845)
hands("BrgUIActor_Chara_Base", (324, 8457, 5853), 0x518, 0x6C0, 0x6D2)

# -- 7. SetButtonGuide: the tabs' L1/R1 entry names the type, "L1 R1 Assault Rifle" -
F = f"{SHOP}.SetButtonGuide"
fn = kit.fn(F, (48, 1829, 1297))
GUIDE_UNIT = "BrgUIMenuPart_ButtonGuide.BrgUIButtonGuideUnitBaseInfo"
show = fn.stmt_bytes(0x6E5, "I:BrgUIBase.mUIManager.{skip=0x9,BrgUIManager.mMenuButtonGuide,0}")
if "SetButtonInfo(" not in fn.by_mem[0x6E5][4]:
    sys.exit("SetButtonGuide @0x6E5: not SetButtonInfo")
# guide 1 adds Choose, Select, Back, L1 "", R1 "Tab", Sort: the fifth is the tabs'
for at, icon in ((0x3C7, "11b"), (0x456, "19b"), (0x4E5, "20b"), (0x572, "4b"), (0x5C6, "5b"), (0x652, "8b")):
    if not fn.by_mem[at][4].endswith(f".mIcon[0,1] = {icon}"):
        sys.exit(f"SetButtonGuide @{at:#x}: not the button this was written for")
if "'MENU_GLOBAL.TXT_TAB'" not in fn.by_mem[0x5E5][4]:
    sys.exit("SetButtonGuide @0x5E5: not the Tab entry")
fn.stmt(0x722, "return nothing")
guide_type = b"\x38\x3a" + L(f"{F}.inGuideType")     # int(byte)
tab_entry = element(intb(4), L(f"{F}.lButtonInfoArray"))
fn.divert(0x6E5, "I:BrgUIBase.mUIManager.{skip=0x9,BrgUIManager.mMenuButtonGuide,0}", kit.asm()
          .jumpifnot("show", logical(AND, native(EQ, guide_type, INT_ONE), native(EQ, SHOP_SELECTED, WEAPON_MENU)))
          .jumpifnot("show", native(GE, WEAPON_TYPE, INT_ZERO))
          .code(let(member(GUIDE_UNIT, "mName", tab_entry, write=True), TYPE_NAME))
          .label("show")
          .code(show)
          .jump(0x722))
functions.append(fn)

# -- 8. Render: Weapon Skins' tab bar, drawn as the game draws its own --------------
# The game's tab bar (UBrgUIMenuPart_ItemSelect::DispItemTabDraw, native) draws,
# for N tabs, N + 2 background pieces (mDispTypeBaseImage[0..N], the last from
# [10]) on the guides of its N-tab layout, the L1 and R1 buttons on the two ends,
# and each tab's icon on the guides between, the chosen one in the select colour.
# Here: its 9-tab layout (mDispTypeIconPosGuideOdd11), a window of 9 of the 55
# tabs around the chosen one, and the game's own weapon type icons
# (mOnMemoryResource.GetPtArmTypeIcon, the small ones). ALL keeps the game's All
# icon. Its own bar is hidden while the list draws (an empty tab list draws
# nothing) and set back to ALL alone right after - nothing reads it in between.
fn = kit.fn(f"{SHOP}.Render", (6, 77, 53))
end_check = fn.stmt_bytes(0x0, "jumpifnot 0xf (bool(I:BrgUIMenu_ShopBase.mEnd))")
fn.stmt(0xD, "return nothing")
draw_list = fn.stmt_bytes(0xF, "F:BrgUIMenu_ShopBase.Render(L:BrgUIMenu_PartShop.Render.inHUD)")
fn.stmt(0x22, f"I:{SHOP}.mPartShopStamp.")
HUD = L(f"{SHOP}.Render.inHUD")
J = I(f"{SHOP}.mDispUseRMapIndex")            # loop count; the RMap states set it to 0 before use
IS = "BrgUIMenuPart_ItemSelect"
IWG = "BrgGameBase.BrgHUDBase.BrgUIImageWithGuide"
COLOR = "Core.Object.Color"
# Where the type icon lands: the HUD's status pop-up icon, the only field of this
# struct type the menu can reach. It is filled anew each time a status shows.
# It is a fixed array of TWO: always name element [0]. Passed bare as the out
# parameter, the whole array (64 bytes) is copied into the native's 32-byte
# buffer - a stack overrun that froze and crashed 0.3.0 on opening the list.
scratch = static_element(INT_ZERO, prop_of(prop_of(UI_MANAGER, "BrgUIManager.mPlayerStatus"),
                                           "BrgUIHUD_PlayerStatus.mStatusIconImageWithGuide"))
on_memory = prop_of(UI_MANAGER, "BrgUIManager.mOnMemoryResource")
select_color = prop_of(prop_of(UI_MANAGER, "BrgUIManager.mCommonTopMenu2"), "BrgUIMenu_CommonTop2.mUISelectColor")
NONE = b"\x2a"


def item_array(name: str, index: bytes) -> bytes:
    return static_element(index, prop_of(ITEM_SELECT_OBJ, f"{IS}.{name}"))


def guide(index: bytes) -> bytes:
    return item_array("mDispTypeIconPosGuideOdd11", index)


def draw(image: bytes, source: bytes, dest: bytes) -> bytes:
    return virtual("Draw_Image_UseGuide", image, source, dest, float_const(0.0), float_const(0.0), EMPTY, EMPTY)


def color(r: bytes, g: bytes, b: bytes) -> bytes:
    return call_on(HUD, "SetDrawColor", r, g, b, byte_const(255), EMPTY)


def button(which: int) -> bytes:
    return call_on(on_memory, "GetButtonImageS", byte_const(which), EMPTY,
                   returns="BrgGameBase.BrgUIResource_OnMemory.GetButtonImageS.ReturnValue")


WHITE = color(byte_const(255), byte_const(255), byte_const(255))
SELECTED = color(*(member(COLOR, c, select_color) for c in "RGB"))
button_guide = call_on(on_memory, "GetButtonGuideS00",
                       returns="BrgGameBase.BrgUIResource_OnMemory.GetButtonGuideS00.ReturnValue")
tab_list = prop_of(ITEM_SELECT_OBJ, f"{IS}.mDispItemTabList")
# The name the list shows for its tab is mDispTypeString[mDispItem] (drawn in
# mItemSelect.RenderProcess, inside super.Render). mDispItem is always 0 (ALL)
# here, so for the draw it holds the chosen weapon type's name, then goes back to
# what the game set it to (FUN_1414cf030: TUB.TXT_COMMON_ALL).
tab_label = item_array("mDispTypeString", INT_ZERO)
GAME_ALL = localize(cstr("TUB.TXT_COMMON_ALL"))
showing = logical(AND, logical(AND, native(EQ, I("BrgUIMenu_Base.mState"), intb(19)),
                               native(EQ, SHOP_SELECTED, WEAPON_MENU)),
                  native(GE, WEAPON_TYPE, INT_ZERO))
LE = 0x98
first_shown = native(CLAMP, native(SUB, WEAPON_TYPE, intb(TABS_SHOWN // 2)), INT_ZERO,
                     native(SUB, TYPE_COUNT, intb(TABS_SHOWN - 1)))
tab = native(ADD, first_shown, J)                 # the tab drawn in place J
image, image_guide = member(IWG, "mImage", scratch), member(IWG, "mGuide", scratch)

# The list marks an entry as worn when its look is worn in ANY skin slot (native,
# FUN_1414c62f0: FindArmorSkin(ptid) for list type 5) - so on the Assault Rifle
# tab the look your sniper rifle wears lit up too. On a type's tab, for the draw
# only, every OTHER type's slot gets its look id with a "#" in front (the game's
# own SetArmorSkin, same slot, same place in the list), so only this type's look
# matches; right after the draw each one gets its id back. Nothing else runs in
# between. mDispTypeString[0] (see above) holds GetArmorSkin's answer meanwhile.
STR_NE, MID = 0x7B, 0x7F
HIDDEN = "#"


def type_slot(n: bytes) -> bytes:
    """"LID_WSKN_" $ GetLocalizeTextST("SHOP.TXT_WSKN_P" $ n)"""
    return native(CONCAT, cstr(GROUP_PREFIX), localize(native(CONCAT, cstr("SHOP.TXT_WSKN_P"), to_string(n))))


def set_skin(slot: bytes, ptid: bytes) -> bytes:
    return call_on(USER_DATA, "SetArmorSkin", slot, ptid, returns="BrgUserData.SetArmorSkin.ReturnValue")


def other_slots(asm, tag: str, hide: bool):
    """for J = 1..N, J != the tab's type: hide (or bring back) the look worn in type J's slot"""
    found = tab_label
    worn = (native(STR_NE, found, cstr("")) if hide
            else native(STR_EQ, native(LEFT, found, INT_ONE), cstr(HIDDEN)))
    new_id = (native(CONCAT, cstr(HIDDEN), found) if hide
              else native(MID, found, INT_ONE, EMPTY))
    return (asm.code(let(J, INT_ONE))
            .label(tag)
            .jumpifnot(tag + "_done", native(LE, J, TYPE_COUNT))
            .jumpifnot(tag + "_next", native(NE, J, WEAPON_TYPE))
            .code(let(found, cstr("")))
            .code(call_on(USER_DATA, "GetArmorSkin", type_slot(J), found,
                          returns="BrgUserData.GetArmorSkin.ReturnValue"))
            .jumpifnot(tag + "_next", worn)
            .code(set_skin(type_slot(J), new_id))
            .label(tag + "_next")
            .code(let(J, native(ADD, J, INT_ONE)))
            .jump(tag)
            .label(tag + "_done"))


render = (kit.asm()
          .jumpifnot("live", end_check[3:])
          .jump(0xD)
          .label("live")
          .jumpifnot("plain", showing)
          .code(remove(tab_list, INT_ZERO, length(tab_list)))
          .jumpifnot("draw", native(GT, WEAPON_TYPE, INT_ZERO)))
render = other_slots(render, "hide", hide=True)
render = (render
          .label("draw")
          .code(let(tab_label, TYPE_NAME))
          .code(draw_list)
          .jumpifnot("shown", native(GT, WEAPON_TYPE, INT_ZERO)))
render = other_slots(render, "back", hide=False)
fn.divert(0x0, "jumpifnot 0xf (bool(I:BrgUIMenu_ShopBase.mEnd))", render
          .label("shown")
          .code(let(tab_label, GAME_ALL))
          .code(only_all)
          .code(WHITE)
          .code(let(J, INT_ZERO))
          .label("piece")
          .jumpifnot("pieces_done", native(LT, J, intb(TABS_SHOWN + 2)))
          .code(draw(item_array("mDispTypeBaseImage", J), prop_of(ITEM_SELECT_OBJ, f"{IS}.mDispTypeBaseImageSrcGuide"),
                     guide(J)))
          .code(let(J, native(ADD, J, INT_ONE)))
          .jump("piece")
          .label("pieces_done")
          .jumpifnot("no_buttons", logical(AND, native(OBJ_NE, button(BUTTON_L1), NONE),
                                           native(OBJ_NE, button(BUTTON_R1), NONE)))
          .code(draw(button(BUTTON_L1), button_guide, guide(INT_ZERO)))
          .code(draw(button(BUTTON_R1), button_guide, guide(intb(TABS_SHOWN + 1))))
          .label("no_buttons")
          .code(let(J, INT_ZERO))
          .label("tab")
          .jumpifnot("tabs_done", native(LT, J, intb(TABS_SHOWN)))
          .jumpifnot("next_tab", native(LE, tab, TYPE_COUNT))
          .jumpifnot("type_icon", native(EQ, tab, INT_ZERO))
          .code(let(member(IWG, "mImage", scratch, write=True), item_array("mDispTypeIconImage", INT_ZERO)))
          .code(let(member(IWG, "mGuide", scratch, write=True), item_array("mDispTypeIconGuide", INT_ZERO)))
          .jump("icon")
          .label("type_icon")
          .code(let(member(IWG, "mImage", scratch, write=True), NONE))
          .code(call_on(on_memory, "GetPtArmTypeIcon",
                        localize(native(CONCAT, cstr("SHOP.TXT_WSKN_P"), to_string(tab))), scratch, b"\x27",
                        returns="BrgGameBase.BrgUIResource_OnMemory.GetPtArmTypeIcon.ReturnValue"))
          .label("icon")
          .jumpifnot("next_tab", native(OBJ_NE, image, NONE))
          .jumpifnot("not_chosen", native(EQ, tab, WEAPON_TYPE))
          .code(SELECTED)
          .jump("draw_icon")
          .label("not_chosen")
          .code(WHITE)
          .label("draw_icon")
          .code(draw(image, image_guide, guide(native(ADD, J, INT_ONE))))
          .label("next_tab")
          .code(let(J, native(ADD, J, INT_ONE)))
          .jump("tab")
          .label("tabs_done")
          .code(WHITE)
          .jump(0x22)
          .label("plain")
          .code(draw_list)
          .jump(0x22))
functions.append(fn)

kit.write_patch(functions, args.out)
listing = kit.listing(functions)
print(listing)
if args.listing:
    args.listing.write_text(listing, encoding="utf-8")
