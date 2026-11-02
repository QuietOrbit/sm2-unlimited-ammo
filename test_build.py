"""Checks the patched game data against the real files from your install.

    python test_build.py
"""
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import builtins
import contextlib
import io
import xml.etree.ElementTree as ET

import build_mod as b
import release
import smpt


def grenade_blocks(text: str) -> dict[str, str]:
    lines = text.split("\r\n")
    blocks = {}
    for name in b.GRENADES:
        start = lines.index(f"   {name}   =   {{")
        end = lines.index("   }", start)
        blocks[name] = "\r\n".join(lines[start:end + 1])
    return blocks


def check_load_order() -> list[str]:
    """Earlier pak_config.yaml entries win, so a build on top of Overhaul must be listed above it."""
    config = ("- pak: other.pak\n  disabled: false\n"
              "- pak: wa_astartes_15_2.pak\n  disabled: false\n"
              "- pak: later.pak\n  disabled: false\n")
    order = lambda mods: re.findall(r"- pak: (\S+)", (mods / "pak_config.yaml").read_text())
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        mods = Path(tmp)
        (mods / "pak_config.yaml").write_text(config)
        b.set_installed(mods, [b.PAK_RESERVE, b.PAK_GRENADES], above="wa_astartes_15_2.pak")
        got = order(mods)
        if got != ["other.pak", b.PAK_RESERVE, b.PAK_GRENADES, "wa_astartes_15_2.pak", "later.pak"]:
            failures.append(f"build on Overhaul not listed above it: {got}")
        # Reinstalling must move existing entries, not duplicate them.
        b.set_installed(mods, [b.PAK_RESERVE], above="wa_astartes_15_2.pak")
        if order(mods).count(b.PAK_RESERVE) != 1 or b.PAK_GRENADES in order(mods):
            failures.append(f"reinstall left stale entries: {order(mods)}")
        (mods / "pak_config.yaml").write_text(config)
        b.set_installed(mods, [b.PAK_RESERVE])
        if order(mods)[-1] != b.PAK_RESERVE:
            failures.append(f"vanilla build not listed last: {order(mods)}")
    return failures


def check_weapon_patches(game: Path) -> list[str]:
    """Heat is gone and the launcher has a reserve, in the game's own data."""
    failures = []
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with zipfile.ZipFile(source) as z:
        for name in b.AMMO_FILES:
            text = z.read(name).decode("utf-8")
            patched, _ = b.patch_launcher_ammo(b.patch_overheat(text)[0])
            lines = patched.split("\r\n")
            if len(lines) < len(text.split("\r\n")):
                failures.append(f"{name}: lines were lost")
            for i, line in enumerate(lines):
                if re.match(r"\s*value   =   [^0\s]", line) and '"HeatPercentPerShot"' in lines[i + 1]:
                    failures.append(f"{name}:{i + 1}: still builds heat per shot")
                if re.search(r"continuousHeatingSpeed   =   [1-9]|(OverheatAffectingShooting|ForbiddenWhileOverheated)   =   True", line):
                    failures.append(f"{name}:{i + 1}: heat still matters: {line.strip()}")
                if b.LAUNCHER_POOL.match(line) and lines[i + 1].strip() != "maxAmount   =   999":
                    failures.append(f"{name}:{i + 1}: launcher reserve not set")
    return failures


def changed_blocks(original: str, patched: str) -> set[str]:
    """Top-level names of the blocks whose lines differ. Needs the patch to keep line counts."""
    before, after = original.split("\r\n"), patched.split("\r\n")
    if len(before) != len(after):
        return {"<line count changed>"}
    block, changed = None, set()
    for a, c in zip(before, after):
        top = smpt.TOP_LEVEL.match(a)
        if top:
            block = top.group("name")
        if a != c:
            changed.add(block)
    return changed


def check_smpt(game: Path) -> list[str]:
    """Each SMPT option changes what it should and leaves the rest of the game's data alone."""
    failures = []
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with zipfile.ZipFile(source) as z:
        read = lambda name: z.read(name).decode("utf-8")
        firearms = {name: read(name) for name in b.AMMO_FILES}
        abilities, damagers, difficulty = read(b.ABILITY_FILE), read(smpt.DAMAGER_FILE), read(smpt.DIFFICULTY_FILE)

    for name, text in firearms.items():
        zeroed, _ = smpt.patch_spread(text, 0)
        for block in changed_blocks(text, zeroed):
            if not smpt.PLAYER_WEAPON.match(block):
                failures.append(f"{name}: spread changed enemy weapon {block}")
        for line in zeroed.split("\r\n"):
            m = smpt.SPREAD_VALUE.match(line)
            if m and float(m.group("value")) != 0 and smpt.PLAYER_WEAPON.match(name.rsplit("/", 1)[-1]):
                failures.append(f"{name}: spread left in place: {line.strip()}")
        half, _ = smpt.patch_spread(text, 50)
        if half in (text, zeroed):
            failures.append(f"{name}: --spread 50 should sit between normal and zero")

    patched, _ = smpt.patch_abilities(abilities)
    touched = changed_blocks(abilities, patched)
    if not touched or not all(t.startswith("ability_") for t in touched):
        failures.append(f"abilities: unexpected blocks changed: {sorted(touched)}")
    # Abilities that drain energy while active can only end by running dry, so they stay stock.
    drained = {"ability_camouflage", "ability_barrier", "ability_rage", "ability_siege_barrier"}
    if touched & drained:
        failures.append(f"abilities: changed abilities that must be able to drain: {sorted(touched & drained)}")
    if not {"ability_jetpack_pve", "ability_shoulder_gun_bolter"} <= touched:
        failures.append("abilities: stopped patching the abilities that don't drain")

    patched, _ = smpt.patch_knockback(damagers)
    if patched == damagers:
        failures.append("knockback: nothing changed")
    stray = set()
    group = damager = None
    for before, after in zip(damagers.split("\r\n"), patched.split("\r\n")):
        top = smpt.TOP_LEVEL.match(before)
        if top:
            group, damager = top.group("name"), None
        named = smpt.DAMAGER.match(before)
        if named:
            damager = named.group("name")
        if before != after and group not in smpt.ENEMY_DAMAGER_GROUPS and damager not in smpt.ENEMY_DAMAGERS:
            stray.add((group, damager))
    if stray:
        failures.append(f"knockback: changed damagers outside the enemy ones: {sorted(stray, key=str)}")

    with zipfile.ZipFile(source) as z:
        melee = {n: z.read(n).decode("utf-8") for n in z.namelist() if smpt.ENEMY_MELEE_FILE.match(n)}
    player_melee = [n for n in zipfile.ZipFile(source).namelist()
                    if "melee_weapon_descs/melee_" in n and n.endswith(".sso")]
    if len(melee) < 20 or any(smpt.ENEMY_MELEE_FILE.match(n) for n in player_melee):
        failures.append(f"enemy melee: file match is off ({len(melee)} files)")
    for name, text in melee.items():
        patched, _ = smpt.patch_enemy_melee(text)
        if len(patched.split("\r\n")) != len(text.split("\r\n")):
            failures.append(f"{name}: lines were lost")
        if re.search(r"(canKnockback|shouldForceHeavyHit)   =   True|(impulse|heavyHitDmgPercent|heavyHitDamage)   =   [1-9.]", patched):
            failures.append(f"{name}: knockback or stagger left in place")

    patched, _ = smpt.patch_self_damage(damagers)
    group = None
    for before, after in zip(damagers.split("\r\n"), patched.split("\r\n")):
        top = smpt.TOP_LEVEL.match(before)
        if top:
            group = top.group("name")
        if smpt.SELF_DAMAGE.match(after) and group not in smpt.PVP_DAMAGER_GROUPS:
            failures.append(f"self-damage: still on in {group}")
        if group in smpt.PVP_DAMAGER_GROUPS and before != after:
            failures.append("self-damage: changed a PvP damager")
    for name in (b.AMMO_FILES[0],):
        weapons, _ = smpt.patch_self_damage(firearms[name])
        if "canDamageSelf   =   True" in weapons or len(weapons.split("\r\n")) != len(firearms[name].split("\r\n")):
            failures.append(f"{name}: self-damage patch left True flags or lost lines")

    pve = firearms[b.AMMO_FILES[0]]
    patched, _ = smpt.patch_enemy_shots(pve)
    touched = changed_blocks(pve, patched)
    if not touched or not all(smpt.ENEMY_WEAPON.match(t) for t in touched):
        failures.append(f"enemy shots: changed weapons that aren't enemy ones: {sorted(touched)}")

    patched, presets = smpt.patch_damage_taken(difficulty)
    added = len(patched.split("\r\n")) - len(difficulty.split("\r\n"))
    kinds = smpt.damage_taken_types(difficulty)
    for needed in ("SELF_EXPLOSIVE_DAMAGE_SENSITIVITY", "FRIENDLY_FIRE_EXPLOSIVE_SENSITIVITY", "FIREARM_DAMAGE_SENSITIVITY"):
        if needed not in kinds:
            failures.append(f"invulnerable: {needed} not covered")
    if added != presets * len(kinds) * 5:
        failures.append(f"invulnerable: {added} lines added for {presets} presets")
    if patched.split("customDifficultyPresets")[1] != difficulty.split("customDifficultyPresets")[1]:
        failures.append("invulnerable: changed the custom (PvP) presets")
    if patched.count("{") != patched.count("}") or patched.count("[") != patched.count("]"):
        failures.append("invulnerable: unbalanced brackets")

    doubled, presets = smpt.patch_damage_dealt(difficulty, 200)
    added = len(doubled.split("\r\n")) - len(difficulty.split("\r\n"))
    if added != presets * len(smpt.DAMAGE_DEALT) * 5:
        failures.append(f"damage: {added} lines added for {presets} presets")
    if doubled.count("bonus   =   100\r\n") - difficulty.count("bonus   =   100\r\n") != presets * len(smpt.DAMAGE_DEALT):
        failures.append("damage: 200% should add +100 to each damage type in each preset")
    if doubled.split("customDifficultyPresets")[1] != difficulty.split("customDifficultyPresets")[1]:
        failures.append("damage: changed the custom (PvP) presets")
    both, _ = smpt.patch_damage_dealt(patched, 200)
    if len(both.split("\r\n")) != len(patched.split("\r\n")) + presets * len(smpt.DAMAGE_DEALT) * 5:
        failures.append("damage: doesn't stack cleanly with --invulnerable")
    return failures


def check_unlocks(game: Path) -> list[str]:
    """The unlock options clear what they should and leave paid-content locks and the rest alone."""
    failures = []
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with zipfile.ZipFile(source) as z:
        mastery, looks = z.read(smpt.MASTERY_FILE).decode("utf-8"), z.read(smpt.APPEARANCE_FILE).decode("utf-8")

    patched, n = smpt.patch_unlock_weapons(mastery)
    if re.search(r"(requiredExperience|requiredBlueprintData|moneyCost|blueprintDataToMaster)   =   [1-9.]", patched):
        failures.append("unlock weapons: a requirement or cost is still above zero")
    if "honorShopLock" in patched:
        failures.append("unlock weapons: honor shop locks left in place")
    kept = lambda text: [l for l in text.split("\r\n") if not re.search(
        r"requiredExperience|requiredBlueprintData|moneyCost|blueprintDataToMaster|honorShopLock|requiredItemUid|HonorShopLockReason", l)
        and l.strip() != "}"]
    if kept(patched) != kept(mastery):
        failures.append("unlock weapons: changed lines outside the requirements and locks")
    if patched.count("{") != patched.count("}") or patched.count("[") != patched.count("]"):
        failures.append("unlock weapons: unbalanced brackets")

    patched, n = smpt.patch_unlock_skins(looks)
    for lock in smpt.EARNED_SKIN_LOCKS:
        if f"{lock}   =   {{" in patched:
            failures.append(f"unlock skins: {lock} left in place")
    for paid in ("requiredDlcLock", "prosEntitlementLock"):
        if patched.count(f"{paid}   =   {{") != looks.count(f"{paid}   =   {{") or not looks.count(paid):
            failures.append(f"unlock skins: {paid} count changed, paid content must stay locked")
    if patched.count("{") != patched.count("}") or patched.count("[") != patched.count("]"):
        failures.append("unlock skins: unbalanced brackets")
    return failures


def check_guided() -> list[str]:
    """The guided install asks again until something is chosen, and maps answers to options."""
    failures = []
    real_input = builtins.input
    try:
        # Everything off, then (second round) ammo=bottomless, grenades=y, rest left blank.
        answers = iter([""] * 8 + ["b", "y"] + [""] * 6)
        builtins.input = lambda *_: next(answers)
        with contextlib.redirect_stdout(io.StringIO()):
            opts = smpt.guided()
    finally:
        builtins.input = real_input
    if (opts.ammo, opts.grenades, opts.spread, opts.damage) != ("no-reload", True, None, None):
        failures.append(f"guided: unexpected options {vars(opts)}")
    if smpt.chosen(smpt.options()):
        failures.append("chosen: empty options should not count")
    return failures


def check_installer() -> list[str]:
    """The installer XML is well formed, forces a choice, and every pak combination is reachable."""
    failures = []
    combos = release.combinations()
    paks = {(family, tuple(flags)): f"{family}_{i}.pak" for i, (family, flags, _) in enumerate(combos)}
    root = ET.fromstring(release.module_config(paks))
    first = root.find("installSteps/installStep")
    if first.find("optionalFileGroups/group").get("type") != "SelectAtLeastOne":
        failures.append("installer: first step doesn't require at least one tool")
    if len(first.findall("optionalFileGroups/group/plugins/plugin")) != len(release.TOOLS):
        failures.append("installer: tool list doesn't match release.TOOLS")
    patterns = root.findall("conditionalFileInstalls/patterns/pattern")
    if len(patterns) != len(combos):
        failures.append(f"installer: {len(patterns)} patterns for {len(combos)} combinations")

    # Flags the tool and level screens can set.
    settable = {(f.get("name"), f.text) for f in root.iter("flag")}
    for pattern in patterns:
        deps = {(d.get("flag"), d.get("value")) for d in pattern.iter("flagDependency")}
        if not deps <= settable:
            failures.append(f"installer: pattern waits for flags nothing sets: {sorted(deps - settable)}")
    # Each combination of picks must match exactly one pattern per family, the most specific one.
    for family, flags, _ in combos:
        picked = set(flags)
        matching = [(len(p.findall("dependencies/flagDependency")), p.find("files/file").get("destination"))
                    for p in patterns
                    if {(d.get("flag"), d.get("value")) for d in p.iter("flagDependency")} <= picked]
        best = max(n for n, _ in matching)
        if [d for n, d in matching if n == best] != [f"SMPT_{family}.pak"] or best != len(flags):
            failures.append(f"installer: {family} {sorted(picked)} doesn't resolve to its own pak")
    for step, _, _, levels in release.LEVEL_STEPS:
        node = next(s for s in root.findall("installSteps/installStep") if s.get("name") == step)
        if node.find("optionalFileGroups/group").get("type") != "SelectExactlyOne" or node.find("visible") is None:
            failures.append(f"installer: {step} should be a conditional pick-one step")
    return failures


def check_builds(game: Path) -> list[str]:
    """Built paks only hold files their options edited, one family per pak."""
    failures = []
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        everything = smpt.options(ammo="no-reload", grenades=True, spread=0,
                                  invulnerable=True, damage=200, no_knockback=True,
                                  unlock_weapons=True, unlock_skins=True)
        paks, _ = smpt.build(source, None, everything, out)
        if paks != ["SMPT_Combat.pak", "SMPT_Abilities.pak", "SMPT_Difficulty.pak",
                    "SMPT_WeaponUnlock.pak", "SMPT_SkinUnlock.pak"]:
            failures.append(f"build: unexpected paks {paks}")
        owned = {}
        for pak in paks:
            for name in zipfile.ZipFile(out / pak).namelist():
                if name.endswith(".sso"):
                    owned.setdefault(name, []).append(pak)
        shared = {n: p for n, p in owned.items() if len(p) > 1}
        if shared:
            failures.append(f"build: files in more than one pak: {shared}")
        for pak, expected in (("SMPT_Abilities.pak", {b.ABILITY_FILE}), ("SMPT_Difficulty.pak", {smpt.DIFFICULTY_FILE})):
            names = {n for n in zipfile.ZipFile(out / pak).namelist() if n.endswith(".sso")}
            if names != expected:
                failures.append(f"build: {pak} holds {sorted(names)}")

        # Knockback alone must not ship the perk library it never edits.
        paks, _ = smpt.build(source, None, smpt.options(no_knockback=True), out)
        if b.AMMO_FILES[1] in zipfile.ZipFile(out / paks[0]).namelist():
            failures.append("build: immovable shipped firearm_modificators_library it didn't change")
        paks, _ = smpt.build(source, None, smpt.options(spread=50, damage=150), out, descriptive=True)
        if paks != ["SMPT_Combat_Spread50.pak", "SMPT_Difficulty_Damage150.pak"]:
            failures.append(f"build: unexpected descriptive names {paks}")
    return failures


def main() -> int:
    game = b.find_game()
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with zipfile.ZipFile(source) as z:
        original = z.read(b.ABILITY_FILE).decode("utf-8")
    patched = b.patch_grenades(original)
    failures = []

    for name, block in grenade_blocks(patched).items():
        orig_block = grenade_blocks(original)[name]
        # Pickup visuals spawn one model per charge, so charges must stay a small finite pool.
        if "AbilityResourceInfiniteDesc" in block:
            failures.append(f"{name}: uses the infinite resource (crashes pickup visuals)")
        if '"CHARGES"' not in block:
            failures.append(f"{name}: no longer charge-based")
        for key in ("maxCharges", "startingCharges"):
            if re.findall(rf"{key}   =   \d+", block) != re.findall(rf"{key}   =   \d+", orig_block):
                failures.append(f"{name}: {key} changed")
        if '"EnergyTimerRegen"' not in block:
            failures.append(f"{name}: no timer refill")
        if '"EnergyCraftPointsSimpleRegen"' not in block:
            failures.append(f"{name}: lost ammo-crate refill")
        if block.count("{") != block.count("}"):
            failures.append(f"{name}: unbalanced braces")

    # Nothing outside the grenade blocks may change.
    strip = lambda t: [l for l in t.split("\r\n")]
    outside_orig = original
    outside_new = patched
    for name in b.GRENADES:
        outside_orig = outside_orig.replace(grenade_blocks(original)[name], "")
        outside_new = outside_new.replace(grenade_blocks(patched)[name], "")
    if strip(outside_orig) != strip(outside_new):
        failures.append("lines outside the grenade blocks changed")

    failures += check_load_order()
    failures += check_weapon_patches(game)
    failures += check_smpt(game)
    failures += check_unlocks(game)
    failures += check_guided()
    failures += check_installer()
    failures += check_builds(game)

    for f in failures:
        print("FAIL", f)
    print("all checks passed" if not failures else f"{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
