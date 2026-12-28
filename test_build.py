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

CRLF = chr(13) + chr(10)


def grenade_blocks(text: str, names: list[str] = b.GRENADES) -> dict[str, str]:
    lines = text.split("\r\n")
    blocks = {}
    for name in names:
        start = lines.index(f"   {name}   =   {{")
        end = lines.index("   }", start)
        blocks[name] = "\r\n".join(lines[start:end + 1])
    return blocks


def check_consumables(original: str) -> list[str]:
    """Consumables only gain a timer refill: charges, controllers and everything else stay stock."""
    failures = []
    patched = b.patch_grenades(original, smpt.CONSUMABLES)
    before, after = grenade_blocks(original, smpt.CONSUMABLES), grenade_blocks(patched, smpt.CONSUMABLES)
    for name in smpt.CONSUMABLES:
        if '"EnergyTimerRegen"' not in after[name]:
            failures.append(f"{name}: no timer refill")
        removed = [l for l in before[name].split(CRLF) if l not in after[name].split(CRLF)]
        if removed:
            failures.append(f"{name}: lines were removed {removed[:2]}")
        if after[name].count("{") != after[name].count("}"):
            failures.append(f"{name}: unbalanced braces")
    outside_orig, outside_new = original, patched
    for name in smpt.CONSUMABLES:
        outside_orig = outside_orig.replace(before[name], "")
        outside_new = outside_new.replace(after[name], "")
    if outside_orig != outside_new:
        failures.append("lines outside the consumable blocks changed")
    return failures


def check_unreloadable_clips(game: Path) -> list[str]:
    """Reserve mode gives clip-only weapons (heavy weapons) a bottomless clip, and touches nothing else."""
    failures = []
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with zipfile.ZipFile(source) as z:
        text = z.read(b.AMMO_FILES[0]).decode("utf-8").replace(CRLF, "\n").replace("\n", CRLF)
    reserve, _ = b.patch_clip_settings(text, False)
    fixed, count = b.patch_unreloadable_clips(reserve)
    if count == 0:
        failures.append("unreloadable clips: nothing patched")
    weapon = None
    changed = set()
    for before, after in zip(reserve.split(CRLF), fixed.split(CRLF)):
        m = re.match(r"^   (\w+)   =   \{$", before)
        if m:
            weapon = m.group(1)
        if before != after:
            changed.add(weapon)
            if (before.strip(), after.strip()) != ("isInfiniteClip   =   False", "isInfiniteClip   =   True"):
                failures.append(f"unreloadable clips: unexpected edit in {weapon}: {before.strip()} -> {after.strip()}")
    if "hwpn_support_heavy_bolter" not in changed:
        failures.append("unreloadable clips: the heavy bolter is still reload-only")
    if "aux_grenade_launcher" in changed or any(not b.PLAYER_WEAPON_NAME.match(f"   {w}   =   {{") for w in changed):
        failures.append(f"unreloadable clips: touched weapons it should leave alone {sorted(changed)}")
    if b.patch_unreloadable_clips(fixed)[0] != fixed:
        failures.append("unreloadable clips: not idempotent")
    return failures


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


def smpt_blocks(text: str) -> dict[str, list[str]]:
    """Each top-level block's lines, keyed by name, for the player abilities only."""
    blocks, name = {}, None
    for line in text.split(CRLF):
        top = smpt.TOP_LEVEL.match(line)
        if top:
            name = top.group("name") if smpt.PLAYER_ABILITY.match(top.group("name")) else None
        if name:
            blocks.setdefault(name, []).append(line)
    return blocks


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

    # Faster recharge only changes recoverSpeed. Drain rates stay stock. Recharge does not run while an
    # ability is active (tested in game with barrier), so draining abilities need no cap.
    speed = lambda text: {(block, n): float(m.group("value"))
                          for block, lines in smpt_blocks(text).items()
                          for n, line in enumerate(lines) if (m := smpt.ABILITY_SPEED.match(line))}
    jetpack = lambda text: next(v for (blk, _), v in speed(text).items() if blk == "ability_jetpack_pve")
    stock = speed(abilities)
    for level in smpt.RECHARGE_LEVELS:
        patched, _ = smpt.patch_recharge(abilities, level)
        touched = changed_blocks(abilities, patched)
        if not touched or not all(t.startswith("ability_") for t in touched):
            failures.append(f"recharge {level}: unexpected blocks changed: {sorted(touched)}")
        if re.findall(r"energyDrainRate   =   [\d.]+", patched) != re.findall(r"energyDrainRate   =   [\d.]+", abilities):
            failures.append(f"recharge {level}: drain rates changed")
        for (block, n), new in speed(patched).items():
            old = stock[(block, n)]
            if new < old:
                failures.append(f"recharge {level}: {block} got slower")
        if level == "fast":
            if "ability_barrier" in touched and speed(patched)[next(k for k in speed(patched) if k[0] == "ability_barrier")] != smpt.RECHARGE_FAST_SPEED:
                failures.append("recharge fast: barrier is not near-instant")
            if jetpack(patched) < smpt.RECHARGE_FAST_SPEED:
                failures.append("recharge fast: the jetpack is not near-instant")
        elif jetpack(patched) != jetpack(abilities) * smpt.RECHARGE_MULTIPLIERS[level]:
            failures.append(f"recharge {level}: jetpack not scaled")
        if not {"ability_jetpack_pve", "ability_shoulder_gun_bolter"} <= touched:
            failures.append(f"recharge {level}: skipped abilities that don't drain")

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


def deleted_blocks(original: str, patched: str) -> list[list[str]]:
    """The runs of lines that were deleted, or ['<changed>'] for anything that wasn't a plain deletion."""
    import difflib
    a, c = original.split("\r\n"), patched.split("\r\n")
    out = []
    for tag, i1, i2, _, _ in difflib.SequenceMatcher(None, a, c, autojunk=False).get_opcodes():
        if tag == "delete":
            out.append(a[i1:i2])
        elif tag != "equal":
            out.append(["<changed>"])
    return out


def check_lock_removal(sources: dict[str, str]) -> list[str]:
    """Removing locks takes out lock blocks and nothing else, even when a closing brace has trailing spaces."""
    failures = []
    sample = "\r\n".join(["a   =   {", "   hordemodeRewardLock   =   {", "      x   =   1", "   }   ", "   keep   =   2", "}"])
    out, removed = smpt.remove_blocks(sample, {"hordemodeRewardLock"})
    if out.split("\r\n") != ["a   =   {", "   keep   =   2", "}"] or removed != {"hordemodeRewardLock": 1}:
        failures.append(f"remove_blocks: trailing spaces on a closing brace broke it: {out!r}")
    try:
        smpt.remove_blocks("   hordemodeRewardLock   =   {\r\n      x   =   1", {"hordemodeRewardLock"})
        failures.append("remove_blocks: an unterminated block was accepted")
    except b.FormatChanged:
        pass
    for label, (text, patch) in sources.items():
        patched, _ = patch(text)
        lock = re.compile(r"^\s*\w*Lock   =   \{$")
        for run in deleted_blocks(text, patched):
            # Alignment can shift a closing brace across a run, so judge the run by its size and content.
            if run == ["<changed>"] or len(run) > 8 or not any(lock.match(l.rstrip()) or "LockReason" in l for l in run):
                failures.append(f"{label}: removed lines that aren't a lock block: {run[:3]}")
                break
    return failures


def check_free_heroics(shop: str) -> list[str]:
    """Weapon versions in the honor shop cost nothing; armor and everything else keeps its price."""
    failures = []
    patched, n = smpt.patch_free_heroics(shop)
    old, new = shop.split("\r\n"), patched.split("\r\n")
    if len(old) != len(new):
        return ["free heroics: the line count changed"]
    changed = 0
    for a, c in zip(old, new):
        if a != c:
            changed += 1
            if not smpt.HONOR_ITEM_COST.match(a) or c.strip() != "cost   =   0":
                failures.append(f"free heroics: changed something other than a cost: {a.strip()!r}")
    if changed != n:
        failures.append(f"free heroics: reported {n} prices but changed {changed}")
    # Read each item's price and reward back out of the patched file.
    items, current = {}, None
    for line in new:
        if line.startswith("orderedItemsByCategory"):
            break
        top = smpt.TOP_LEVEL.match(line)
        if top:
            current = items[top.group("name")] = {"cost": None, "weapon": False}
        elif current is not None:
            if smpt.WEAPON_VERSION_REWARD.match(line):
                current["weapon"] = True
            cost = re.match(r"^      cost   =   ([\d.]+)$", line)
            if cost:
                current["cost"] = float(cost.group(1))
    weapons = [name for name, item in items.items() if item["weapon"]]
    if not weapons:
        failures.append("free heroics: no weapon version items found")
    if any(items[name]["cost"] != 0 for name in weapons):
        failures.append("free heroics: a weapon version still has a price")
    if not any(item["cost"] for item in items.values() if not item["weapon"]):
        failures.append("free heroics: armor and other prices were zeroed too")
    return failures


def check_perk_unlock(perks: str) -> list[str]:
    """Every perk gets a zero cost and the exclusive-pair lists go; nothing else changes."""
    failures = []
    patched, n = smpt.patch_unlock_perks(perks)
    if n != perks.count("perkUid") or patched.count("cost   =   0") != n:
        failures.append(f"unlock perks: {n} changed but the file has {perks.count('perkUid')} perks")
    if "blockedByPerks" in patched:
        failures.append("unlock perks: exclusive-pair lists left in place")
    if patched.count("unlocksPerks") != perks.count("unlocksPerks"):
        failures.append("unlock perks: prerequisite chains changed")
    old, new = perks.split("\r\n"), patched.split("\r\n")
    old_lines, new_lines = set(old), set(new)
    if {l.strip() for l in new if l not in old_lines} != {"cost   =   0"}:
        failures.append("unlock perks: added something other than cost lines")
    dropped = [l.strip() for l in old if l not in new_lines]
    if any(l != "blockedByPerks   =   [" and not l.startswith('"') for l in dropped):
        failures.append("unlock perks: removed lines outside the blockedByPerks lists")
    if patched.count("{") != patched.count("}") or patched.count("[") != patched.count("]"):
        failures.append("unlock perks: unbalanced brackets")
    return failures


def check_unlocks(game: Path) -> list[str]:
    """The unlock options clear what they should and leave paid-content locks and the rest alone."""
    failures = []
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with zipfile.ZipFile(source) as z:
        mastery, looks = z.read(smpt.MASTERY_FILE).decode("utf-8"), z.read(smpt.APPEARANCE_FILE).decode("utf-8")
        shop, perks = z.read(smpt.HONOR_SHOP_FILE).decode("utf-8"), z.read(smpt.PERKS_FILE).decode("utf-8")

    patched, n = smpt.patch_unlock_weapons(mastery)
    if re.search(r"(requiredExperience|requiredBlueprintData|moneyCost|blueprintDataToMaster)   =   [1-9.]", patched):
        failures.append("unlock weapons: a requirement or cost is still above zero")
    # A heroic version equips only after it is bought, so the lock that explains that must stay.
    if not mastery.count("honorShopLock") or patched.count("honorShopLock") != mastery.count("honorShopLock"):
        failures.append("unlock weapons: honor shop locks must stay in place")
    kept = lambda text: [l for l in text.split("\r\n") if not re.search(
        r"requiredExperience|requiredBlueprintData|moneyCost|blueprintDataToMaster", l)]
    if kept(patched) != kept(mastery):
        failures.append("unlock weapons: changed lines outside the requirements")
    if patched.count("{") != patched.count("}") or patched.count("[") != patched.count("]"):
        failures.append("unlock weapons: unbalanced brackets")

    failures += check_free_heroics(shop)
    failures += check_perk_unlock(perks)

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
        answers = iter([""] * 11 + ["b", "y"] + [""] * 9)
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


def check_overhaul_installer() -> list[str]:
    """With Overhaul support in the installer, ticking it picks the Overhaul pak and nothing else does."""
    failures = []
    combos = release.combinations()
    plain = {(family, tuple(flags)): f"{family}_{i}.pak" for i, (family, flags, _) in enumerate(combos)}
    over = {key: f"over_{pak}" for key, pak in plain.items()}
    root = ET.fromstring(release.module_config(plain, over))

    group = root.find("installSteps/installStep/optionalFileGroups")
    groups = {g.get("name"): g.get("type") for g in group.findall("group")}
    if groups != {"Tools (pick at least one)": "SelectAtLeastOne", "Compatibility": "SelectAny"}:
        failures.append(f"overhaul installer: unexpected groups {groups}")
    if "overhaul" in {f.get("name") for f in ET.fromstring(release.module_config(plain)).iter("flag")}:
        failures.append("overhaul installer: the normal installer offers Overhaul support")

    patterns = []
    for p in root.findall("conditionalFileInstalls/patterns/pattern"):
        f = p.find("files/file")
        patterns.append(({(d.get("flag"), d.get("value")) for d in p.iter("flagDependency")},
                         f.get("destination"), int(f.get("priority")), f.get("source")))
    if len(patterns) != 2 * len(combos):
        failures.append(f"overhaul installer: {len(patterns)} patterns for {len(combos)} combinations")
    for (family, flags), pak in plain.items():
        for overhaul in (False, True):
            picked = set(flags) | ({("overhaul", "on")} if overhaul else set())
            winners = {}
            for deps, destination, priority, source in patterns:
                if deps <= picked and priority > winners.get(destination, (-1, ""))[0]:
                    winners[destination] = (priority, source)
            want = release.pak_path(family, over[(family, flags)] if overhaul else pak,
                                    release.OVERHAUL_DIR if overhaul else release.MANUAL)
            if winners.get(f"SMPT_{family}.pak", (0, None))[1] != want or len(winners) != 1:
                failures.append(f"overhaul installer: {family} {sorted(flags)} overhaul={overhaul} resolves to {winners}")
    template = (release.TEMPLATES / "README.txt").read_text(encoding="utf-8")
    plain = release.fill(template)
    installer = release.fill(template, release.OVERHAUL_INSTALLER)
    patcher = release.fill(template, release.OVERHAUL_NONE)
    if "LOAD ORDER" in plain or "LOAD ORDER" not in installer or "LOAD ORDER" in patcher:
        failures.append("overhaul installer: README load order text is in the wrong zip")
    if "Overhaul support" not in installer or "verhaul support" in plain or "verhaul support" in patcher or "conflict" not in plain or "conflict" not in patcher:
        failures.append("overhaul installer: README Overhaul section is wrong for one of the zips")
    for text in (plain, installer, patcher, release.fill((release.TEMPLATES / "nexus_description.txt").read_text(encoding="utf-8"))):
        if re.search(r"\{(overhaul|version|game_version|author_line)", text):
            failures.append("overhaul installer: a README or description placeholder was left unfilled")
    return failures


def check_builds(game: Path) -> list[str]:
    """Built paks only hold files their options edited, one family per pak."""
    failures = []
    source = game / "client_pc" / "root" / "paks" / "client" / "default" / "default_other.pak"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        everything = smpt.options(ammo="no-reload", grenades=True, consumables=True, spread=0,
                                  invulnerable=True, damage=200, no_knockback=True,
                                  unlock_weapons=True, unlock_skins=True, unlock_perks=True)
        paks, _ = smpt.build(source, None, everything, out)
        if paks != ["SMPT_Combat.pak", "SMPT_Abilities.pak", "SMPT_Difficulty.pak",
                    "SMPT_WeaponUnlock.pak", "SMPT_SkinUnlock.pak", "SMPT_PerkUnlock.pak"]:
            failures.append(f"build: unexpected paks {paks}")
        owned = {}
        for pak in paks:
            for name in zipfile.ZipFile(out / pak).namelist():
                if name.endswith(".sso"):
                    owned.setdefault(name, []).append(pak)
        shared = {n: p for n, p in owned.items() if len(p) > 1}
        if shared:
            failures.append(f"build: files in more than one pak: {shared}")
        for pak, expected in (("SMPT_Abilities.pak", {b.ABILITY_FILE}), ("SMPT_Difficulty.pak", {smpt.DIFFICULTY_FILE}),
                              ("SMPT_WeaponUnlock.pak", {smpt.MASTERY_FILE, smpt.HONOR_SHOP_FILE}),
                              ("SMPT_PerkUnlock.pak", {smpt.PERKS_FILE})):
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

    failures += check_consumables(original)
    failures += check_unreloadable_clips(game)
    failures += check_load_order()
    failures += check_weapon_patches(game)
    failures += check_smpt(game)
    failures += check_unlocks(game)
    with zipfile.ZipFile(source) as z:
        sources = {"vanilla skins": (z.read(smpt.APPEARANCE_FILE).decode("utf-8"), smpt.patch_unlock_skins)}
    overhaul = b.find_overhaul(game / "client_pc" / "root" / "mods")
    if overhaul:
        with zipfile.ZipFile(overhaul) as z:
            sources.update({"overhaul skins": (z.read(smpt.APPEARANCE_FILE).decode("utf-8"), smpt.patch_unlock_skins)})
    failures += check_lock_removal(sources)
    failures += check_guided()
    failures += check_installer()
    failures += check_overhaul_installer()
    failures += check_builds(game)

    for f in failures:
        print("FAIL", f)
    print("all checks passed" if not failures else f"{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
