Download a zip below, unzip it anywhere **writable** — not Program Files —
and run `LID DB Mod Manager.exe`. There are two:

- `LID-DB-Mod-Manager-…-win64.zip` comes with every mod that needs no plugin.
- `LID-Mod-Manager-No-Mods-…-win64.zip` comes with none. Get the ones you want
  from **Get mods** (the **Mods** tab).

**No Python needed.** Python, Qt and the C++ runtime are all inside the build.

Windows will warn that the publisher is unknown, because the build is unsigned.
Click **More info**, then **Run anyway**. Some antivirus flags PyInstaller
executables for the same reason — the SHA-256 of this zip is at the bottom of
these notes, so you can check the file you got is the one built here.

Keep the whole folder together: the `.exe` needs `_internal\` beside it, and
`mods\` is where your mods live.

### Updating from 0.11.0 or newer

Close the game, then **Help → Check for updates...** and **Update now**. It
downloads this version, checks it against the SHA-256 GitHub lists for it, and
restarts as the new version. Your mods, settings, snapshots and backups stay where they
are, and the folder keeps its name. Then click **Save Mod List** once, so the
mods updated in this release are applied again.

From 0.13.5 on, an update from inside the manager brings the program only. Mods
are updated one at a time, whenever you like, from **Get mods**.

### Updating from 0.10.1 or older

Unzip this release into a folder of its own and close your old copy. On its
first start this one asks whether you are new or updating: click **I'm
updating** and pick your old copy's folder. It brings over your mod list, load
order, settings, the record of what each mod changed, your backups and your own
mods — plus the clean databases older versions carried — so nothing has to be
switched off and on again. Then click **Save Mod List** once. The old folder is
only read; delete it when you are happy. From then on, updates are one click.

### Before you start

Point it at your `masters.db`. It does not have to be untouched: the manager
compares it with a clean copy of the same game build, says which mods it can
already see in there, and offers to take them over. The moment you pick a
database it also keeps a permanent `masters.db.original` copy.

### What's new in Beta V0.14.3

**Changing a mod's settings no longer freezes the window.** With a big mod like
Tengoku Enjoyer ticked, every change could lock the manager up for a second, and
sometimes for more than ten. A click now registers at once, and the mod list on
the left catches up just after you stop clicking. The manager also opens faster
with a mod like that ticked. Thanks to Fed for reporting it, and to ZeroUnder0ne
for finding the cause and sending the first fix.

### What's new in Beta V0.14.2

**Two decal packs on the same numbers are sorted out for you.** Every decal has
a number, its place in the game's decal list, and the game only shows one decal
per number. An earlier version of Kaos' Decals and the Crossover pack both
started at 330, so some decals came out wrong. Kaos' Decals has since changed its
numbers, but any two packs can still do this. When two ticked mods share decal numbers, the mod list
now shows a yellow dot saying which numbers and where the later decals will go.
Saving then moves them to the next free numbers.
Only the number changes. Saves keep decals by name, so nothing you own is
touched. It is the new **Fix decal numbers** box at the bottom of the window, on
by default.

**New in Get mods: Freezer Army.** Send a frozen fighter on an expedition to any
floor you have found, Tengoku and the four NEO routes too. It fights that floor's
own Haters every hour and brings back that floor's spoils.

**Better Dustin5 0.1.5 is in Get mods too.** It fixes a crash when Store All sent
more than your Storage Box had room for, names each item in the Rewards Box, and
can charge Death Metals for a send if you have the Death Metals mod.

### What's new in Beta V0.14.1

**Works with game 1.95.** The game update of 14 December changed BrgGame.upk
again, so every mod that changes it stopped with "the package has 79184 names
but the patch was made against one with 79177", and nothing was applied. All of
them are rebuilt for 1.95. Nothing else in the program changed.

**Coming with the manager:** Quest Limit 0.1.4, Skip Intro 0.1.4, Animation
Speed 0.1.3, Armor and Weapon Skins 0.4.2, Unbreakable Gear 0.1.2, Vending
Machine 0.4.4, Crossover Content 3.79.5 (the same 45 game files refreshed again)
and Colored PlayStation Buttons 1.5.3 (rebuilt on the game's own 1.95 file).
Skip Raid Report 0.1.3 and Instant Drops 1.2.3 needed no change and are marked
for 1.95.

**In Get mods:** Death Metals 0.7.1, Stew Multi Pull 0.7.3, Timers 0.3.6,
Better Dustin5 0.1.3 and Fighter Class Passives 0.2.7.

**Updating from inside the manager?** It brings the program only, so open
**Get mods**, update the mods above (the **Mods** tab has the ones that come
with the manager), then click **Save Mod List**. Mods that only change the
database were not affected by 1.95 and need nothing.

### What's new in Beta V0.14.0

**Works with game 1.94.** The update of 1 December changed BrgGame.upk again,
so the mods that change it stopped with "the package has 12287 imports but the
patch was made against one with 12291", and nothing was applied. The ones that
come with the manager are rebuilt for 1.94: Quest Limit 0.1.3, Skip Intro 0.1.3,
Skip Raid Report 0.1.2, Animation Speed 0.1.2, Vending Machine 0.4.3, Instant
Drops 1.2.2, Crossover Content 3.79.4 and Colored PlayStation Buttons 1.5.2.
Death Metals, Stew Multi Pull, Timers, Better Dustin5 and Fighter Class Passives
have new releases in **Get mods**. Switched on already? Update them, then
**Save Mod List**.

**Saving is much faster.** Every mod that changes BrgGame.upk used to unpack
the whole package, make its change and pack it up again before the next one
could start. Now the package is opened once, every mod's change goes in, and
it is packed once. With fifteen changes to BrgGame.upk, rebuilding it went from
about a minute to about six seconds, and a long list of byte changes from
several minutes to seconds. The game sees exactly the same package as before. The file is
also smaller: mods that change a few bytes no longer leave a spare copy of the
part they changed behind, so a long mod list no longer grows BrgGame.upk to
several hundred MB.

**A save that changes nothing in a game package leaves it alone.** Change a
database mod, or nothing at all, and BrgGame.upk is not rebuilt: the manager
remembers what went into it, and checks the file in the game is still the one
it wrote. A changed setting, a mod update, Steam's **Verify integrity of game
files** or a game update all rebuild it as before.

**The progress window says what is happening.** Each step names what it is
working on - which mod it is measuring or applying, which mod is going into
BrgGame.upk, how big the file being copied is - and a clock counts the time so
far, so a long step never looks frozen.

**New in the download:** Armor and Weapon Skins, Unbreakable Gear and Skip Raid
Report now come with the manager.

**New in Get mods:** **Route Guide** - pick where you want to go on the game's
tower map (F10) and it shows which escalator leads there - and **Tower Layout** -
choose the Tower of Barbs layout every day uses (the Four Forcemen floors every
day, if you like), and change it in the game with F7. With the LiD HUD plugin
(0.13.0), the HUD's layout mode (F8) places both of their lines too.

### What's new in Beta V0.13.7

**Works with game 1.93.** The game update of 16 November changed BrgGame.upk
again, so every mod that changes it stopped with "the package has 79165 names
but the patch was made against one with 79186", and the save was undone. All
of them are rebuilt for 1.93: Quest Limit, Skip Intro, Skip Raid Report,
Animation Speed, Armor and Weapon Skins and Vending Machine here, and Death
Metals, Stew Multi Pull, Timers, Better Dustin5 and Class Passives in Get mods
(get their new releases). Switched on already? The next **Save Mod List**
updates them.

**Vending Machine 0.4.2.** 1.93 puts a new entry in the vending machine's menu,
Dismantle Death 'Roids. Refill ammo and Decals now come after it, and each
entry opens its own screen.

**Crossover Content 3.79.3.** 1.93 changed the same 45 game files again (the
12 Warpig outfit pieces and the 33 No More Heroes decal icons), so the manager
had been leaving them out. They are refreshed for 1.93.

**Colored PlayStation Buttons 1.5.1.** Rebuilt on the game's own 1.93 file,
with only the button artwork swapped for the coloured one.

**Fix: the save editor's bag page could change a save it did not touch.** A
fighter with no weapon picked was written back as "0,0" instead of left empty.

### What's new in Beta V0.13.6

**Fix: Storage Limit's price and slots per purchase did nothing.** Storage
Limit 2.2.0. "Slots per purchase" and "Price per purchase" were parts you had
to tick under the mod in the list, and changing their numbers alone left the
game as it was. Each now has an On/Off switch beside it in Configuration:
**Change slots per purchase** and **Change the price**, Off to begin with. The
number is greyed out until its switch is On. Ticked the old parts already?
They become their switches, On, the first time this version starts.

Already on 0.13.5? Storage Limit 2.2.0 is in **Get mods** too, on the **Mods**
tab.

**Fix: an update could fail to unpack.** When OneDrive or a virus scanner was
still holding files from an earlier try, **Update now** stopped with an error.
It now unpacks into a fresh folder beside the old one, and if even that is not
possible it says which folder to delete. The leftovers are removed the next
time the manager starts.

### What's new in Beta V0.13.5

**Get only the mods you want, and update each one on its own.** Every mod that
needs no plugin now also lives in one place on GitHub, the
[LiD-Mods](https://github.com/NicoMullin/LiD-Mods) repository. **Get mods** has a
new **Mods** tab listing all of them with the version you have and the newest:
**Get** adds one, **Update** brings the newest version of one, and **Update
all** does every one you have. A fixed mod no longer has to wait for a new
manager. Each download is checked against its SHA-256 before anything is
written, and you see what will be written first.

**Two downloads: with every mod, or with none.** Pick the one without mods to
start with an empty list and add only what you want. Updating the manager from
inside it now brings the program only, so it never changes, re-adds or
downgrades a mod you updated or removed.

**Fix: the vending machine and the shops crashed with Refill ammo on.**
Vending Machine 0.4.1. With **Ammo (20% cost)** switched on, the game could
close when you opened or left the vending machine, the weapon, armor and R&D
shop, or any other shop. The ammo refill's change to the shops' code moved one
of the game's own checks away from the cases it reads, and on the frame a shop
opens or closes the game ran past the end of that code. Whether it crashed
depended on timing, which is why it happened to some players and not others.
The **Decals** entry was never affected. Ticked already? The next **Save Mod
List** applies the fix.

### What's new in Beta V0.13.4

**New: put your own music on the radio.** **Mods → Make a radio station...** turns
your own songs into a mod that adds them to the in-game radio, each on a
channel of its own from 600 up, listed under its artist, the way the game's
songs are. With VLC installed, MP3, FLAC, WAV, M4A and anything else VLC plays
is converted as you add it; without it, .ogg files at 44100 Hz stereo go in.
Titles and artists come from the files' tags or names like "Artist - Title"
and can be typed over, and a switch also puts them in the OBS Needle Sounds
shuffle. Each song is built from your own copy of the game's first radio song,
so no game data goes into the mod.

**Plugins from Get mods wait for their mod.** A plugin used to go in switched
on straight away, so it ran in the game even while its mod was unticked. Now
it goes in switched off until you tick its mod and click **Save Mod List**,
and an update to a mod you have unticked keeps its plugin off.

**Death Metals brings the stew plugin with it.** Get mods now puts in
`lid-stewpull.dll` along with Death Metals, so the Death Metal stew works
without the Stew Multi Pull mod. The plugin is switched on and off with Death
Metals.

**The vending machine can take turns again, as online.** The Vending Machine
mod (0.3.0) has a new **Take turns, as online** setting, for the new
**Vending Machine add-on** in Get mods. With it, the seven things the machine
always sold stay every day, 8 goods are picked at random each day, and 8
blueprints each week from Thursday; both numbers are yours to set. With your
own list, you choose what is sold every day, what takes turns each day, and
what each week. Without the add-on the mod is as before: everything on sale
every day.

**Refill ammo and change decals at the vending machine.** Vending Machine 0.4.0
can add two entries to the machine's menu, both from 3bgdragon's Vending
Machine Enhancement and included with their permission. **Ammo (20% cost)**
fills a gun's ammo back up for a fifth of what the weapon costs, paid from
your safe. **Decals** opens the Mushroom Stew's decal screen, to put decals on
your fighter or take them off. Both are off to begin with: switch them on
under Menu in the mod's Configuration.

**Two mods can change the same part of BrgGame.upk.** When two mods changed
the same piece of the game's code, the later one in the load order replaced
the earlier one's change. Now the manager keeps both wherever they can be
combined, which is what lets the ammo refill run beside Timers and the decals
beside Stew Multi Pull. Where two changes cannot be combined, the conflict list
still says so.

**Settings that do nothing are greyed out.** On a mod's Configuration tab, a
setting that only counts with other choices is greyed out until they are made,
and its tooltip says what it waits for. In the Vending Machine mod, turning
Rotation on greys out **What it sells** and **Weekly blueprints**, since every
good then takes turns.

**Get mods shows the release you have.** The **Have** column used to show
the version of the mod inside a package, which never matched the release
number in **Newest**, so an update looked as if it had not worked. It now
shows the release your plugin came from, read from the plugin itself, even
one you put in by hand. Hover over it for the mod's own version. When you
already have the newest, the button says **Reinstall**.

**New mod: Tengoku Blueprints.** In Tengoku, a medium chest's blueprint is a
Tengoku one, for Tengoku's own gear, only about once in 400. This mod sets
their share (25% by default, up to 90%), keeping every other blueprint in the
list. A second setting gives every Tengoku floor that can have medium chests
the most it can.

**Crossover Content 3.79.2.** On game 1.92 the manager had been leaving out 45
of the pack's files (the 12 Warpig outfit pieces and the 33 No More Heroes
decal icons) as "made for a different game build". S3er0i9ng's refresh for
1.92 is now included, so they go in again. Switched on already? The next
**Save Mod List** updates it.

**New mod: Online Research Costs**, from S3er0i9ng's data. Equipment research
got much cheaper when the game went offline. This puts 1,017 recipes back to
their online costs: the materials (mostly two to four times as many) and the
SPLithium, each a switch of its own.

**New mod: Tengoku Enjoyer**, by ZeroUnderOne. Tengoku goes on past 450F to
1000F: 550 more floors, with their escalators, drops, bosses and Haters, and the
routes go on to 250F. It also brings ZeroUnderOne's Haters, tougher enemies and
retuned bosses to the floors below, and gear values from before the offline
update. Under Version: Original or Route Pure (every Hater carries a weapon from
its tower's route) for the whole mod, or Pick and choose for only the parts you
want. Bring your fighter home before switching it off.

**New mod: Pre-Nerf Gear**, by ZeroUnderOne: only Tengoku Enjoyer's gear part,
for players who want just that. Hell Ride and Strike Bomb take one Rage bar,
Hell Ride hits harder, the M2G-87's fire attack is stronger, the Red Napalm
knife uses half the ammo and durability, and the Armor Breaking Flail S grows
faster. Ticked with Tengoku Enjoyer, the manager notes that it is not needed.

**New mod: Bag Size.** Bigger fighter bags, the size up to you: every fighter
gets at least the number you pick (60 to begin with), or each gets a number of
slots more than stock, so bags still grow with grade and limit break. No fighter
ends up with fewer slots than stock, and no bag goes over 60, the size tested
in game; the Express Pass adds its 10 on top, for 70.

**New mod: Animation Speed.** Your fighter eats, kicks chests open, picks
things up, puts on gear, catches animals, grills food and whacks vending
machines open faster, each at its
own speed (150% to begin with, from 50% to 300%). The action ends when its
animation does, so it is a shorter wait, and nothing else about it changes.
Enemies, Haters and animals keep their own speed. It is a small change to
BrgGame.upk that stacks with the other BrgGame.upk mods.

**New mod: Fighter Bonus Points.** Each stat of a fighter you buy rolls a bonus
of 0, 5, 10, 15 or 20% of its grade's level cap, and at stock half of those
rolls give nothing. Pick **Never nothing** (the default), **Always the
biggest** (a grade 6 fighter gets +5 in all six stats), or your own odds for
each size. Only fighters bought after it is on are affected.

**Bloodnium Multiplier 0.2.0: Splattershrooms.** A second number multiplies the
Bloodnium you get from eating a Splattershroom (10), Big Splattershroom (100)
or Mega Splattershroom (1,000), separately from kills. It starts at x1, so
nothing changes until you raise it.

**Daily Quests** in Get mods. The online game's 808 one-off event quests come
back as daily quests: a few random ones a day (5 to begin with, up to 30),
paying Death Metals, and one of them a day (a setting, 0 to all) a decal you
cannot get any other way offline. A new set comes each game day, including one
started with Start a new game day, and their names start with [DAILY] on the
quest board. It comes with its own plugin.

**Better Dustin5** in Get mods. Every Dustin5 free, with no 5-item limit (or
keep them paid, at your price and number of items), no waiting at Dustin5, and
three new buttons in the Rewards Box: Triangle sends the picked present to the
Storage Box, L1 sends everything that fits there, and R1 takes everything that
fits. Each asks Yes/No first, the button guide shows all three (for the pad or
keyboard you use), and the Storage Box shows what arrived as soon as you open
it. It comes with its own plugin.

**Stew Multi Pull 0.7.0** in Get mods: the regular stew can be a fresh random
pick every pull instead of the list the game rolls ahead and keeps in your
save, with or without repeats in a Purchase xN, and from the stew's own decals
or a list of your own: tick which decals are in and set how often each comes
up.

**Pity at the stew.** Also in Stew Multi Pull 0.7.0: in a stew's Check Lineup,
press Triangle on the decal you want. After a number of pulls without it (100
to begin with, 10 to 500), the next pull gives it. The regular stew, the Death
Metal stew and the Super Stew Festival each count on their own, the picks and
counts are kept in your save, and changing your pick keeps the count. The
stew's purchase menu shows how far you are, like "Pity 37/100: Super Shock
Absorber". Its plugin is 0.2.0.

**Settings that wait for another mod.** A mod's setting can name the mods it
is about; it is greyed out until one of them is ticked, and its tooltip says
which. Stew Multi Pull's Death Metal and festival pity settings use it (see
mods/README.md).

**A new kind of mod setting: decals with weights.** A window listing a set of
decals, each with an on/off tick and a weight, the chance each works out to,
a search, and Add decals for any other decal in your database. Stew Multi Pull
uses it; mod makers can too (see mods/README.md).

**Fixed: a game file a setting switched on stayed after the mod was switched
off.** When a mod changed a game file only because of a setting chosen away
from its default, switching the mod off left that change in the game. It is
now put back too.

**Fixed: a mod that adds rows with plain SQL broke every save after the
first.** Each save applies every ticked mod again, and a mod's plain `INSERT`
then met the rows it had added last time: "UNIQUE constraint failed" (seen
with Quality Of Death's quests) as soon as anything else was ticked or
changed. The only way out was reverting everything and restoring a backup.
Into a table with no key, the rows went in a second time on every save
instead. Now a mod applied again writes its rows as they were, once. The
first time it is applied nothing changes, so a clash with rows that were
already there is still reported.

**Fixed: a TFC Installer mod with extra files failed with "... is not in the
game folder".** The manager read every `.PackagePatch` anywhere in the mod, and
the TFC edition of Vending Machine Enhancement also carries its own tool's
spare copies, named by a long code, so it went looking for a game file by that
name. Only what is under the mod's `Game` folder goes in now, as with TFC
Installer.

**Fixed: Reward Box Limit stopped at 50.** The Rewards Box showed the bigger
number, but the game still called the box full at 50, because the game keeps
the limit in two places and the mod changed only one. Reward Box Limit 2.0.2
changes both. Switched on already? The next **Save Mod List** puts it right.

**Marked as working on game 1.92:** Armor Durability, Bank Limit, Decal Draw
Price, Events and Seasons, Fall Damage, Fighter Tier Prices, Instant Drops,
Nitro Boost EXP, Revive Cost, Reward Box Limit, Reward Pickup, Storage Limit,
TDM Rewards, Tower Static Radio, Weapon Ammo, Weapon Durability and Weapon
Magazine no longer warn that they were built for an older game.

**Fixed: Enemies Left stayed in the list.** It left the manager in 0.12.7,
when its counter moved into the HUD plugin mod, but updating never removed
its folder, and on game 1.92 it no longer applies ("Nothing was applied"). It
is now moved into `mods\_retired` and unticked. If it was applied, the manager
offers to put back what it changed, `BrgGame.upk` included. For the counter,
get **HUD** in Get mods.

### What's new in Beta V0.13.3

**Linux: opening folders works** from the Linux download. The file manager was
started with the program's own libraries and closed straight away.

**Linux: the Steam launch option is only for when plugins do not show.** Many
Proton versions load the Plugin Loader on their own; the README says what to
do if yours does not. The README also says to leave Borderless Fullscreen off
on Linux, where the game's own fullscreen already works that way.

Nothing changes on Windows.

### What's new in Beta V0.13.2

**Linux: GitHub can be reached again.** On many Linux systems (Fedora,
openSUSE, Arch and others), the Linux download could not reach GitHub at all:
the clean database download, **Get mods** and **Check for updates** all
stopped with "certificate verify failed". The program looked for the system's
trusted certificates where Ubuntu keeps them. It now finds them wherever the
system keeps them, and has its own copy for systems with none. Every Linux
build is now checked against GitHub on Fedora, openSUSE, Arch and Debian
before it is released.

**Updating:** 0.13.1 on Linux cannot update itself, because the update check
is what failed. Download 0.13.2 from the release page once and unpack it; on
its first start, click **I'm updating** and pick your 0.13.1 folder. Updates
work from then on. Nothing changes on Windows.

### What's new in Beta V0.13.1

**Linux.** There is now a Linux download beside the Windows one: unpack the
`-linux.tar.gz` and run **LID DB Mod Manager**. It updates itself through
**Help → Check for updates**, like the Windows one. It works with the game
played through Proton, on the Steam Deck in Desktop Mode too. On Linux the
manager now:

- sees the game running under Proton, so it waits for it to close before
  changing anything, and updates the save library when it does;
- finds Steam in its Linux folders, the Flatpak and the Snap;
- writes to the game's own files when a mod spells their names in other
  capitals (Windows treats those as the same file, Linux does not).

Plugin mods need one Steam launch option on Linux; the README's **Linux and
the Steam Deck** section has it. Nothing changes on Windows.

### What's new in Beta V0.13.0

**Your saves, in a new Saves tab.** A library of 30 save slots, each with a
nickname, a summary (Kill Coins, Splithium, Death Metals, time played, highest
floor, blueprints, every fighter's stats) and the mods it was played with.
**Switch to this save** puts it in the game and offers its mod list; **Use its
mod list** ticks those mods, and says so when the game already has them.
Saves are kept up to date when the game closes, backed up to Steam Cloud, and
can be shared with their mods as a `.lidpack`. **Start a new save...** begins a
fresh game, before or after the tutorial. **▶ Play** starts the game.

**A save editor** (**Edit...** on the Saves tab): the account's currencies;
fighters, their Death Bags, gear and decals, and the Fighter Freezer (buy,
delete, bring back, size); the Storage Box; research and blueprints; decals
and weapon mastery; the stew list; quests; dates and timers; and Tengoku runs.
It uses the save's own mods for its limits and lists, lists every change
before writing, and backs the save up first. Built with the help of the save
editors by oberlinx, g3usyk, mrzacarias and the lid-utils author, used with
their permission.

**Borderless Fullscreen** is in **Get mods**: the game fills the monitor with
no title bar.

**Game 1.92.** The update moved things inside BrgGame.upk, which stopped every
mod that changes it. **Quest Limit 0.1.1** and **Skip Intro 0.1.1** are made
for 1.92, and **Get mods** has 1.92 releases of Death Metals, Timers, Stew
Multi Pull and Fighter Class Passives. Colored PlayStation Buttons needs a new
release from its author for 1.92.

**Fixed:** after a game update, a save that failed part way could leave every
later save stopping with "the saved copy of BrgGame.upk is missing", which
Steam's file check could not fix. The manager now rebuilds from the game's
own file instead.

### What's new in Beta V0.12.9

**Plugins are switched in the mod list.** A mod can now name the plugin it
goes with, and **Save Mod List** switches that plugin with it: on while the
mod is ticked, off when it is not. Off means renamed to `.dll.off`, which the
Plugin Loader skips; nothing is deleted. A plugin with nothing else to change
gets a small mod of its own that is just its switch. Close the game first.

Every plugin mod in **Get mods** now names its plugin: Timers 0.3.2, HUD 0.2.1,
Death Metals 0.6.2, Login Bonus 0.1.1, Fighter Class Passives 0.2.2 and Stew
Multi Pull 0.5.1, and **Offline Fixes** gets a small mod that is just its
switch. Death Metals names Stew Multi Pull's plugin too, because its Death
Metal stew needs it; that plugin stays on while either mod is ticked.

**After getting these, tick the mods whose plugins you use**, then save. A
plugin you used without ticking its mod - HUD's or Login Bonus's, say - is
switched off on the next save until its mod is ticked. Updating a
switched-off plugin through Get mods keeps it switched off.

**HUD has grown** (Get mods): on top of durability numbers and the Enemies
Left counter, it now shows floor info, rage, bag space, mushroom timers and
run totals, with a minimap, the bow arc and low-durability colours. Press F8
in the game to move, size and set every part.

**Five new mods, no plugin needed:**

- **Bloodnium Multiplier.** Every kill's Bloodnium x2 up to x100. You see it
  at the end of a Tengoku run, where the total is added up.
- **Quest Limit.** Accept up to 99 quests at once instead of 10.
- **Faster Floor Results.** The route replay after an escalator runs faster,
  so you can carry on about as soon as the next floor is loaded.
- **Skip Intro.** Straight to the title screen, past the logo videos and the
  GungHo, Supertrick and Unreal logos.
- **Mushroom Timers.** How long mushroom effects last: one percentage for all
  of them, or seconds for each mushroom.

### What's new in Beta V0.12.7

**HUD, a new plugin mod in Get mods.** Durability numbers on the weapon bars
("45/60", "45" or "75%"), and the **Enemies Left** counter ("Enemies left:
12 / 20"), drawn by its plugin, `lid-hud.dll`. More HUD parts will follow,
each one switchable and movable.

**Enemies Left has moved into HUD.** It came with 0.12.6. If you have it, it
keeps working as before; when you get HUD, switch the old Enemies Left off
(the manager reports the two as a conflict while both are on).

### What's new in Beta V0.12.6

Everything from 0.11.0 to 0.12.6.

**Game update 1.91.** The clean database for game 1.91 can be downloaded from
**Tools → Download a clean database...**, and every mod that ships with the
manager works on it. One bug is fixed along the way: after a game update, the
manager could rebuild `BrgGame.upk` from the copy it kept of the *old* game
version, so the game ran old scripts. It now checks a kept copy against the
game before using it, and if the copy is out of date it starts again from the
game's own file — or, if that file is modded too, it stops and asks you to
verify the game files in Steam.

**Get mods.** Some mods need a plugin: a DLL the game loads through the LiD
Plugin Loader. Those no longer come with the manager. Each has its own GitHub
page, where GitHub builds and tests every release. **Get mods...** (top right,
or **Mods → Get mods that need a plugin...**) lists them, shows which you have,
and gets one with a click. It shows every file it will write before writing
anything, puts the mod in the manager and its plugin in the game, and gets the
Plugin Loader too if you do not have it. Close the game first. There are six:

- **Stew Multi Pull**: Purchase x5 to x25 at the stew, with every decal shown
  together at the end. With its plugin the whole run is paid for, drawn and
  saved in one go, so x25 takes about as long as one pull.
- **Death Metals**: Death Metal rewards, the count on screen, Uncle Death's
  exchange, and Express Passes, the Coin Locker and a stew paid in Death Metals.
- **Timers**: crafting, research and facility upgrades take time again, with
  Uncle Death's time skip.
- **Login Bonus**: a random daily login bonus, from the online rewards for your
  floor or your own lists.
- **Fighter Class Passives**: a skill decal for each fighter class, always on,
  and the pause-map reveals.
- **Offline Fixes**: bugs in the game's own offline mode. The first one stops
  the game closing when a Hater dies as you take the stairs.

**Stew Multi Pull has moved.** It came with 0.11.0. It now lives on its own
GitHub page with its plugin (see Get mods above). If you already have it, it
keeps working as before, one pull after another; **Get mods** updates it and
keeps your setting.

**New mods that come with the manager:**

- **Enemies Left**: "Enemies left: 12 / 20" on the HUD while you explore, so you
  know when a floor is cleared. (Part of HUD since 0.12.7: see above.)
- **Events and Seasons**: the online game's events, each switched on in the
  mod's settings. You get the hub's festival looks, the Super Stew Festival (for
  Kill Coins or Death Metals, with its own decals), the fighter recovery
  discount, the Chokufunsha sale, seasonal mushrooms all year, the Travis
  Imposter and WarDogs collab Haters, free continues, and the weekly and season
  quests. The festival stew needs the Stew Multi Pull plugin.
- **Golden Beasts**: golden beasts turn up as often as you like, on every floor
  — or nearly every beast in the Tower is golden.
- **Vending Machine**: the Waiting Room vending machine sells the online game's
  stock again, for Kill Coins or Death Metals. That means the faction metals,
  materials and mushrooms on its daily list and the weekly blueprints, at the
  online prices. You can also make your own list, priced and bundled as you
  like.

**Crossover Content 3.79.1.** S3er0i9ng's pack, refreshed for game 1.91:

- **Artwork:** 45 artwork files now match game 1.91. Before, the manager left
  them out with a "made for a different game build" warning.
- **Text:** three collab decals' descriptions are fixed in every language.
- **Equipment sets:** DUKE-WoT Sniper Rifle04, Assault Master G and White Kat
  can each be switched off in the mod's settings. They are on until you change
  that.

**Colored PlayStation Buttons 1.5** replaces 1.4. If you had 1.4 on, 1.5 takes
its place.

**Richer mod settings.** Mods can now give you:

- **Decals:** a window to tick decals in, with search, sorting by name, stars
  or category, and what each decal does.
- **Lists:** a window to tick entries off the mod's own list, such as which
  quests can appear.
- **Shop lists:** a list you edit, with prices and bundle sizes.
- **Rewards:** a list of rewards with the chance of each.
- **Parts:** parts that only apply when a setting is on.

A mod can also say which manager version it needs, and an older manager tells
you instead of applying it wrongly.

**Start a new game day.** **Tools → Start a new game day...** makes the game
treat your next start as a new day, so the daily things come round again
without waiting. It backs your save up first, every time, and will not touch
the save while the game is running.

The manager now goes online in exactly four cases, each one your own click or
setting: downloading a clean database, checking for updates, updating, and
getting mods. It only ever talks to GitHub.
