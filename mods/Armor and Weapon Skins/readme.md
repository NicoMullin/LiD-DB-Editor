# Armor and Weapon Skins

**Armor Skins:** every head, body and legs skin is unlocked from the start.
Researched or not, at any level. That is the game's own 661 skins, each look
once.

**Weapon Skins:** a new entry under Armor Skins in the Lab (Chokufunsha). Every
weapon type gets its own skin, picked from the looks of the weapons **held the
same way**. A bat can look like a machete, a katana like a spear, a KAMAS rifle
like a sniper rifle. It keeps its own stats, name and moves.

## Using it

1. Go to the Lab and pick **Armor Skins** or **Weapon Skins**.
2. Weapon Skins has a tab for every weapon type, with the game's own weapon
   icons, along the top. It opens on the type of the weapon in your right hand
   (left if the right is empty). **L1** and **R1** step through the tabs. The
   tab name next to the bar and the button bar at the bottom both name the one
   you are on ("Assault Rifle"). The first tab, **All**, shows every weapon.
3. A tab lists every look that type of weapon can wear, each look once. Choose
   one: it becomes that type's skin at once. Choose it again to take it off. On
   **All**, a look becomes the skin of its own weapon type.
4. Back out of the list. Your fighter shows the new look.

Weapons that are held, aimed and modelled the same way can wear each other's
looks: there are 22 such groups, for example one-handed weapons (bat, machete,
sword, saber, buzzsaw...), two-handed ones (axe, katana, spear, chainsaw...)
and the rifles. Each type keeps its own skin: a sniper look on your assault
rifle leaves your sniper rifle as it was. It shows in either hand. Only your fighter wears skins. Enemies and Haters
carry their weapons as usual.

## What it changes

- **BrgGame.upk** (the Hash Patcher must have the file check off for it):
  - the Lab's skin lists are made from every part in the game, not your research;
  - a **Weapon Skins** menu entry under Armor Skins, with a tab bar of weapon
    types in place of the game's own tabs in that list;
  - a weapon skin is saved under its weapon type's name (`LID_WSKN_PTARMTP_25`
    for assault rifles) in the game's own skin list, next to the armor skins;
  - your fighter's hands draw that skin, in the Lab preview and in the game.
- **masters.db** (`master_text`):
  - the "Weapon Skins" menu text (`SHOP.TXT_WSKN`);
  - the tabs' texts (`SHOP.TXT_WSKN_N`, `_T`, `_P`, `_F`, `_I_`): the game's
    own weapon type names in every language, and which looks fit each type,
    worked out from the game's own data: the same hold, hand and aim
    animations, and the model attached to the same places;
  - each weapon's skin slot, its type (`SHOP.TXT_WSKN_G_`);
  - the weapons that are the same look as another and so are left out of the
    lists (`SHOP.TXT_WSKN_X`).

## Good to know

- The lists are long: 661 armor skins, and 275 weapon looks in 54 types. Many weapons are the same model at another grade or
  rarity ("Beam Katana 1" to "4", "Jackal Sword" and "Jackal Sword R"); each
  look is listed once, under the first of them. The game already offers each
  armor look once: the other grades of a piece are never a skin. A skin you
  picked before 0.4.1 from one of the others still shows.
- One console sniper rifle has no name on PC, so its look is a blank line in
  the list. With the Crossover pack on, it is named DUKE-WoT Sniper Rifle04.
- Weapons added by other mods (the Crossover pack's) are in ALL, and share a
  look only with their own kind.
- Turning the mod off: skins you wear stay in your save. Armor skins should
  still show (the game draws any armor skin it finds); weapon skins stop
  showing, because only this mod draws them. To clear a weapon skin, take it
  off in the menu before turning the mod off.
- Skins are saved with your save like the game's own armor skins.
- The manager's save editor knows armor skins need no research with this mod
  on, so lowering a research line there leaves your worn skins alone.

## Credit

By KSFA.
