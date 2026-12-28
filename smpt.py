"""Space Marine Power Tools (SMPT) for Warhammer 40,000: Space Marine 2.

Pick the power fantasy you want. Every option is off until you ask for it, and the
mod is built from your installed game, so rerun it after every game update.

    python smpt.py                                # guided install: answer a few questions
    python smpt.py --install --ammo no-reload --spread 0 --invulnerable --no-knockback --damage 200
    python smpt.py --install --spread 50          # half the bullet spread, nothing else
    python smpt.py --uninstall

Options:
    --ammo reserve|no-reload   infinite reserve ammo, or bottomless magazines (also no overheat)
    --grenades                 frag, krak and shock grenades refill almost at once
    --consumables              healing injector, combat stimulants, steroids, prometium can, melta
                               charge and buff crate refill almost at once
    --recharge 2x|5x|fast      class abilities recharge twice as fast, five times as fast, or in about
                               3 seconds; drain rates are untouched, so abilities still end as normal
    --spread PERCENT           weapon spread as a percent of normal; 0 is perfect accuracy
    --invulnerable             take no damage from enemies, explosions or teammates
    --damage PERCENT           your firearm and melee damage as a percent of normal; 200 is double
    --no-knockback             enemy attacks, melee and ranged, no longer push or stagger you,
                               and your own grenades and explosions stop pushing and hurting you
    --unlock-weapons           every weapon version unlocks without spending experience, money
                               or blueprint data, and heroic versions cost no honor
    --unlock-perks             every weapon perk costs nothing, and both perks in an exclusive
                               pair can be taken
    --unlock-skins             weapon skins that are earned in honor shop, horde mode, missions
                               and the research center unlock; DLC and Twitch skins stay locked

--spread only touches your weapons, never enemy weapons. --invulnerable changes the
damage you take from enemies; health and armor have no separate switch because the game
scales damage per source before it splits between them.

An enabled Astartes Overhaul is detected and built on top of, like build_mod.py.
SMPT replaces any Unlimited Ammo paks that are installed, since it covers the same files.
PvP combat data is never touched. --unlock-weapons and --unlock-perks are the exceptions: the
game keeps weapon progression and perks in single files, so they apply in PvP too.
"""
import argparse
import re
import sys
import zipfile
from contextlib import nullcontext
from pathlib import Path

import build_mod as b

# Each pak owns a separate set of game files, so any mix of them can be installed together.
# Two paks that replace the same file would override each other, so every option that
# touches a file lives in the same family.
COMBAT, ABILITIES, DIFFICULTY = "Combat", "Abilities", "Difficulty"
WEAPON_UNLOCK, SKIN_UNLOCK, PERK_UNLOCK = "WeaponUnlock", "SkinUnlock", "PerkUnlock"
FAMILIES = [COMBAT, ABILITIES, DIFFICULTY, WEAPON_UNLOCK, SKIN_UNLOCK, PERK_UNLOCK]
# "SMPT.pak" is the single pak that earlier local builds installed.
MANAGED = [*(f"SMPT_{family}.pak" for family in FAMILIES), "SMPT.pak", *b.MANAGED_PAKS]

# The levels the installer offers. The command line accepts any percent.
AMMO_MODES = ["reserve", "no-reload"]
SPREAD_LEVELS = [50, 0]
DAMAGE_LEVELS = [150, 200, 300]

# The items the player carries in the equipment slots, besides grenades. They sit in the same
# ability library as grenades and recharge the same way.
CONSUMABLES = ["equipment_healing_injector", "equipment_combat_stimulants", "equipment_steroids",
               "equipment_prometium_can", "equipment_melta_charge", "equipment_buff_crate"]

DAMAGER_FILE = "ssl/damage/damager/damager_descriptions_library.sso"
DIFFICULTY_FILE = "ssl/game_mode/difficulty_system/difficulty_presets_library.sso"
MASTERY_FILE = "ssl/main/user/progression/weapons_mastery/weapon_mastery_progression_library.sso"
APPEARANCE_FILE = "ssl/main/user/progression/weapons_mastery/appearance/weapon_appearance_library_pve.sso"
PERKS_FILE = "ssl/main/user/progression/weapons_mastery/perks/weapon_perks_progression_library.sso"
HONOR_SHOP_FILE = "ssl/main/user/honor_shop/honor_shop_library.sso"

WEAPON_REQUIREMENT = re.compile(
    r"^(?P<head>[ \t]*(?:requiredExperience|requiredBlueprintData|moneyCost|blueprintDataToMaster)   =   )(?P<value>[\d.]+)$")
BLOCK_START = re.compile(r"^(?P<indent>[ \t]*)(?P<name>\w+)   =   \{$")
# Locks a player earns by playing or spending in-game currency. DLC and entitlement locks
# (requiredDlcLock, prosEntitlementLock) gate paid content and are deliberately left alone.
EARNED_SKIN_LOCKS = {"honorShopLock", "hordemodeRewardLock", "pveMissionLock", "researchCenterRewardLock"}

# Weapon names that belong to the player. Everything else in the PvE firearm library is
# an enemy weapon, and perfect accuracy for those would only make fights harder.
PLAYER_WEAPON = re.compile(r"(?:arifle|brifle|smg|pwpn|shotgun|hgun|hwpn|aux|siege|lastfusil)_")
SPREAD_VALUE = re.compile(r"^(?P<head>[ \t]*(?:min|max)(?:BulletSpread|SpreadAngle)   =   )(?P<value>[\d.]+)$")
TOP_LEVEL = re.compile(r"^   (?P<name>\w+)   =   \{$")

PLAYER_ABILITY = re.compile(r"^ability_\w+$")
ABILITY_SPEED = re.compile(r"^(?P<head>[ \t]*recoverSpeed   =   )(?P<value>[\d.]+)$")
ABILITY_DRAIN_RATE = re.compile(r"^[ \t]*energyDrainRate   =   (?P<value>[\d.]+)$")
RECHARGE_LEVELS = ["2x", "5x", "fast"]
RECHARGE_MULTIPLIERS = {"2x": 2, "5x": 5}
RECHARGE_FAST_SPEED = 34  # energy per second; a full bar is 100, so about 3 seconds

ENEMY_DAMAGER_GROUPS = {"ai_special", "ai_firearm"}
# Enemy damagers that live in groups shared with the player's own, so they're named one by one.
ENEMY_DAMAGERS = {"helbrute_auto_plasma", "helbrute_charged_plasma"}
# Player melee weapons are all named melee_*; every other file in this folder is an enemy's.
ENEMY_MELEE_FILE = re.compile(r"^ssl/weapons/melee/weapon_descriptions/melee_weapon_descs/(?!melee_)\w+\.sso$")
ENEMY_MELEE_NUMBER = re.compile(r"^(?P<head>[ \t]*(?:impulse|heavyHitDmgPercent|heavyHitDamage)   =   )(?P<value>[\d.]+)$")
ENEMY_WEAPON = re.compile(r"(?:tyr|chs|humanwpn|bolter_ai|dreadnought)_|wpn_tarantula")
DAMAGER = re.compile(r"^      (?P<name>\w+)   =   \{$")
ENEMY_SHOT_STAGGER = re.compile(r"^(?P<head>[ \t]*heavyHitDamage   =   )(?P<value>[\d.]+)$")
KNOCKBACK_NUMBER = re.compile(r"^(?P<head>[ \t]*(?:impulse|heavyHitPoiseDamage)   =   )(?P<value>[\d.]+)$")
KNOCKBACK_FLAG = re.compile(r"^(?P<head>[ \t]*(?:canKnockback|shouldForceHeavyHit)   =   )True$")

# Every kind of damage the difficulty presets let a player resist is named *_SENSITIVITY:
# enemy fire, enemy melee, your own explosions and teammates' fire.
DAMAGE_SENSITIVITY = re.compile(r'type   =   "(\w+_SENSITIVITY)"')
SELF_DAMAGE = re.compile(r"^(?P<head>[ \t]*canDamageSelf   =   )True$")
PVP_DAMAGER_GROUPS = {"pvp_equipment"}
# What --damage scales. Weapon perks use these same attributes.
DAMAGE_DEALT = ["SCALE_DAMAGE_AMOUNT_FROM_FIREARM", "SCALE_DAMAGE_AMOUNT_FROM_MELEE"]
PLAYER_MODIFIERS = re.compile(r"^            playerModifiers   =   \[$")
PVE_SECTIONS = {"PvE", "Story", "HordeMode"}


def patch_spread(text: str, percent: float) -> tuple[str, int]:
    """Scale bullet spread on the player's weapons. Returns (text, settings changed)."""
    lines = text.split("\r\n")
    weapon = None
    changed = 0
    for i, line in enumerate(lines):
        top = TOP_LEVEL.match(line)
        if top:
            weapon = top.group("name")
        m = SPREAD_VALUE.match(line)
        if m and (weapon is None or PLAYER_WEAPON.match(weapon)):
            lines[i] = f"{m.group('head')}{float(m.group('value')) * percent / 100:g}"
            changed += 1
    if changed == 0:
        raise b.FormatChanged("no weapon spread settings found")
    return "\r\n".join(lines), changed


def patch_recharge(text: str, level: str) -> tuple[str, int]:
    """Speed up how fast class abilities recharge. Returns (text, abilities patched).

    "2x" and "5x" multiply each ability's recoverSpeed. "fast" raises it to about 34 energy
    per second, so a full bar (100) comes back in roughly 3 seconds. Drain rates are never
    touched, so an ability still ends the way the game intends.

    Barrier was tested in game: recharge does not run while an ability is active, so a draining
    ability still ends when its drain empties it and then refills at the new speed.
    """
    lines = text.split("\r\n")
    ability = None
    patched: set[str] = set()
    for i, line in enumerate(lines):
        top = TOP_LEVEL.match(line)
        if top:
            ability = top.group("name") if PLAYER_ABILITY.match(top.group("name")) else None
        m = ABILITY_SPEED.match(line)
        if not (ability and m):
            continue
        old = float(m.group("value"))
        new = max(old, RECHARGE_FAST_SPEED) if level == "fast" else old * RECHARGE_MULTIPLIERS[level]
        if new != old:
            lines[i] = f"{m.group('head')}{new:g}"
            patched.add(ability)
    if not patched:
        raise b.FormatChanged("no class ability energy settings found")
    return "\r\n".join(lines), len(patched)


def patch_knockback(text: str) -> tuple[str, int]:
    """Remove impulse and stagger from enemy attacks. Returns (text, settings changed)."""
    lines = text.split("\r\n")
    group = damager = None
    changed = 0
    for i, line in enumerate(lines):
        top = TOP_LEVEL.match(line)
        if top:
            group, damager = top.group("name"), None
        named = DAMAGER.match(line)
        if named:
            damager = named.group("name")
        if group not in ENEMY_DAMAGER_GROUPS and damager not in ENEMY_DAMAGERS:
            continue
        number = KNOCKBACK_NUMBER.match(line)
        flag = KNOCKBACK_FLAG.match(line)
        if number and float(number.group("value")) != 0:
            lines[i] = f"{number.group('head')}0"
            changed += 1
        elif flag:
            lines[i] = f"{flag.group('head')}False"
            changed += 1
    if changed == 0:
        raise b.FormatChanged("no enemy knockback settings found")
    return "\r\n".join(lines), changed


def patch_enemy_shots(text: str) -> tuple[str, int]:
    """Remove the stagger and knockback that enemy ranged weapons put on each shot. Returns (text, settings changed)."""
    lines = text.split("\r\n")
    weapon = None
    changed = 0
    for i, line in enumerate(lines):
        top = TOP_LEVEL.match(line)
        if top:
            weapon = top.group("name")
        if not (weapon and ENEMY_WEAPON.match(weapon)):
            continue
        stagger = ENEMY_SHOT_STAGGER.match(line)
        flag = KNOCKBACK_FLAG.match(line)
        if stagger and float(stagger.group("value")) != 0:
            lines[i] = f"{stagger.group('head')}0"
            changed += 1
        elif flag:
            lines[i] = f"{flag.group('head')}False"
            changed += 1
    if changed == 0:
        raise b.FormatChanged("no enemy weapon knockback settings found")
    return "\r\n".join(lines), changed


def patch_enemy_melee(text: str) -> tuple[str, int]:
    """Remove the knockback and stagger from one enemy melee weapon's strikes. Returns (text, settings changed)."""
    lines = text.split("\r\n")
    changed = 0
    for i, line in enumerate(lines):
        number = ENEMY_MELEE_NUMBER.match(line)
        flag = KNOCKBACK_FLAG.match(line)
        if number and float(number.group("value")) != 0:
            lines[i] = f"{number.group('head')}0"
            changed += 1
        elif flag:
            lines[i] = f"{flag.group('head')}False"
            changed += 1
    return "\r\n".join(lines), changed


def add_player_modifiers(text: str, modifiers: list[tuple[str, float, str]]) -> tuple[str, int]:
    """Add (type, bonus, applyType) modifiers to each PvE difficulty's player. Returns (text, presets patched)."""
    out: list[str] = []
    section = None
    patched = 0
    for line in text.split("\r\n"):
        top = TOP_LEVEL.match(line)
        if top:
            section = top.group("name")
        elif line and not line[0].isspace():
            section = None
        out.append(line)
        if section in PVE_SECTIONS and PLAYER_MODIFIERS.match(line):
            for kind, bonus, apply_type in modifiers:
                out += ["               {",
                        f'                  type   =   "{kind}"',
                        f"                  bonus   =   {bonus:g}",
                        f'                  applyType   =   "{apply_type}"',
                        "               },"]
            patched += 1
    if patched == 0:
        raise b.FormatChanged("no PvE difficulty presets found")
    return "\r\n".join(out), patched


def damage_taken_types(text: str) -> list[str]:
    """Every damage source the difficulty presets let a player resist."""
    return sorted(set(DAMAGE_SENSITIVITY.findall(text)))


def patch_damage_taken(text: str) -> tuple[str, int]:
    """Cut the damage you take from every source to zero. Returns (text, presets patched)."""
    kinds = damage_taken_types(text)
    if not kinds:
        raise b.FormatChanged("no damage sensitivity settings found")
    return add_player_modifiers(text, [(kind, -100, "UNCAPPABLE_PERCENT_MULT") for kind in kinds])


def patch_self_damage(text: str) -> tuple[str, int]:
    """Stop PvE explosions and traps hurting or pushing you. Returns (text, settings changed).

    Your grenades, explosive barrels, traps and volkite blasts all hit whoever set them off.
    Enemies caught in the same blast are unaffected. PvP damagers are left alone.
    """
    lines = text.split("\r\n")
    group = None
    changed = 0
    for i, line in enumerate(lines):
        top = TOP_LEVEL.match(line)
        if top:
            group = top.group("name")
        m = SELF_DAMAGE.match(line)
        if m and group not in PVP_DAMAGER_GROUPS:
            lines[i] = f"{m.group('head')}False"
            changed += 1
    if changed == 0:
        raise b.FormatChanged("no self-damage settings found")
    return "\r\n".join(lines), changed


def patch_damage_dealt(text: str, percent: float) -> tuple[str, int]:
    """Scale the damage of your firearms and melee to `percent` of normal. Returns (text, presets patched).

    Added to what each difficulty already grants, so 200 doubles it at every difficulty.
    """
    return add_player_modifiers(text, [(kind, percent - 100, "PERCENT_SUM") for kind in DAMAGE_DEALT])


def remove_blocks(text: str, names: set[str]) -> tuple[str, dict[str, int]]:
    """Delete every block whose key is in `names`. Returns (text, blocks removed per name)."""
    out: list[str] = []
    removed: dict[str, int] = {}
    depth = 0
    for line in text.split("\r\n"):
        if depth:
            # Count braces rather than matching the closing line, which can carry trailing spaces.
            depth += line.count("{") - line.count("}")
            continue
        m = BLOCK_START.match(line.rstrip())
        if m and m.group("name") in names:
            depth = 1
            removed[m.group("name")] = removed.get(m.group("name"), 0) + 1
            continue
        out.append(line)
    if depth:
        raise b.FormatChanged("a block ran to the end of the file while removing locks")
    return "\r\n".join(out), removed


def patch_unlock_weapons(text: str) -> tuple[str, int]:
    """Zero what every weapon tier and version costs. Returns (text, requirements zeroed).

    The honor shop locks stay. They sit on heroic versions only, and a heroic version
    equips only after it is bought, so removing the lock leaves a version that looks
    open and can't be equipped. The game keeps PvE and PvP weapon progression in this
    one file, so the change reaches both.
    """
    lines = text.split("\r\n")
    zeroed = 0
    for i, line in enumerate(lines):
        m = WEAPON_REQUIREMENT.match(line)
        if m and float(m.group("value")) != 0:
            lines[i] = f"{m.group('head')}0"
            zeroed += 1
    if zeroed == 0:
        raise b.FormatChanged("no weapon unlock requirements found")
    return "\r\n".join(lines), zeroed


HONOR_ITEM_COST = re.compile(r"^(?P<head>[ \t]*cost   =   )(?P<value>[\d.]+)$")
WEAPON_VERSION_REWARD = re.compile(r"^[ \t]*RewardObject\w*Version   =   \{$")


def patch_free_heroics(text: str) -> tuple[str, int]:
    """Make every weapon version in the honor shop cost nothing. Returns (text, prices zeroed).

    Armor and other rewards keep their prices. Only items that hand out a weapon version change.
    """
    lines = text.split("\r\n")
    shop_end = next((i for i, line in enumerate(lines) if line.startswith("orderedItemsByCategory")), len(lines))
    starts = [i for i in range(shop_end) if TOP_LEVEL.match(lines[i])]
    zeroed = 0
    for first, last in zip(starts, [*starts[1:], shop_end]):
        if not any(WEAPON_VERSION_REWARD.match(line) for line in lines[first:last]):
            continue
        for i in range(first, last):
            m = HONOR_ITEM_COST.match(lines[i])
            if m and float(m.group("value")) != 0:
                lines[i] = f"{m.group('head')}0"
                zeroed += 1
    if zeroed == 0:
        raise b.FormatChanged("no honor shop weapon versions found")
    return "\r\n".join(lines), zeroed


PERK_UID = re.compile(r"^(?P<indent>[ \t]*)perkUid   =   ")
PERK_TYPE = re.compile(r"^(?P<indent>[ \t]*)type   =   ")


PERK_BLOCKERS = re.compile(r"^[ \t]*blockedByPerks   =   \[\s*$")


def patch_unlock_perks(text: str) -> tuple[str, int]:
    """Make the whole weapon perk tree free and open. Returns (text, perks changed).

    The perk library has no price fields. A perk can carry an optional `cost`, so the
    price is the game's default until one is written. This adds that field as zero and
    drops every blockedByPerks list, so both perks in an exclusive pair can be taken.
    """
    out: list[str] = []
    perk_indent = None
    changed = 0
    skipping = False
    for line in text.split("\r\n"):
        if skipping:
            skipping = "]" not in line
            continue
        if PERK_BLOCKERS.match(line):
            skipping = True
            continue
        out.append(line)
        uid = PERK_UID.match(line)
        if uid:
            perk_indent = uid.group("indent")
            continue
        kind = PERK_TYPE.match(line)
        if perk_indent is not None and kind and kind.group("indent") == perk_indent:
            out.append(f"{perk_indent}cost   =   0")
            changed += 1
            perk_indent = None
    if changed == 0:
        raise b.FormatChanged("no weapon perks found")
    return "\r\n".join(out), changed


def patch_unlock_skins(text: str) -> tuple[str, int]:
    """Remove the earned-by-play locks from every weapon skin pack. Returns (text, locks removed)."""
    text, removed = remove_blocks(text, EARNED_SKIN_LOCKS)
    if not removed:
        raise b.FormatChanged("no weapon skin locks found")
    return text, sum(removed.values())


def options(ammo=None, grenades=False, spread=None, recharge=None, invulnerable=False,
            damage=None, no_knockback=False, unlock_weapons=False, unlock_skins=False, unlock_perks=False,
            consumables=False) -> argparse.Namespace:
    return argparse.Namespace(ammo=ammo, grenades=grenades, consumables=consumables, spread=spread, recharge=recharge,
                              invulnerable=invulnerable, damage=damage, no_knockback=no_knockback,
                              unlock_weapons=unlock_weapons, unlock_skins=unlock_skins,
                              unlock_perks=unlock_perks)


def chosen(opts: argparse.Namespace) -> bool:
    """True when at least one option is switched on."""
    return bool(opts.ammo or opts.grenades or opts.consumables or opts.spread is not None or opts.recharge
                or opts.invulnerable or opts.damage is not None or opts.no_knockback
                or opts.unlock_weapons or opts.unlock_skins or opts.unlock_perks)


def family_parts(opts: argparse.Namespace) -> dict[str, list[str]]:
    """The options that land in each pak, named for use in file names. Empty families get no pak."""
    ammo = {"reserve": "Reserve", "no-reload": "NoReload"}
    return {
        COMBAT: [*([ammo[opts.ammo]] if opts.ammo else []),
                 *([f"Spread{opts.spread:g}"] if opts.spread is not None else []),
                 *(["NoKnockback"] if opts.no_knockback else [])],
        ABILITIES: [*(["Grenades"] if opts.grenades else []),
                    *(["Consumables"] if opts.consumables else []),
                    *([f"Recharge{opts.recharge}"] if opts.recharge else [])],
        DIFFICULTY: [*(["Invulnerable"] if opts.invulnerable else []),
                     *([f"Damage{opts.damage:g}"] if opts.damage is not None else [])],
        WEAPON_UNLOCK: ["Versions"] if opts.unlock_weapons else [],
        SKIN_UNLOCK: ["Skins"] if opts.unlock_skins else [],
        PERK_UNLOCK: ["Perks"] if opts.unlock_perks else [],
    }


def family_of(name: str) -> str:
    if name == b.ABILITY_FILE:
        return ABILITIES
    if name == DIFFICULTY_FILE:
        return DIFFICULTY
    if name in (MASTERY_FILE, HONOR_SHOP_FILE):
        return WEAPON_UNLOCK
    if name == APPEARANCE_FILE:
        return SKIN_UNLOCK
    if name == PERKS_FILE:
        return PERK_UNLOCK
    return COMBAT


def patch_files(read, game_names: list[str], opts: argparse.Namespace) -> tuple[dict[str, str], dict[str, str], dict[str, int]]:
    """Apply the chosen options. Returns (patched files, original files, settings changed per option)."""
    wanted = [b.AMMO_FILES if (opts.ammo or opts.spread is not None or opts.no_knockback) else [],
              [b.ABILITY_FILE] if (opts.recharge or opts.grenades or opts.consumables) else [],
              [DAMAGER_FILE] if opts.no_knockback else [],
              [DIFFICULTY_FILE] if (opts.invulnerable or opts.damage is not None) else [],
              [MASTERY_FILE, HONOR_SHOP_FILE] if opts.unlock_weapons else [],
              [APPEARANCE_FILE] if opts.unlock_skins else [],
              [PERKS_FILE] if opts.unlock_perks else []]
    names = list(dict.fromkeys(name for group in wanted for name in group))
    enemy_melee = [n for n in game_names if opts.no_knockback and ENEMY_MELEE_FILE.match(n)]
    names += enemy_melee
    original = {name: read(name) for name in names}
    files = dict(original)

    counts: dict[str, int] = {}
    for name in b.AMMO_FILES:
        if name not in files:
            continue
        if opts.ammo:
            files[name], _ = b.patch_clip_settings(files[name], opts.ammo == "no-reload")
            files[name], _ = b.patch_unreloadable_clips(files[name])
            files[name], _ = b.patch_overheat(files[name])
            files[name], _ = b.patch_launcher_ammo(files[name])
        if opts.spread is not None:
            files[name], n = patch_spread(files[name], opts.spread)
            counts["spread"] = counts.get("spread", 0) + n
        if opts.no_knockback and name == b.AMMO_FILES[0]:
            files[name], counts["no-knockback shots"] = patch_enemy_shots(files[name])
            files[name], counts["no-knockback self-damage weapons"] = patch_self_damage(files[name])
    if b.ABILITY_FILE in files:
        if opts.grenades:
            files[b.ABILITY_FILE] = b.patch_grenades(files[b.ABILITY_FILE])
        if opts.consumables:
            files[b.ABILITY_FILE] = b.patch_grenades(files[b.ABILITY_FILE], CONSUMABLES)
        if opts.recharge:
            files[b.ABILITY_FILE], counts["recharge"] = patch_recharge(files[b.ABILITY_FILE], opts.recharge)
    if opts.no_knockback:
        files[DAMAGER_FILE], counts["no-knockback"] = patch_knockback(files[DAMAGER_FILE])
        files[DAMAGER_FILE], counts["no-knockback self-damage"] = patch_self_damage(files[DAMAGER_FILE])
        counts["no-knockback melee"] = 0
        for name in enemy_melee:
            files[name], n = patch_enemy_melee(files[name])
            counts["no-knockback melee"] += n
        if counts["no-knockback melee"] == 0:
            raise b.FormatChanged("no enemy melee knockback settings found")
    if opts.invulnerable:
        files[DIFFICULTY_FILE], counts["invulnerable"] = patch_damage_taken(files[DIFFICULTY_FILE])
    if opts.damage is not None:
        files[DIFFICULTY_FILE], counts["damage"] = patch_damage_dealt(files[DIFFICULTY_FILE], opts.damage)
    if opts.unlock_weapons:
        files[MASTERY_FILE], counts["unlock weapons"] = patch_unlock_weapons(files[MASTERY_FILE])
        files[HONOR_SHOP_FILE], counts["free heroic versions"] = patch_free_heroics(files[HONOR_SHOP_FILE])
    if opts.unlock_skins:
        files[APPEARANCE_FILE], counts["unlock skins"] = patch_unlock_skins(files[APPEARANCE_FILE])
    if opts.unlock_perks:
        files[PERKS_FILE], counts["unlock perks"] = patch_unlock_perks(files[PERKS_FILE])
    return files, original, counts


def build(source_pak: Path, base_pak: Path | None, opts: argparse.Namespace,
          out_dir: Path = b.DIST, descriptive: bool = False) -> tuple[list[str], dict[str, int]]:
    """Write one pak per family the options touch. Returns (pak names, settings changed per option).

    Paks are named SMPT_<family>.pak so reinstalling with other options replaces them.
    With descriptive=True the options go in the name too, for the loose copies in a release.
    Files an option left unchanged are not written, so SMPT never overrides a file it didn't edit.
    """
    with zipfile.ZipFile(source_pak) as game, \
            (zipfile.ZipFile(base_pak) if base_pak else nullcontext()) as base:
        def read(name: str) -> str:
            z = base if base and name in base.NameToInfo else game
            return z.read(name).decode("utf-8")
        files, original, counts = patch_files(read, game.namelist(), opts)

    out_dir.mkdir(parents=True, exist_ok=True)
    paks = []
    for family, parts in family_parts(opts).items():
        if not parts:
            continue
        contents = {name: text.encode("utf-8") for name, text in files.items()
                    if family_of(name) == family and text != original[name]}
        if not contents:
            raise b.FormatChanged(f"{', '.join(parts)} changed nothing")
        pak = f"SMPT_{family}_{'_'.join(parts)}.pak" if descriptive else f"SMPT_{family}.pak"
        b.write_pak(out_dir / pak, contents)
        paks.append(pak)
    return paks, counts


def choose(question: str, choices: list[tuple[str, str, object]]):
    """Ask a question. choices are (key, label, value); a blank answer takes the first."""
    print(f"\n{question}")
    for key, label, _ in choices:
        print(f"  [{key}] {label}")
    while True:
        answer = input("> ").strip().lower() or choices[0][0]
        for key, _, value in choices:
            if answer == key:
                return value
        print(f"Type one of: {', '.join(key for key, _, _ in choices)}")


def guided() -> argparse.Namespace:
    """Ask which tools to install. Asks again until at least one is chosen."""
    print("Space Marine Power Tools\nPick the tools you want. Press Enter to leave one off.")
    off, yes = ("n", "off", False), ("y", "on", True)
    while True:
        opts = options(
            ammo=choose("Infinite ammo", [("n", "off", None),
                                          ("r", "reserve ammo never runs out, you still reload", "reserve"),
                                          ("b", "bottomless magazines, no reloading", "no-reload")]),
            grenades=choose("Unlimited grenades (frag, krak and shock)", [off, yes]),
            consumables=choose("Unlimited consumables (healing injector, stimulants, steroids and more)", [off, yes]),
            recharge=choose("Faster ability recharge", [("n", "off", None), ("2", "twice as fast", "2x"),
                                                        ("5", "five times as fast", "5x"),
                                                        ("f", "a few seconds for most abilities", "fast")]),
            spread=choose("Perfect accuracy", [("n", "off", None), ("h", "half the normal spread", 50),
                                               ("p", "no spread at all", 0)]),
            invulnerable=choose("Invulnerable (no damage from enemies, explosions or teammates)", [off, yes]),
            damage=choose("Bonus damage", [("n", "off", None), ("1", "150% of normal", 150),
                                           ("2", "200% of normal", 200), ("3", "300% of normal", 300)]),
            no_knockback=choose("Immovable (enemy attacks and explosions no longer push or stagger you)", [off, yes]),
            unlock_weapons=choose("Unlock all weapon versions", [off, yes]),
            unlock_skins=choose("Unlock weapon skins (DLC and Twitch skins stay locked)", [off, yes]),
            unlock_perks=choose("Unlock the weapon perk tree (every perk is free)", [off, yes]),
        )
        if chosen(opts):
            return opts
        print("\nPick at least one tool, otherwise there is nothing to install.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", type=Path, help="Space Marine 2 install folder (found via Steam if omitted)")
    ap.add_argument("--install", action="store_true", help="install into the game (otherwise only builds into dist/)")
    ap.add_argument("--uninstall", action="store_true", help="remove SMPT and Unlimited Ammo paks")
    ap.add_argument("--vanilla", action="store_true", help="build from the base game even if Astartes Overhaul is installed")
    ap.add_argument("--ammo", choices=AMMO_MODES)
    ap.add_argument("--grenades", action="store_true")
    ap.add_argument("--consumables", action="store_true")
    ap.add_argument("--spread", type=float, metavar="PERCENT")
    ap.add_argument("--recharge", choices=RECHARGE_LEVELS)
    ap.add_argument("--invulnerable", action="store_true")
    ap.add_argument("--damage", type=float, metavar="PERCENT")
    ap.add_argument("--no-knockback", action="store_true")
    ap.add_argument("--unlock-weapons", action="store_true")
    ap.add_argument("--unlock-skins", action="store_true")
    ap.add_argument("--unlock-perks", action="store_true")
    opts = ap.parse_args()

    if opts.spread is not None and opts.spread < 0:
        ap.error("--spread can't be negative")
    if opts.damage is not None and opts.damage < 0:
        ap.error("--damage can't be negative")
    if not opts.uninstall and not chosen(opts):
        if not sys.stdin.isatty():
            ap.error("pick at least one option, for example --spread 0 (see --help)")
        vars(opts).update(vars(guided()))
        opts.install = True

    game = opts.game or b.find_game()
    if game is None:
        print("Couldn't find Space Marine 2 through Steam. Pass --game \"<install folder>\".")
        return 1
    root = game / "client_pc" / "root"
    mods_dir = root / "mods"
    source_pak = root / "paks" / "client" / "default" / "default_other.pak"
    if not source_pak.exists():
        print(f"Can't find game data at {source_pak}. Pass --game <install folder>.")
        return 1

    if opts.uninstall:
        if mods_dir.exists():
            b.set_installed(mods_dir, [], managed=MANAGED)
        print("Space Marine Power Tools removed.")
        return 0

    overhaul = None if opts.vanilla or not opts.install else b.find_overhaul(mods_dir)
    if overhaul:
        print(f"Astartes Overhaul detected ({overhaul.name}) - building on top of it.")
    try:
        paks, counts = build(source_pak, overhaul, opts)
    except (b.FormatChanged, KeyError) as e:
        print(f"Build failed - the game's data format may have changed: {e}")
        return 1
    print(f"built {', '.join(f'dist/{pak}' for pak in paks)}")
    for option, n in counts.items():
        print(f"  {option}: {n} changed")

    if opts.install:
        mods_dir.mkdir(exist_ok=True)
        b.set_installed(mods_dir, paks, above=overhaul.name if overhaul else None, managed=MANAGED)
        print(f"Installed to {mods_dir}: {', '.join(paks)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
