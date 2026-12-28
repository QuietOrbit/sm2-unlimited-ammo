"""Package Space Marine Power Tools for Nexus Mods.

    python release.py

Builds the paks from your installed game, then writes to dist/:
    SMPT-<version>.zip          main file (FOMOD installer + manual folders)
    SMPT-Patcher-<version>.zip  optional file (rebuild after a game patch)
    nexus_description.txt       page text to paste into Nexus (BBCode)

Bump VERSION for every upload.
"""
import argparse
import itertools
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import build_mod as b
import smpt

VERSION = "3.0.0"
GAME_VERSION = "16.0"  # game patch this release was tested on
OVERHAUL_VERSION = "15.2"  # Astartes Overhaul version the bundled support is built on
AUTHOR = "QuietOrbit"  # Nexus username
MOD_NAME = "Space Marine Power Tools"
NEXUS_URL = "https://www.nexusmods.com/warhammer40000spacemarine2/mods/626"

TEMPLATES = b.HERE / "release"
MANUAL = "Manual install"

# (flag set when picked, name, description)
TOOLS = [
    ("ammo_on", "Infinite ammo", "Reserve ammo never runs out. A second screen picks whether magazines empty."),
    ("grenades", "Unlimited grenades", "Frag, krak and shock grenades refill about half a second after each throw."),
    ("consumables", "Unlimited consumables", "Healing injectors, combat stimulants, steroids, prometium cans, melta charges, and buff crates refill about half a second after each use."),
    ("recharge_on", "Faster ability recharge", "Class abilities such as the jetpack, camouflage, and rage recharge faster. A second screen picks how much."),
    ("spread_on", "Perfect accuracy", "Your weapons' bullet spread shrinks. A second screen picks how far."),
    ("invulnerable", "Invulnerable", "You take no damage from enemies, explosions, or teammates."),
    ("damage_on", "Bonus damage", "Your firearm and melee damage rises. A second screen picks how far."),
    ("knockback", "Immovable", "Enemy attacks no longer push or stagger you, and your own grenades and explosions stop pushing and hurting you."),
    ("unlock_weapons", "Unlock all weapon versions", "Every weapon version unlocks without spending experience, money, or blueprint data, and heroic versions cost no honor."),
    ("unlock_skins", "Unlock weapon skins", "Skins earned from the honor shop, horde mode, missions, and the research center unlock. DLC and Twitch skins stay locked."),
    ("unlock_perks", "Unlock weapon perks", "Every weapon perk is free, and both perks in an exclusive pair can be taken."),
]

# (step name, flag that shows the step, flag it sets, [(label, value, description)])
LEVEL_STEPS = [
    ("Infinite ammo mode", "ammo_on", "ammo",
     [("Unlimited reserve", "reserve", "Reserve ammo never runs out. You still reload."),
      ("No reload", "no-reload", "Bottomless magazines. You never reload.")]),
    ("Ability recharge speed", "recharge_on", "recharge",
     [("Twice as fast", "2x", "Abilities recharge in half the time."),
      ("Five times as fast", "5x", "Abilities recharge in a fifth of the time."),
      ("A few seconds", "fast", "Abilities refill in about 3 seconds.")]),
    ("Perfect accuracy level", "spread_on", "spread",
     [("Half spread", "50", "Bullet spread is cut to half of normal."),
      ("No spread", "0", "Every shot goes exactly where the reticle points.")]),
    ("Bonus damage level", "damage_on", "damage",
     [("150%", "150", "Your damage is one and a half times normal."),
      ("200%", "200", "Your damage is double."),
      ("300%", "300", "Your damage is triple.")]),
]


def combinations() -> list[tuple[str, list[tuple[str, str]], "smpt.argparse.Namespace"]]:
    """Every pak the installer can choose between, as (family, flags that select it, options)."""
    out = []
    for ammo, spread, kb in itertools.product([None, *smpt.AMMO_MODES], [None, *smpt.SPREAD_LEVELS], [False, True]):
        if ammo or spread is not None or kb:
            flags = [*([("ammo", ammo)] if ammo else []),
                     *([("spread", f"{spread:g}")] if spread is not None else []),
                     *([("knockback", "on")] if kb else [])]
            out.append((smpt.COMBAT, flags, smpt.options(ammo=ammo, spread=spread, no_knockback=kb)))
    for grenades, consumables, recharge in itertools.product([False, True], [False, True], [None, *smpt.RECHARGE_LEVELS]):
        if grenades or consumables or recharge:
            flags = [*([("grenades", "on")] if grenades else []), *([("consumables", "on")] if consumables else []),
                     *([("recharge", recharge)] if recharge else [])]
            out.append((smpt.ABILITIES, flags, smpt.options(grenades=grenades, consumables=consumables, recharge=recharge)))
    out.append((smpt.WEAPON_UNLOCK, [("unlock_weapons", "on")], smpt.options(unlock_weapons=True)))
    out.append((smpt.SKIN_UNLOCK, [("unlock_skins", "on")], smpt.options(unlock_skins=True)))
    out.append((smpt.PERK_UNLOCK, [("unlock_perks", "on")], smpt.options(unlock_perks=True)))
    for invulnerable, damage in itertools.product([False, True], [None, *smpt.DAMAGE_LEVELS]):
        if invulnerable or damage is not None:
            flags = [*([("invulnerable", "on")] if invulnerable else []),
                     *([("damage", f"{damage:g}")] if damage is not None else [])]
            out.append((smpt.DIFFICULTY, flags, smpt.options(invulnerable=invulnerable, damage=damage)))
    return out


OVERHAUL_DIR = "Overhaul support"
# Overhaul-built paks outrank every vanilla pak, and among themselves the most specific wins.
OVERHAUL_PRIORITY = 100
OVERHAUL_OPTION = ("Astartes Overhaul support",
                   "Choose this if Astartes Overhaul is installed. Every option is installed as a version built on "
                   "Overhaul's own files, so both mods' changes are kept. After installing, the Space Marine Power "
                   "Tools paks must be listed above the Overhaul pak in pak_config.yaml. The README explains how.")


def pak_path(family: str, pak: str, folder: str = MANUAL) -> str:
    return f"{folder}\\{family}\\{pak}"


def plugin(name: str, desc: str, flag: tuple[str, str], default: str = "Optional") -> str:
    return f"""
          <plugin name="{escape(name)}">
            <description>{escape(desc)}</description>
            <conditionFlags><flag name="{flag[0]}">{flag[1]}</flag></conditionFlags>
            <typeDescriptor><type name="{default}"/></typeDescriptor>
          </plugin>"""


def flag_dependencies(flags: list[tuple[str, str]]) -> str:
    return "".join(f'<flagDependency flag="{flag}" value="{value}"/>' for flag, value in flags)


def module_config(paks: dict[tuple[str, tuple], str], overhaul_paks: dict[tuple[str, tuple], str] | None = None) -> str:
    """The installer. paks maps (family, flags) to the pak file for that combination.

    Step one is a pick-at-least-one list of tools, so nothing can be installed empty. Tools with
    levels get a follow-up step that only appears when the tool was picked. Every combination
    in a family installs to the same file name, and the pattern that matches the most flags has
    the highest priority, so exactly one pak per family ends up in the game.

    With overhaul_paks, step one also gets an optional Compatibility group. Picking it switches
    every combination to its Overhaul-built pak, which outranks the vanilla one.
    """
    tools = "".join(plugin(name, desc, (flag, "on")) for flag, name, desc in TOOLS)
    compatibility = ""
    if overhaul_paks:
        name, desc = OVERHAUL_OPTION
        compatibility = f"""
        <group name="Compatibility" type="SelectAny">
          <plugins order="Explicit">{plugin(name, desc, ("overhaul", "on"))}
          </plugins>
        </group>"""
    steps = f"""
    <installStep name="Choose your tools">
      <optionalFileGroups order="Explicit">
        <group name="Tools (pick at least one)" type="SelectAtLeastOne">
          <plugins order="Explicit">{tools}
          </plugins>
        </group>{compatibility}
      </optionalFileGroups>
    </installStep>"""
    for step, shown_by, flag, levels in LEVEL_STEPS:
        plugins = "".join(plugin(label, desc, (flag, value), "Recommended" if i == 0 else "Optional")
                          for i, (label, value, desc) in enumerate(levels))
        steps += f"""
    <installStep name="{escape(step)}">
      <visible>{flag_dependencies([(shown_by, "on")])}</visible>
      <optionalFileGroups order="Explicit">
        <group name="{escape(step)}" type="SelectExactlyOne">
          <plugins order="Explicit">{plugins}
          </plugins>
        </group>
      </optionalFileGroups>
    </installStep>"""

    patterns = ""
    for (family, flags), pak in sorted(paks.items(), key=lambda item: len(item[0][1])):
        patterns += f"""
      <pattern>
        <dependencies operator="And">{flag_dependencies(list(flags))}</dependencies>
        <files><file source="{escape(pak_path(family, pak))}" destination="SMPT_{family}.pak" priority="{len(flags)}"/></files>
      </pattern>"""
    for (family, flags), pak in sorted((overhaul_paks or {}).items(), key=lambda item: len(item[0][1])):
        patterns += f"""
      <pattern>
        <dependencies operator="And">{flag_dependencies([*flags, ("overhaul", "on")])}</dependencies>
        <files><file source="{escape(pak_path(family, pak, OVERHAUL_DIR))}" destination="SMPT_{family}.pak" priority="{OVERHAUL_PRIORITY + len(flags)}"/></files>
      </pattern>"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
        xsi:noNamespaceSchemaLocation="http://qconsulting.ca/fo3/ModConfig5.0.xsd">
  <moduleName>{escape(MOD_NAME)}</moduleName>
  <installSteps order="Explicit">{steps}
  </installSteps>
  <conditionalFileInstalls>
    <patterns>{patterns}
    </patterns>
  </conditionalFileInstalls>
</config>
"""


def info_xml(overhaul: bool = False) -> str:
    overhaul_note = ", with optional Astartes Overhaul support" if overhaul else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<fomod>
  <Name>{escape(MOD_NAME)}</Name>
  <Author>{escape(AUTHOR)}</Author>
  <Version>{VERSION}</Version>
  <Website>{escape(NEXUS_URL)}</Website>
  <Description>A set of options for Space Marine 2: infinite ammo, unlimited grenades, unlimited consumables, faster ability recharge, perfect accuracy, invulnerability, bonus damage, no knockback, and weapon unlocks{overhaul_note}. Works on game patch {GAME_VERSION}.</Description>
</fomod>
"""


OVERHAUL_NONE = """Astartes Overhaul replaces some of the same files, so the two mods conflict.
There is no compatible version at the moment."""

OVERHAUL_INSTALLER = """Astartes Overhaul replaces the same files as every option here, so the two
mods conflict unless Overhaul support is chosen. In the installer, tick
"Astartes Overhaul support" under Compatibility. Every option is then installed
as a version built on the files from Astartes Overhaul {overhaul}, so both mods'
changes are kept. Keep to that Overhaul version. These paks carry copies of
Overhaul's files, so they do not suit any other version.

For a manual install, copy the paks from the "Overhaul support" folders instead
of the "Manual install" folders.

LOAD ORDER. When two mods replace the same file, the one listed higher in
pak_config.yaml wins. The Space Marine Power Tools paks must therefore be
listed ABOVE the Overhaul pak, or none of these options will have any effect.
The installer cannot set this for you.

1. Open: <game folder>\\client_pc\\root\\mods\\pak_config.yaml
2. Move every "- pak: SMPT_..." entry (with its "disabled: false" line) above
   the "- pak: wa_astartes_..." entry.
3. If your mod manager has its own load order screen and overwrites this file,
   set the order there instead."""


def fill(template: str, section: str = OVERHAUL_NONE) -> str:
    """Fill a template. `section` is the Astartes Overhaul text for the README."""
    author_line = f"by {AUTHOR}\n" if AUTHOR else ""
    return (template.replace("{overhaul_section}", section.format(overhaul=OVERHAUL_VERSION))
            .replace("{overhaul_version}", OVERHAUL_VERSION).replace("{version}", VERSION)
            .replace("{game_version}", GAME_VERSION).replace("{author_line}", author_line))


def strip_overhaul(text: str) -> str:
    """The Nexus page text for a build that has no Overhaul support: those parts go, and the
    conflict line names Astartes Overhaul again."""
    def cut(start: str, stop: str) -> None:
        nonlocal text
        i = text.index(start)
        text = text[:i] + text[text.index(stop, i):]

    text = text.replace("\r\n", "\n")
    cut("[*]If you use Astartes Overhaul", "[/list]\nTo change")
    cut("[size=3][b]Astartes Overhaul support", "Each group of options")
    text = text.replace(" The Overhaul support versions replace the same files.", "")
    text = text.replace(" The bundled Astartes Overhaul support is still built on Overhaul {overhaul_version}.", "")
    text = text.replace("Known conflicts are Primarch – Power Fantasy and other infinite ammo mods.",
                        "Known conflicts are Astartes Overhaul, superfastshields, Primarch – Power Fantasy "
                        "and any infinite ammo mods.")
    start = text.index("[*]Added: Astartes Overhaul support")
    text = text[:start] + text[text.index("\n", start) + 1:]
    return text


def overhaul_version(pak: Path) -> str:
    """'15.2' for wa_astartes_15_2.pak, or the file name if it doesn't follow that pattern."""
    m = re.search(r"wa_astartes_(\d+)_(\d+)", pak.name)
    return f"{m.group(1)}.{m.group(2)}" if m else pak.name


def build_paks(source_pak: Path, base_pak: Path | None, root: Path, folder: str = MANUAL) -> dict[tuple[str, tuple], str]:
    """Build every combination into root/<folder>/<family>/. Returns the installer's pak table."""
    paks = {}
    for family, flags, opts in combinations():
        (names, _) = smpt.build(source_pak, base_pak, opts, root / folder / family, descriptive=True)
        assert len(names) == 1, names
        paks[(family, tuple(flags))] = names[0]
    return paks


def write_main_zip(path: Path, paks: dict[tuple[str, tuple], str], paks_dir: Path, readme: str,
                   overhaul_paks: dict[tuple[str, tuple], str] | None = None) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("fomod/info.xml", info_xml(bool(overhaul_paks)))
        z.writestr("fomod/ModuleConfig.xml", module_config(paks, overhaul_paks))
        for folder, table in ((MANUAL, paks), (OVERHAUL_DIR, overhaul_paks or {})):
            for family, pak in sorted({(family, pak) for (family, _), pak in table.items()}):
                z.write(paks_dir / folder / family / pak, f"{folder}/{family}/{pak}")
        z.writestr("README.txt", readme)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--overhaul", type=Path, metavar="PAK",
                    help=f"the wa_astartes pak (version {OVERHAUL_VERSION}) to build the Overhaul support paks from. "
                         "Without it the zip has no Compatibility option")
    args = ap.parse_args()
    game = b.find_game()
    if game is None:
        print("Couldn't find Space Marine 2 through Steam.")
        return 1
    source_pak = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    b.DIST.mkdir(exist_ok=True)
    if args.overhaul and overhaul_version(args.overhaul) != OVERHAUL_VERSION:
        print(f"{args.overhaul.name} is Overhaul {overhaul_version(args.overhaul)}, but OVERHAUL_VERSION is {OVERHAUL_VERSION}. "
              "Update OVERHAUL_VERSION in release.py if that is intended.")
        return 1

    main_zip = b.DIST / f"SMPT-{VERSION}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        paks = build_paks(source_pak, None, Path(tmp))
        overhaul_paks = build_paks(source_pak, args.overhaul, Path(tmp), OVERHAUL_DIR) if args.overhaul else None
        readme = fill((TEMPLATES / "README.txt").read_text(encoding="utf-8"),
                      OVERHAUL_INSTALLER if args.overhaul else OVERHAUL_NONE).replace("\n", "\r\n")
        write_main_zip(main_zip, paks, Path(tmp), readme, overhaul_paks)
    print(f"wrote {main_zip} ({len(paks)} paks" + (f" + {len(overhaul_paks)} Overhaul support paks)" if overhaul_paks else ")"))

    patcher_zip = b.DIST / f"SMPT-Patcher-{VERSION}.zip"
    with zipfile.ZipFile(patcher_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(b.HERE / "smpt.py", "SMPT-Patcher/smpt.py")
        z.write(b.HERE / "build_mod.py", "SMPT-Patcher/build_mod.py")
        bat = (TEMPLATES / "Run_Patcher.bat").read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
        z.writestr("SMPT-Patcher/Run_Patcher.bat", bat)
        z.writestr("SMPT-Patcher/README.txt",
                   fill((TEMPLATES / "README.txt").read_text(encoding="utf-8"), OVERHAUL_NONE).replace("\n", "\r\n"))
    print(f"wrote {patcher_zip}")

    desc = b.DIST / "nexus_description.txt"
    page = (TEMPLATES / "nexus_description.txt").read_text(encoding="utf-8")
    desc.write_text(fill(page if args.overhaul else strip_overhaul(page)), encoding="utf-8")
    print(f"wrote {desc}")
    if not args.overhaul:
        print("note: built without --overhaul, so the zip and the description have no Overhaul support")
    if not AUTHOR:
        print("note: AUTHOR is blank in release.py - set it to your Nexus username before uploading")
    return 0


if __name__ == "__main__":
    sys.exit(main())
