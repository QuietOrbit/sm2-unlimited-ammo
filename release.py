"""Package Space Marine Power Tools for Nexus Mods.

    python release.py

Builds the paks from your installed game, then writes to dist/:
    SMPT-<version>.zip          main file (FOMOD installer + manual folders)
    SMPT-Patcher-<version>.zip  optional file (rebuild after a game patch)
    nexus_description.txt       page text to paste into Nexus (BBCode)

Bump VERSION for every upload.
"""
import itertools
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import build_mod as b
import smpt

VERSION = "2.0.0"
GAME_VERSION = "15.2"  # game patch this release was tested on
AUTHOR = "QuietOrbit"  # Nexus username
MOD_NAME = "Space Marine Power Tools"
NEXUS_URL = "https://www.nexusmods.com/warhammer40000spacemarine2/mods/626"

TEMPLATES = b.HERE / "release"
MANUAL = "Manual install"

# (flag set when picked, name, description)
TOOLS = [
    ("ammo_on", "Infinite ammo", "Reserve ammo never runs out. A second screen picks whether magazines empty."),
    ("grenades", "Unlimited grenades", "Frag, krak and shock grenades refill about half a second after each throw."),
    ("spread_on", "Perfect accuracy", "Your weapons' bullet spread shrinks. A second screen picks how far."),
    ("invulnerable", "Invulnerable", "You take no damage from enemies, explosions, or teammates."),
    ("damage_on", "Bonus damage", "Your firearm and melee damage rises. A second screen picks how far."),
    ("knockback", "Immovable", "Enemy attacks no longer push or stagger you, and your own grenades and explosions stop pushing and hurting you."),
    ("unlock_weapons", "Unlock all weapon versions", "Every weapon version unlocks without spending experience, money, or blueprint data."),
    ("unlock_skins", "Unlock weapon skins", "Skins earned from the honor shop, horde mode, missions, and the research center unlock. DLC and Twitch skins stay locked."),
]

# (step name, flag that shows the step, flag it sets, [(label, value, description)])
LEVEL_STEPS = [
    ("Infinite ammo mode", "ammo_on", "ammo",
     [("Unlimited reserve", "reserve", "Reserve ammo never runs out. You still reload."),
      ("No reload", "no-reload", "Bottomless magazines. You never reload.")]),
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
    out.append((smpt.ABILITIES, [("grenades", "on")], smpt.options(grenades=True)))
    out.append((smpt.WEAPON_UNLOCK, [("unlock_weapons", "on")], smpt.options(unlock_weapons=True)))
    out.append((smpt.SKIN_UNLOCK, [("unlock_skins", "on")], smpt.options(unlock_skins=True)))
    for invulnerable, damage in itertools.product([False, True], [None, *smpt.DAMAGE_LEVELS]):
        if invulnerable or damage is not None:
            flags = [*([("invulnerable", "on")] if invulnerable else []),
                     *([("damage", f"{damage:g}")] if damage is not None else [])]
            out.append((smpt.DIFFICULTY, flags, smpt.options(invulnerable=invulnerable, damage=damage)))
    return out


def pak_path(family: str, pak: str) -> str:
    return f"{MANUAL}\\{family}\\{pak}"


def plugin(name: str, desc: str, flag: tuple[str, str], default: str = "Optional") -> str:
    return f"""
          <plugin name="{escape(name)}">
            <description>{escape(desc)}</description>
            <conditionFlags><flag name="{flag[0]}">{flag[1]}</flag></conditionFlags>
            <typeDescriptor><type name="{default}"/></typeDescriptor>
          </plugin>"""


def flag_dependencies(flags: list[tuple[str, str]]) -> str:
    return "".join(f'<flagDependency flag="{flag}" value="{value}"/>' for flag, value in flags)


def module_config(paks: dict[tuple[str, tuple], str]) -> str:
    """The installer. paks maps (family, flags) to the pak file for that combination.

    Step one is a pick-at-least-one list of tools, so nothing can be installed empty. Tools with
    levels get a follow-up step that only appears when the tool was picked. Every combination
    in a family installs to the same file name, and the pattern that matches the most flags has
    the highest priority, so exactly one pak per family ends up in the game.
    """
    tools = "".join(plugin(name, desc, (flag, "on")) for flag, name, desc in TOOLS)
    steps = f"""
    <installStep name="Choose your tools">
      <optionalFileGroups order="Explicit">
        <group name="Tools (pick at least one)" type="SelectAtLeastOne">
          <plugins order="Explicit">{tools}
          </plugins>
        </group>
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


def info_xml() -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<fomod>
  <Name>{escape(MOD_NAME)}</Name>
  <Author>{escape(AUTHOR)}</Author>
  <Version>{VERSION}</Version>
  <Website>{escape(NEXUS_URL)}</Website>
  <Description>A set of options for Space Marine 2: infinite ammo, unlimited grenades, perfect accuracy, invulnerability, bonus damage, no knockback, and weapon unlocks. Works on game patch {GAME_VERSION}.</Description>
</fomod>
"""


def fill(template: str) -> str:
    author_line = f"by {AUTHOR}\n" if AUTHOR else ""
    return (template.replace("{version}", VERSION).replace("{game_version}", GAME_VERSION)
            .replace("{author_line}", author_line))


OVERHAUL_README = """SPACE MARINE POWER TOOLS {version} - built on top of {overhaul}

PERSONAL BUILD. These paks contain Astartes Overhaul's files with this mod's
changes applied. Do not upload them anywhere without the Overhaul author's
permission.

Contents
  SMPT-{version}-Overhaul.zip   FOMOD installer zip (Vortex / MO2), ready for upload once allowed
  Manual install                the same paks, loose

They must be listed ABOVE {overhaul} in pak_config.yaml. The installer
zip does not set that order, so after installing check pak_config.yaml, or
use the one-step install from the project folder instead:

  python smpt.py

That rebuilds from your current game and Overhaul files, lists the paks above
Overhaul, and is the safest option after any game or Overhaul update.
"""


def build_paks(source_pak: Path, base_pak: Path | None, root: Path) -> dict[tuple[str, tuple], str]:
    """Build every combination into root/Manual install/<family>/. Returns the installer's pak table."""
    paks = {}
    for family, flags, opts in combinations():
        (names, _) = smpt.build(source_pak, base_pak, opts, root / MANUAL / family, descriptive=True)
        assert len(names) == 1, names
        paks[(family, tuple(flags))] = names[0]
    return paks


def write_main_zip(path: Path, paks: dict[tuple[str, tuple], str], paks_dir: Path, readme: str) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("fomod/info.xml", info_xml())
        z.writestr("fomod/ModuleConfig.xml", module_config(paks))
        for family, pak in sorted({(family, pak) for (family, _), pak in paks.items()}):
            z.write(paks_dir / MANUAL / family / pak, f"{MANUAL}/{family}/{pak}")
        z.writestr("README.txt", readme)


def main() -> int:
    game = b.find_game()
    if game is None:
        print("Couldn't find Space Marine 2 through Steam.")
        return 1
    source_pak = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"

    readme = fill((TEMPLATES / "README.txt").read_text(encoding="utf-8")).replace("\n", "\r\n")

    # Personal build on top of Astartes Overhaul. Not for upload without the author's permission.
    overhaul = b.find_overhaul(game / "client_pc" / "root" / "mods")
    if overhaul:
        folder = b.DIST / "SMPT-Overhaul"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        paks = build_paks(source_pak, overhaul, folder)
        write_main_zip(folder / f"SMPT-{VERSION}-Overhaul.zip", paks, folder, readme)
        (folder / "README.txt").write_text(OVERHAUL_README.format(version=VERSION, overhaul=overhaul.name),
                                           encoding="utf-8", newline="\r\n")
        print(f"wrote {folder} (built on {overhaul.name})")

    b.DIST.mkdir(exist_ok=True)
    main_zip = b.DIST / f"SMPT-{VERSION}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        paks = build_paks(source_pak, None, Path(tmp))
        write_main_zip(main_zip, paks, Path(tmp), readme)
    print(f"wrote {main_zip} ({len(paks)} paks)")

    patcher_zip = b.DIST / f"SMPT-Patcher-{VERSION}.zip"
    with zipfile.ZipFile(patcher_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(b.HERE / "smpt.py", "SMPT-Patcher/smpt.py")
        z.write(b.HERE / "build_mod.py", "SMPT-Patcher/build_mod.py")
        bat = (TEMPLATES / "Run_Patcher.bat").read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
        z.writestr("SMPT-Patcher/Run_Patcher.bat", bat)
        z.writestr("SMPT-Patcher/README.txt", readme)
    print(f"wrote {patcher_zip}")

    desc = b.DIST / "nexus_description.txt"
    desc.write_text(fill((TEMPLATES / "nexus_description.txt").read_text(encoding="utf-8")), encoding="utf-8")
    print(f"wrote {desc}")
    if not AUTHOR:
        print("note: AUTHOR is blank in release.py - set it to your Nexus username before uploading")
    return 0


if __name__ == "__main__":
    sys.exit(main())
