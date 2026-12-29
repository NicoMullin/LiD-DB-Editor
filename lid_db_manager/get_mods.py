"""Getting KSFA's mods from GitHub: the plugin mods and the mods repository.

Every mod that needs no plugin lives in one repository, LiD-Mods, whose
release "mods" holds a zip for each mod and mods-index.json listing them
(tools/publish_mods.py builds both). A player gets or updates any one of them
on its own - see "the mods repository" below. The manager download comes in
two kinds, with all of these mods or with none, and its own update only ever
brings the program, so mods change only when the player says so here.

Some mods need a plugin: a DLL the game loads through the LiD Plugin Loader
(a dinput8.dll next to the game). Those do not come with the manager. Each
lives in its own GitHub repository, whose releases are built and tested by
GitHub itself, and each release carries one package zip with everything:

    lid-package.json        what is in it (see Package below)
    mods/<mod folder>/      the manager mod, if it has one
    lid-plugins/<x>.dll     the plugin
    dinput8.dll             the loader itself (only the loader's package)

Getting one (the "Get mods" window):

1. Ask GitHub for the repository's newest release (``releases/latest``,
   which never counts a pre-release).
2. Download its package zip and keep it only if it matches the SHA-256
   GitHub lists for it.
3. Unpack it, refusing anything that would land outside the folder, and
   check it holds what its lid-package.json says.
4. Put the mod in the manager's mods folder, and the plugin in the game's
   ``Binaries\\Win64\\lid-plugins``. A plugin needs the loader: when it is
   missing the window gets it first. A dinput8.dll that is not the loader
   is never replaced. The plugin goes in switched on or off to match its
   mod's tick, as a save would leave it (see plugins.py).

Nothing here goes online on its own: every download is the player's click,
and the window says what will be written before anything is.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import time
import urllib.error
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath

from . import self_update
from .progress import Progress, ensure

OWNER = "NicoMullin"
API = "https://api.github.com/repos/{owner}/{repo}/releases/latest"
PAGE = "https://github.com/{owner}/{repo}/releases/latest"
DOWNLOADS = "https://github.com/{owner}/{repo}/releases/download/"
PACKAGE_FILE = "lid-package.json"
LOADER = "dinput8.dll"
PLUGINS = "lid-plugins"
OFF = ".off"                     # a plugin the loader skips: <name>.dll.off
WIN64 = ("Binaries", "Win64")
MAX_PACKAGE = 256 << 20          # a package is a few MB at most
MAX_UNPACKED = 512 << 20
DLL_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.dll$")

# How a dinput8.dll says what it is, in its version resource (UTF-16).
LOADER_MARK = "LiD Plugin Loader".encode("utf-16-le")
OLD_FIGHTER_MARK = "LiD Fighter Mod".encode("utf-16-le")   # 1.x was a dinput8.dll of its own


class GetModsError(Exception):
    """Nothing was installed, and this says why in words a player can act on."""


@dataclass(frozen=True)
class Offer:
    """One of KSFA's repositories, as the Get mods window lists it."""
    key: str
    title: str
    repo: str
    blurb: str
    mods: tuple[str, ...] = ()          # mod folders its package brings
    plugin: str = ""                    # the DLL it puts in lid-plugins
    is_loader: bool = False
    # Offers whose plugin (only) comes along when it is missing: a mod here
    # needs that plugin, not the other mod.
    plugins_of: tuple[str, ...] = ()

    @property
    def package(self) -> str:
        return f"{self.repo}.zip"

    @property
    def page(self) -> str:
        return PAGE.format(owner=OWNER, repo=self.repo)


LOADER_OFFER = Offer(
    "loader", "Plugin Loader", "LiD-Plugin-Loader",
    "Loads the plugins below: a dinput8.dll next to the game and a lid-plugins folder. "
    "Got for you along with the first plugin.",
    is_loader=True,
)

CATALOG: tuple[Offer, ...] = (
    LOADER_OFFER,
    Offer("stewpull", "Stew Multi Pull", "LiD-Stew-Multi-Pull",
          "Purchase x5 to x25 at the stew: every decal shown together at the end, the whole run "
          "paid for, drawn and saved in one go. The regular stew can be a fresh random pick every "
          "pull, from its own decals or your own weighted list, and every stew can have a pity: "
          "pick a decal in Check Lineup and it comes after so many pulls. Its plugin also runs the "
          "Death Metal and festival stews.",
          mods=("Stew Multi Pull",), plugin="lid-stewpull.dll"),
    Offer("deathmetals", "Death Metals", "LiD-Death-Metals",
          "Death Metals back: the Death Metal rewards, the count on screen, Uncle Death's exchange, "
          "and Express Passes, the Coin Locker and a stew paid in Death Metals (the stew runs on "
          "Stew Multi Pull's plugin, which comes along - not the Stew Multi Pull mod).",
          mods=("Death Metals",), plugin="lid-deathmetals.dll", plugins_of=("stewpull",)),
    Offer("timers", "Timers", "LiD-Timers",
          "Crafting, research and facility upgrades take time again, with Uncle Death's time skip "
          "and the facility countdown.",
          mods=("Timers",), plugin="lid-timers.dll"),
    Offer("loginbonus", "Login Bonus", "LiD-Login-Bonus",
          "A random daily login bonus, from the online game's rewards for your floor or your own "
          "lists.",
          mods=("Login Bonus",), plugin="lid-loginbonus.dll"),
    Offer("classpassives", "Fighter Class Passives", "LiD-Fighter-Class-Passives",
          "A skill decal for each fighter class, always on without taking a slot, and the "
          "pause-map reveals.",
          mods=("fighter-passives",), plugin="lid-classpassives.dll"),
    Offer("hud", "HUD", "LiD-HUD",
          "More on the HUD: durability numbers, the Enemies Left counter, floor info, rage, bag space, "
          "mushroom timers, run totals, a minimap and the bow arc - each moved and set in the game "
          "with F8. Switch off the old Enemies Left mod if you have it.",
          mods=("HUD",), plugin="lid-hud.dll"),
    Offer("offlinefixes", "Offline Fixes", "LiD-Offline-Fixes",
          "Fixes the game's own offline mode: no more closing on the spot when a Hater dies as "
          "you take the stairs.",
          mods=("Offline Fixes",), plugin="lid-offlinefixes.dll"),
    Offer("vending", "Vending Machine add-on", "LiD-Vending-Machine",
          "The daily random picks back at the vending machine, as online: a few goods a day and a "
          "set of blueprints each week. For the Vending Machine mod (it comes with the manager): "
          "turn its Rotation on.",
          plugin="lid-vending.dll"),
    Offer("borderless", "Borderless Fullscreen", "LiD-Borderless",
          "The game fills your monitor with no title bar or edges, but Alt+Tab is instant. Tick the "
          "mod for borderless, untick it for the game's normal fullscreen.",
          mods=("Borderless Fullscreen",), plugin="lid-borderless.dll"),
    Offer("dailyquests", "Daily Quests", "LiD-Daily-Quests",
          "The online game's 808 event quests back as daily quests: a few random ones a day, paying "
          "Death Metals, and one a day (or as many as you like) a decal you cannot get any other way.",
          mods=("Daily Quests",), plugin="lid-dailyquests.dll"),
    Offer("betterdustin5", "Better Dustin5", "LiD-Better-Dustin5",
          "Dustin5 made easier: every Dustin5 free with no 5-item limit, no waiting at it, and in "
          "the Rewards Box Triangle sends a present to the Storage Box, L1 sends everything there "
          "and R1 takes everything. Paid sends can cost Death Metals.",
          mods=("Better Dustin5",), plugin="lid-betterdustin5.dll"),
    Offer("route", "Route Guide", "LiD-Route-Guide",
          "Pick where you want to go on the game's tower map (F10) and it leads you there: which "
          "escalator of your area to take, in its own colour, how far and which way, and where every "
          "escalator here goes.",
          mods=("Route Guide",), plugin="lid-route.dll"),
    Offer("towerlayout", "Tower Layout", "LiD-Tower-Layout",
          "Choose the Tower of Barbs layout every day uses - the Four Forcemen floors every day, or any "
          "other - and change it in the game with F7.",
          mods=("Tower Layout",), plugin="lid-towerlayout.dll"),
    Offer("freezerarmy", "Freezer Army", "LiD-Freezer-Army",
          "Freezer Expeditions you can aim: send a frozen fighter to any floor you have found, Tengoku "
          "and the NEO routes too, against that floor's own Haters, and see what every hour brought back.",
          mods=("Freezer Army",), plugin="lid-freezerarmy.dll"),
)


def offer(key: str) -> Offer:
    for entry in CATALOG:
        if entry.key == key:
            return entry
    raise KeyError(key)


# -- asking GitHub ---------------------------------------------------------


@dataclass(frozen=True)
class Release:
    offer: Offer
    version: str
    tag: str
    page: str
    asset: self_update.Asset | None     # the package zip; None when it has none we can check


def latest(entry: Offer, opener=self_update._open) -> Release:
    """The newest release of ``entry``. Raises GetModsError when GitHub cannot be asked."""
    url = API.format(owner=OWNER, repo=entry.repo)
    try:
        with opener(url) as response:
            raw = response.read(4 << 20)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise GetModsError(f"{entry.title} has no release on GitHub yet.") from exc
        if exc.code in (403, 429):
            raise GetModsError(
                "GitHub is limiting how often it can be asked. Try again in an hour."
            ) from exc
        raise GetModsError(f"GitHub did not answer about {entry.title} (it said {exc.code}).") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise GetModsError(self_update._offline(exc)) from exc
    try:
        data = json.loads(raw.decode("utf-8"))
        tag = str(data["tag_name"])
        return Release(
            offer=entry,
            version=".".join(map(str, self_update.version_numbers(tag))),
            tag=tag,
            page=str(data.get("html_url") or entry.page),
            asset=_pick_package(entry, data.get("assets") or []),
        )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise GetModsError(f"GitHub's answer about {entry.title} could not be read.") from exc


def _pick_package(entry: Offer, assets: list) -> self_update.Asset | None:
    """The package zip: exactly its name, from that repository's own releases,
    with a SHA-256 GitHub lists for it."""
    prefix = DOWNLOADS.format(owner=OWNER, repo=entry.repo)
    for item in assets:
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        digest = str(item.get("digest") or "")
        if name == entry.package and url.startswith(prefix) and digest.startswith("sha256:"):
            return self_update.Asset(name=name, url=url, size=int(item["size"]),
                                     sha256=digest.split(":", 1)[1].lower())
    return None


def download(release: Release, work: Path, progress: Progress | None = None,
             opener=self_update._open) -> Path:
    """Download the release's package zip into ``work``; checked against its SHA-256."""
    progress = ensure(progress)
    asset = release.asset
    title = release.offer.title
    if asset is None:
        raise GetModsError(
            f"The newest {title} release has no {release.offer.package} the manager can check. "
            f"Get it from its release page instead."
        )
    prefix = DOWNLOADS.format(owner=OWNER, repo=release.offer.repo)
    if not asset.url.startswith(prefix) or asset.size > MAX_PACKAGE:
        raise GetModsError(f"That {title} download is not one the manager will use.")
    work.mkdir(parents=True, exist_ok=True)
    packed = work / asset.name
    partial = work / f"{asset.name}.part"
    progress.stage(f"Downloading {title} {release.version}...", 0, 100)
    try:
        self_update._download(asset, partial, progress, opener)
        os.replace(partial, packed)
    except self_update.UpdateError as exc:
        raise GetModsError(str(exc)) from exc
    finally:
        partial.unlink(missing_ok=True)
    return packed


# -- the mods repository ---------------------------------------------------------

MODS_REPO = "LiD-Mods"
MODS_TAG = "mods"               # the one release, its files replaced as mods change
MODS_INDEX = "mods-index.json"
MODS_DOWNLOADS = DOWNLOADS.format(owner=OWNER, repo=MODS_REPO) + MODS_TAG + "/"
MODS_INDEX_URL = MODS_DOWNLOADS + MODS_INDEX
MODS_PAGE = f"https://github.com/{OWNER}/{MODS_REPO}"
ZIP_NAME = re.compile(r"^[a-z0-9][a-z0-9.-]*\.zip$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ListedMod:
    """One mod in mods-index.json."""
    folder: str
    name: str
    version: str
    file: str
    size: int
    sha256: str
    author: str = ""
    description: str = ""
    category: str = ""
    min_manager_version: str = ""
    game_versions: tuple[str, ...] = ()
    updated: str = ""

    @property
    def asset(self) -> self_update.Asset:
        return self_update.Asset(name=self.file, url=MODS_DOWNLOADS + self.file,
                                 size=self.size, sha256=self.sha256)

    def needs_newer_manager(self, current: str = self_update.__version__) -> bool:
        return bool(self.min_manager_version) and self_update.newer(self.min_manager_version, current)


def mods_index(opener=self_update._open) -> list[ListedMod]:
    """Every mod the mods repository has. Raises GetModsError when it cannot be read."""
    try:
        with opener(MODS_INDEX_URL) as response:
            raw = response.read(4 << 20)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise GetModsError("The mods repository has no mods published yet.") from exc
        if exc.code in (403, 429):
            raise GetModsError("GitHub is limiting how often it can be asked. Try again in an hour.") from exc
        raise GetModsError(f"GitHub did not hand over the list of mods (it said {exc.code}).") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise GetModsError(self_update._offline(exc)) from exc
    return read_mods_index(raw)


def read_mods_index(raw: bytes) -> list[ListedMod]:
    """The index's mods, each checked; one that does not check out is left out."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise GetModsError("The list of mods could not be read.") from exc
    if not isinstance(data, dict) or data.get("format") != 1:
        raise GetModsError("The list of mods is a kind this manager does not know - update the manager.")
    found: list[ListedMod] = []
    for item in data.get("mods") or []:
        try:
            games = item.get("game_version") or []
            mod = ListedMod(
                folder=str(item["folder"]), name=str(item.get("name") or item["folder"]),
                version=str(item["version"]), file=str(item["file"]), size=int(item["size"]),
                sha256=str(item["sha256"]).lower(), author=str(item.get("author") or ""),
                description=str(item.get("description") or ""),
                category=str(item.get("category") or ""),
                min_manager_version=str(item.get("min_manager_version") or ""),
                game_versions=tuple(str(g) for g in games) if isinstance(games, list) else (),
                updated=str(item.get("updated") or ""),
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if mod.folder in ("", ".", "..") or "/" in mod.folder or "\\" in mod.folder \
                or mod.folder.startswith("_") or not ZIP_NAME.match(mod.file) \
                or not HEX64.match(mod.sha256) or not 0 < mod.size <= MAX_PACKAGE:
            continue
        found.append(mod)
    return found


def installed_version(mods_dir: Path, folder: str) -> str:
    """The version of the mod in ``mods_dir/folder``: "" when it is not there."""
    try:
        data = json.loads((Path(mods_dir) / folder / "mod.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return ""
    except (OSError, ValueError):
        return "?"
    return str(data.get("version") or "?") if isinstance(data, dict) else "?"


def mod_action(mod: ListedMod, have: str) -> str:
    """What the window's button says: Get, Update, Reinstall - or why not."""
    if mod.needs_newer_manager():
        return "Needs manager " + mod.min_manager_version
    if not have:
        return "Get"
    if have != "?" and not self_update.newer(mod.version, have):
        return "Reinstall"
    return "Update"


def download_mod(mod: ListedMod, work: Path, progress: Progress | None = None,
                 opener=self_update._open) -> Package:
    """Download one mod's zip, check it against the index's SHA-256, unpack it."""
    progress = ensure(progress)
    if mod.needs_newer_manager():
        raise GetModsError(f"{mod.name} {mod.version} needs manager {mod.min_manager_version} or newer. "
                           "Update the manager first (Help > Check for updates).")
    work.mkdir(parents=True, exist_ok=True)
    packed = work / mod.file
    partial = work / f"{mod.file}.part"
    progress.stage(f"Downloading {mod.name} {mod.version}...", 0, 100)
    try:
        self_update._download(mod.asset, partial, progress, opener)
        os.replace(partial, packed)
    except self_update.UpdateError as exc:
        raise GetModsError(str(exc)) from exc
    finally:
        partial.unlink(missing_ok=True)
    package = unpack(packed, work / f"mod-{mod.folder}")
    packed.unlink(missing_ok=True)
    if package.mods != [mod.folder] or package.plugins or package.loader:
        raise GetModsError(f"The {mod.name} download does not hold just that mod, so it was not used.")
    if package.version != mod.version:
        raise GetModsError(f"The {mod.name} download is version {package.version}, not {mod.version}. "
                           "The list may have changed meanwhile - check again.")
    return package


# -- the package -------------------------------------------------------------


@dataclass
class Package:
    folder: Path
    name: str
    version: str
    mods: list[str] = field(default_factory=list)
    plugins: list[str] = field(default_factory=list)
    replaces: list[str] = field(default_factory=list)
    loader: str = ""
    named: set[str] = field(default_factory=set)    # plugins its mods name (lower case)


def unpack(packed: Path, into: Path) -> Package:
    """Unpack a package zip into ``into`` (emptied first) and check it."""
    if into.exists():
        shutil.rmtree(into)
    into.mkdir(parents=True)
    root = into.resolve()
    try:
        with zipfile.ZipFile(packed) as archive:
            members = archive.infolist()
            if sum(m.file_size for m in members) > MAX_UNPACKED:
                raise GetModsError("That package unpacks to far more than a mod should.")
            for member in members:
                rel = PurePosixPath(member.filename)
                if rel.is_absolute() or ".." in rel.parts or ":" in member.filename \
                        or "\\" in member.filename:
                    raise GetModsError(f"That package holds a file it should not: {member.filename}")
                target = root.joinpath(*rel.parts)
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, open(target, "wb") as out:
                    shutil.copyfileobj(source, out)
    except zipfile.BadZipFile as exc:
        raise GetModsError("The download is not a zip the manager can read.") from exc
    return read_package(root)


def read_package(folder: Path) -> Package:
    """What an unpacked package says it holds - and that it really holds it."""
    try:
        data = json.loads((folder / PACKAGE_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise GetModsError(f"That zip is not a mod package: it has no {PACKAGE_FILE}.") from exc
    except (OSError, ValueError) as exc:
        raise GetModsError(f"Its {PACKAGE_FILE} could not be read.") from exc
    if not isinstance(data, dict) or data.get("format") != 1:
        raise GetModsError(f"Its {PACKAGE_FILE} is a kind this manager does not know - update the manager.")
    try:
        package = Package(
            folder=folder,
            name=str(data["name"]),
            version=str(data["version"]),
            mods=[str(m) for m in data.get("mods") or []],
            plugins=[str(p) for p in data.get("plugins") or []],
            replaces=[str(p) for p in data.get("replaces") or []],
            loader=str(data.get("loader") or ""),
        )
    except (KeyError, TypeError) as exc:
        raise GetModsError(f"Its {PACKAGE_FILE} is missing something.") from exc
    for mod in package.mods:
        if "/" in mod or "\\" in mod or mod in ("", ".", "..") \
                or not (folder / "mods" / mod / "mod.json").is_file():
            raise GetModsError(f"The package says it holds the mod {mod!r}, but it does not.")
    for dll in package.plugins + package.replaces:
        if not DLL_NAME.match(dll) or dll.lower() == LOADER:
            raise GetModsError(f"The package names a plugin the manager will not use: {dll!r}.")
    for dll in package.plugins:
        if not (folder / PLUGINS / dll).is_file():
            raise GetModsError(f"The package says it holds {dll}, but it does not.")
    if package.loader and (package.loader != LOADER or not (folder / LOADER).is_file()):
        raise GetModsError("The package says it holds the loader, but it does not.")
    for mod in package.mods:
        try:
            raw = json.loads((folder / "mods" / mod / "mod.json").read_text(encoding="utf-8")).get("plugin")
        except (OSError, ValueError, AttributeError):
            continue                    # the mod list reports a broken mod.json itself
        names = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
        package.named.update(str(name).strip().lower() for name in names if name)
    return package


# -- the game folder ---------------------------------------------------------


def win64(game_root: Path) -> Path:
    return Path(game_root).joinpath(*WIN64)


def loader_state(game_root: Path) -> str:
    """'missing', 'ours' (the LiD Plugin Loader), 'old-fighter' (the Fighter
    Mod 1.x dinput8.dll, which the loader replaces) or 'foreign'."""
    path = win64(game_root) / LOADER
    if not path.is_file():
        return "missing"
    try:
        data = path.read_bytes()
    except OSError:
        return "foreign"
    if LOADER_MARK in data:
        return "ours"
    if OLD_FIGHTER_MARK in data:
        return "old-fighter"
    return "foreign"


VERSION_SIGNATURE = struct.pack("<I", 0xFEEF04BD)     # VS_FIXEDFILEINFO's first field


def dll_version(path: Path) -> str:
    """The version in a DLL's version resource ("0.12.1"; a fourth number only
    when it is not 0), or "" when it has none. Each of KSFA's plugins and the
    Plugin Loader is built with its release's number there - a release tag
    must match it - so this is the release it came from, however it got in."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return ""
    at = data.find(VERSION_SIGNATURE)
    while at >= 0:
        if at + 16 <= len(data):
            struc, high, low = struct.unpack_from("<III", data, at + 4)
            if struc >> 16 == 1:            # dwStrucVersion 1.0
                parts = [high >> 16, high & 0xFFFF, low >> 16, low & 0xFFFF]
                if parts[3] == 0:
                    parts.pop()
                return ".".join(map(str, parts))
        at = data.find(VERSION_SIGNATURE, at + 1)
    return ""


@dataclass(frozen=True)
class Installed:
    mods: dict          # mod folder -> its version, or "" when it is not there
    plugin: bool        # the plugin is in lid-plugins
    loader: str         # loader_state, or "" without a game folder
    release: str = ""   # the release the plugin (or loader) here came from, by its own version

    @property
    def anything(self) -> bool:
        return self.plugin or any(self.mods.values())


def installed(entry: Offer, mods_dir: Path, game_root: Path | None) -> Installed:
    versions = {}
    for mod in entry.mods:
        version = ""
        try:
            data = json.loads((Path(mods_dir) / mod / "mod.json").read_text(encoding="utf-8"))
            version = str(data.get("version") or "?")
        except (OSError, ValueError):
            pass
        versions[mod] = version
    release = ""
    plugin = False
    if game_root and entry.plugin:
        for name in (entry.plugin, entry.plugin + OFF):     # switched off too
            path = win64(game_root) / PLUGINS / name
            if path.is_file():
                plugin = True
                release = dll_version(path)
                break
    state = loader_state(game_root) if game_root else ""
    if entry.is_loader:
        plugin = state == "ours"
        release = dll_version(win64(game_root) / LOADER) if plugin else ""
    return Installed(versions, plugin, state, release)


def plugins_needed(entry: Offer, game_root: Path | None) -> list[Offer]:
    """The offers whose plugin ``entry`` needs and the game folder lacks."""
    if game_root is None:
        return []
    found = []
    for key in entry.plugins_of:
        other = offer(key)
        folder = win64(game_root) / PLUGINS
        if not ((folder / other.plugin).is_file() or (folder / (other.plugin + OFF)).is_file()):
            found.append(other)
    return found


def plugin_only(package: Package) -> Package:
    """The package without its mods: only its plugin goes in."""
    return replace(package, mods=[], name=f"{package.name}'s plugin")


def needs_loader(package: Package, game_root: Path | None) -> bool:
    return bool(package.plugins) and game_root is not None and loader_state(game_root) != "ours"


def what_it_writes(package: Package, mods_dir: Path, game_root: Path | None) -> list[str]:
    """In plain words, every place the install writes to - for the window to
    show before anything happens."""
    lines = [f"the mod {m!r} into {Path(mods_dir) / m}" for m in package.mods]
    if package.loader and game_root:
        lines.append(f"{LOADER} into {win64(game_root)}")
    if package.plugins and game_root:
        folder = win64(game_root) / PLUGINS
        lines += [f"{dll} into {folder}" for dll in package.plugins]
        lines += [f"remove {dll} from {folder} (its old name)" for dll in package.replaces
                  if (folder / dll).is_file()]
    return lines


def install(package: Package, mods_dir: Path, game_root: Path | None,
            progress: Progress | None = None, switched_on: set[str] | None = None) -> list[str]:
    """Put the package's mod(s), plugin and loader in place. Returns what was
    done, for the log. Checks everything it can before writing anything.

    ``switched_on`` is the plugins (lower case) a ticked mod names. Given it, a
    plugin the package's own mods name goes in on or off to match, as the next
    save would switch it - so a new plugin waits, switched off, until its mod
    is ticked and saved. Without it, a plugin keeps the state it had."""
    progress = ensure(progress)
    mods_dir = Path(mods_dir)
    needs_game = bool(package.plugins or package.loader)
    if needs_game and game_root is None:
        raise GetModsError(
            f"{package.name} puts a plugin in the game folder, and the manager does not know where "
            "that is yet. Set it with Tools > Set game folder, then try again."
        )
    if needs_game and not win64(game_root).is_dir():
        raise GetModsError(f"There is no {Path(*WIN64)} folder in {game_root} - is that the game folder?")
    state = loader_state(game_root) if needs_game else ""
    if package.loader and state == "foreign":
        raise GetModsError(
            f"There is already a {LOADER} in {win64(game_root)} that is not the LiD Plugin Loader - "
            "another mod's, perhaps. It was left alone. Move it out of the way first if you want the "
            "loader there."
        )
    if package.plugins and not package.loader and state != "ours":
        raise GetModsError(f"{package.name} needs the LiD Plugin Loader, which is not installed yet.")

    done: list[str] = []
    progress.stage(f"Installing {package.name} {package.version}...", 0, 100)
    for mod in package.mods:
        destination = mods_dir / mod
        source = package.folder / "mods" / mod
        if destination.exists():
            # the old copy waits next to the download, not in the mods folder,
            # where a rescan would take it for a second copy of the mod
            aside = package.folder.parent / "replaced" / mod
            aside.parent.mkdir(parents=True, exist_ok=True)
            if aside.exists():
                shutil.rmtree(aside)
            _retry(lambda: os.replace(destination, aside))
            try:
                shutil.copytree(source, destination)
            except BaseException:
                shutil.rmtree(destination, ignore_errors=True)
                os.replace(aside, destination)
                raise
            shutil.rmtree(aside, ignore_errors=True)
            done.append(f"updated the mod {mod}")
        else:
            mods_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, destination)
            done.append(f"added the mod {mod}")
    if package.loader:
        target = win64(game_root) / LOADER
        _put_file(package.folder / LOADER, target)
        (win64(game_root) / PLUGINS).mkdir(exist_ok=True)
        if state == "ours":
            done.append(f"updated the loader, {target}")
        elif state == "old-fighter":
            done.append(f"replaced the old Fighter Mod {LOADER} with the loader in {win64(game_root)}")
        else:
            done.append(f"put the loader, {LOADER}, in {win64(game_root)}")
    for dll in package.plugins:
        folder = win64(game_root) / PLUGINS
        folder.mkdir(exist_ok=True)
        loaded, parked = folder / dll, folder / (dll + OFF)
        follows = switched_on is not None and dll.lower() in package.named
        if follows:
            on = dll.lower() in switched_on
        else:
            on = loaded.is_file() or not parked.is_file()   # switched off: the update stays off
        target, other = (loaded, parked) if on else (parked, loaded)
        _put_file(package.folder / PLUGINS / dll, target)
        if other.is_file():
            _retry(lambda: other.unlink())          # the old copy, of the other kind
        if on:
            done.append(f"put {dll} in {folder}")
        elif follows:
            done.append(f"put {dll} in {folder}, switched off ({parked.name}) until its mod is "
                        "ticked and saved")
        else:
            done.append(f"put {dll} in {folder}, still switched off ({parked.name})")
        for old in package.replaces:
            if (folder / old).is_file():
                _retry(lambda: (folder / old).unlink())
                done.append(f"removed {old} (its old name) from {folder}")
    return done


def _put_file(source: Path, target: Path) -> None:
    """Copy next to the target, then swap it in. The game holds a plugin it
    has loaded, so a running game makes this fail - and says so."""
    partial = target.with_name(target.name + ".new")
    shutil.copy2(source, partial)
    try:
        _retry(lambda: os.replace(partial, target))
    except PermissionError as exc:
        partial.unlink(missing_ok=True)
        raise GetModsError(
            f"{target.name} could not be replaced - is the game running? Close it and try again."
        ) from exc


def _retry(action, tries: int = 12, delay: float = 0.25) -> None:
    for attempt in range(tries):
        try:
            action()
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(delay)
