"""Build the Unbreakable Gear mod's change to BrgGame.upk (.PackagePatch).

A maintenance tool, not something a player runs. It writes

    mods/Unbreakable Gear/tfc/Game/BrgGame/CookedPCConsole/BrgGame.upk.PackagePatch

How gear wears down (all UnrealScript, BrgCommonPawn_CustomChara, BrgGame.upk 1.93):

Every durability loss is behind one of four yes/no checks, and nothing wears
down when the check says no:

- IsWeaponDurabilityDown            hits with a weapon, and blocking with one
- IsWeaponShotDurabilityDown        shots (Red Napalm, Bobsled and claw included)
- IsWeaponDurabilityDownBySkillMove rage and skill moves
- IsArmorDurabilityDown             armor, from the damage you take

Each one has the developers' own off switch near its start:

    if (mPawn.mDurabilityDownDisable == true) return false;

The game only sets that flag for one debug enemy. The class is shared by your
fighter and every Hater, so the switch cannot simply be flipped: Haters' armor
would stop breaking off too.

The change: each switch statement jumps to new code at the end of the function:

    if (CheckNeoBuffAttribute()) return false;          // you: no wear
    if (mPawn.mDurabilityDownDisable == true) return false;   // the stock check

CheckNeoBuffAttribute() is the game's own "is this the player?" test
(`return BrgPawn_CustomCharaPlayer(mPawn) != none`). Everyone else goes through
the stock check exactly as before.

Every function is checked against the sizes it was written for and the changed
statement against its text, and the patch is applied to a copy of the package
to prove it lands where its export entry says. Reads the stock BrgGame.upk only:

    py -3 tools/build_unbreakable_gear.py --upk PATH/TO/stock/BrgGame.upk
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
from upkpatch import HEADER, Kit          # noqa: E402

PATCH_PATH = (REPO / "mods" / "Unbreakable Gear" / "tfc" / "Game" / "BrgGame" / "CookedPCConsole"
              / "BrgGame.upk.PackagePatch")
CLASS = "BrgCommonPawn_CustomChara"
FLAG = "jumpifnot {nxt} (N242(I:BrgCommonPawn_CustomChara.mPawn.{{skip=0xa,BrgPawn_BaseNative.mDurabilityDownDisable"

# function: (memory size, disk size) of its script on stock 1.93, then the
# memory offsets of the flag check, its "return false", and the statement after
GATES = {
    "IsWeaponDurabilityDown": ((770, 582), 0x97, 0xBC, 0xBE),
    "IsWeaponShotDurabilityDown": ((106, 78), 0x12, 0x37, 0x39),
    "IsWeaponDurabilityDownBySkillMove": ((171, 127), 0x12, 0x37, 0x39),
    "IsArmorDurabilityDown": ((124, 88), 0x12, 0x37, 0x39),
}

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--upk", required=True, type=Path, help="the game's stock BrgGame.upk")
parser.add_argument("--out", type=Path, default=PATCH_PATH)
parser.add_argument("--listing", type=Path, help="also write the changed code, disassembled, here")
args = parser.parse_args()

kit = Kit(REPO, args.upk)
is_player = kit.virtual_call("CheckNeoBuffAttribute")

functions = []
for name, (sizes, at, ret, nxt) in GATES.items():
    path = f"{CLASS}.{name}"
    data = kit.pkg.export_data(kit.ref_of(path) - 1)
    mem, disk = struct.unpack_from("<ii", data, HEADER - 8)
    if (mem, disk) != sizes:
        sys.exit(f"{path} is not the one this was written for: {mem}/{disk} bytes, "
                 f"not {sizes[0]}/{sizes[1]}. Is this the stock BrgGame.upk of game 1.93?")
    statements = len(kit.Dis(data[HEADER:HEADER + disk], kit.names, kit.objs).run())
    fn = kit.fn(path, (statements, mem, disk))
    fn.stmt(ret, "return false")
    flag_check = fn.stmt_bytes(at, FLAG.format(nxt=hex(nxt)))
    fn.divert(at, "jumpifnot", kit.asm()
              .jumpifnot("stock", is_player).jump(ret)
              .label("stock").code(flag_check).jump(ret))
    functions.append(fn)

kit.write_patch(functions, args.out)
if args.listing:
    args.listing.write_text(kit.listing(functions), encoding="utf-8")
