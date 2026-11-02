# Space Marine Power Tools — Warhammer 40,000: Space Marine 2

A set of options for Space Marine 2 that the installer lets you mix: infinite ammo, unlimited grenades, perfect accuracy, invulnerability, bonus damage, no knockback, and weapon version and skin unlocks. At least one option must be picked. Combat options are PvE only.

**Players:** download the mod from [Nexus Mods](https://www.nexusmods.com/warhammer40000spacemarine2/mods/626). This repo is the source that builds it. The mod was called Unlimited Ammo before version 2.0.0.

I hope it keeps working through future game updates. If an update breaks it, I will post a fixed version as soon as I can.

## What it changes

The paks are built from the installed game's files. Each option edits a fixed set of game files, and the options that share a file are built into the same pak. That way any mix of options installs together without one pak overriding another.

| Pak | Options | Files |
|---|---|---|
| Combat | Infinite ammo, perfect accuracy, immovable | `firearm_library_pve.sso`, `firearm_modificators_library.sso`, and for immovable `damager_descriptions_library.sso` plus the enemy melee weapon files |
| Abilities | Unlimited grenades | `ability_library.sso` |
| Difficulty | Invulnerable, bonus damage | `difficulty_presets_library.sso` |
| WeaponUnlock | Unlock all weapon versions | `weapon_mastery_progression_library.sso` |
| SkinUnlock | Unlock weapon skins | `weapon_appearance_library_pve.sso` |

A file an option leaves unchanged is not written into the pak.

| Option | What it changes |
|---|---|
| Infinite ammo, unlimited reserve | Sets `isInfiniteAmmo = True` on every `ClipSettings` block |
| Infinite ammo, no reload | Same, plus `isInfiniteClip = True` |
| Both ammo modes | Also zero heat per shot and continuous heating, clear the overheat shooting locks, and give the underbarrel grenade launcher a 999 reserve (stock is 0) |
| Unlimited grenades | Adds an `EnergyTimerRegen` (recoverSpeed 200) to frag, krak, and shock grenades |
| Perfect accuracy | Scales `minBulletSpread`, `maxBulletSpread`, `minSpreadAngle`, and `maxSpreadAngle` on player weapons to 50% or 0%. Enemy weapons are left alone |
| Invulnerable | Adds a −100% `*_SENSITIVITY` modifier for every damage source to the player in each PvE difficulty |
| Bonus damage | Adds a firearm and melee damage modifier to the player in each PvE difficulty (150%, 200%, or 300%) |
| Immovable | Zeroes impulse and heavy-hit stagger on enemy damagers, enemy shots, and enemy melee weapons, and turns off `canDamageSelf` on PvE damagers |
| Unlock all weapon versions | Zeroes `requiredExperience`, `requiredBlueprintData`, `moneyCost`, and `blueprintDataToMaster` on every weapon tier and version, and removes the `honorShopLock` blocks. Heroic versions are untested |
| Unlock weapon skins | Removes the `honorShopLock`, `hordemodeRewardLock`, `pveMissionLock`, and `researchCenterRewardLock` blocks from the PvE skin library. `requiredDlcLock` and `prosEntitlementLock` stay |

The grenade charges stay a small finite pool on purpose. Grenade pickups spawn one model per charge, so the game's infinite ability resource (2^31-1 charges) crashes on load.

PvP combat data (`*_pvp.sso`, the PvP damager group, and the custom difficulty presets) is never touched. The one exception is unlock all weapon versions: the game keeps PvE and PvP weapon progression in a single file, so that option unlocks versions in PvP too.

## The installer

`release.py` builds one pak for every combination of options (27 in all) and writes a FOMOD installer. The first screen is a pick-at-least-one list of tools. Tools with levels get a follow-up screen that only appears when the tool was picked. Every combination installs to the same file name (`SMPT_Combat.pak`, `SMPT_Abilities.pak`, `SMPT_Difficulty.pak`, `SMPT_WeaponUnlock.pak`, or `SMPT_SkinUnlock.pak`), and the pattern matching the most flags has the highest priority. The loose paks are also in the zip under `Manual install` for anyone not using a mod manager.

## Astartes Overhaul compatibility

With `--install`, `smpt.py` looks for an enabled `wa_astartes*.pak` in the game's mods folder. If it finds one, it patches Overhaul's copies of the files instead of the base game's, so both mods' changes are kept. Overhaul's files are never redistributed. Each player builds from their own copy.

Earlier entries in `pak_config.yaml` take priority over later ones. The script therefore lists its paks directly above Overhaul. Pass `--vanilla` to skip detection.

## Requirements

- Python 3.10+
- Space Marine 2 installed through Steam (or pass `--game "<install folder>"`)

## Usage

```
python smpt.py                                       # guided install: asks which options you want
python smpt.py --install --ammo no-reload --spread 0 # skip the questions
python smpt.py --install --damage 250 --invulnerable # any percent works on the command line
python smpt.py --uninstall                           # remove everything this mod installed
python test_build.py                                 # check the patches against your game data
python release.py                                    # build the Nexus zips and page text into dist/
```

## Releasing after a game patch

1. `python test_build.py`
2. Bump `VERSION` (and `GAME_VERSION` after a game patch) in `release.py`, and add a changelog entry at the bottom of `release/nexus_description.txt`
3. `python release.py`
4. Upload `dist/SMPT-<version>.zip` (main) and `dist/SMPT-Patcher-<version>.zip` (optional) to Nexus, and paste `dist/nexus_description.txt` into the mod page.

## Layout

- `smpt.py`: the options, the guided install, and the paks they build. It also ships to players as the Patcher.
- `build_mod.py`: the ammo and grenade patches that `smpt.py` builds on, pak writing, and pak_config.yaml handling. Its own command line is the original Unlimited Ammo installer.
- `release.py`: packages the FOMOD installer zip, the Patcher zip, and the Nexus description.
- `release/`: templates for the README, the Nexus page, and `Run_Patcher.bat`.
- `test_build.py`: sanity checks for every patch, the installer XML, and the guided install.
- `tools/`: helpers for listing, searching, and extracting files in game `.pak` archives.
