SPACE MARINE POWER TOOLS - Warhammer 40,000: Space Marine 2
Version {version} - works on game patch {game_version}
{author_line}
WHAT IT DOES
------------
Space Marine Power Tools is a set of options. The installer asks which ones
you want, and you must pick at least one. Mix them however you like.

  Infinite ammo             Reserve ammo never runs out (you still reload), or
                            magazines never empty (no reload). Both modes also
                            stop weapons overheating. Heavy weapons have no
                            reload, so their magazines never empty either way.
  Unlimited grenades        Frag, krak and shock grenades refill about half a
                            second after each throw.
  Unlimited consumables     Healing injectors, combat stimulants, steroids,
                            prometium cans, melta charges and buff crates refill
                            about half a second after each use.
  Faster ability recharge   Class abilities (jetpack, grappling hook, auspex scan,
                            shoulder guns) recharge 2x, 5x, or in about 3 seconds.
                            Drain rates are untouched. Also applies in PvP.
  Perfect accuracy          Your weapons' bullet spread is cut to half, or removed.
  Invulnerable              You take no damage from enemies, explosions or teammates.
  Bonus damage              Your firearm and melee damage is 150%, 200% or 300% of normal.
  Immovable                 Enemy attacks no longer push or stagger you. Your own
                            grenades and explosions stop pushing and hurting you.
  Unlock all weapon versions
                            Every weapon version unlocks without spending experience,
                            money or blueprint data. You may need to unlock a weapon's
                            first section yourself before its other versions open.
                            Heroic versions keep their lock and cost no honor.
  Unlock weapon skins       Skins earned from the honor shop, horde mode, missions and
                            the research center unlock. DLC and Twitch skins stay locked.
  Unlock weapon perks       Every weapon perk is free, and both perks in an exclusive
                            pair can be taken.

Everything applies to Campaign and Operations/Siege. PvP (Eternal War) is NOT
affected, except that weapon versions and perks also unlock in PvP and faster ability
recharge also applies there, because the game keeps weapon progression, perks and
abilities for both modes in one file. Enemy weapons are never changed, so enemies keep their own accuracy.


INSTALL - VORTEX / MOD ORGANIZER 2
----------------------------------
Install the main file normally. The first screen lists the tools. Tick the ones
you want. Tools with levels, such as bonus damage, show a second screen.
To change your choices later, reinstall the mod.


INSTALL - MANUAL
----------------
The "Manual install" folder holds one pak for every combination, in six
folders. Each folder covers a separate set of game files.

  Combat        infinite ammo, perfect accuracy, immovable
  Abilities     unlimited grenades, unlimited consumables, faster ability recharge
  Difficulty    invulnerable, bonus damage
  WeaponUnlock  unlock all weapon versions
  SkinUnlock    unlock weapon skins
  PerkUnlock    unlock weapon perks

1. Open: <game folder>\client_pc\root\mods
   (create the "mods" folder if it doesn't exist)
2. From each folder that has a tool you want, copy ONE pak. The file name lists
   its tools. For example, "SMPT_Combat_NoReload_Spread0.pak" has no reload and no
   spread. Copy at most one pak from each folder, never two from the same folder.
3. Open pak_config.yaml in that folder (create it if missing) and add a pair
   of lines for each .pak you copied, for example:

     - pak: SMPT_Combat_NoReload_Spread0.pak
       disabled: false
     - pak: SMPT_Difficulty_Damage200.pak
       disabled: false


UNINSTALL
---------
Vortex/MO2: remove the mod.
Manual: delete the .pak files and their lines in pak_config.yaml.


UPGRADING FROM UNLIMITED AMMO
-----------------------------
This mod was called Unlimited Ammo before version 2.0.0. Its paks replace the
same game files as the Combat and Abilities paks here, so the two cannot be
installed together. Remove UnlimitedAmmo.pak, UnlimitedAmmo_NoReload.pak and
UnlimitedGrenades.pak from the mods folder, along with their lines in
pak_config.yaml, if they are still there after updating.


AFTER A GAME UPDATE
-------------------
If the game crashes after a patch, remove this mod and wait for an update.


CONFLICTS
---------
Space Marine 2 mods replace whole files. Any mod that changes these files
will conflict. The mod listed HIGHER in pak_config.yaml wins.

  Combat       ssl/weapons/creator/firearm_library_pve.sso
               ssl/weapons/creator/customization/firearm_modificators_library.sso
               ssl/damage/damager/damager_descriptions_library.sso (immovable)
               the enemy melee weapon files in ssl/weapons/melee/weapon_descriptions/melee_weapon_descs (immovable)
  Abilities    ssl/abilities/ability_library.sso
  Difficulty   ssl/game_mode/difficulty_system/difficulty_presets_library.sso
  WeaponUnlock ssl/main/user/progression/weapons_mastery/weapon_mastery_progression_library.sso
               ssl/main/user/honor_shop/honor_shop_library.sso (heroic prices)
  SkinUnlock   ssl/main/user/progression/weapons_mastery/appearance/weapon_appearance_library_pve.sso
  PerkUnlock   ssl/main/user/progression/weapons_mastery/perks/weapon_perks_progression_library.sso

Known conflicts: Primarch - Power Fantasy and other infinite-ammo mods.
Turn off any other infinite-ammo mod before using this one.


ASTARTES OVERHAUL
-----------------
{overhaul_section}


CO-OP
-----
Works best solo or when you are the host. Please don't use it in public
lobbies with strangers.


REPORTING BUGS
--------------
If something goes wrong, please say which options you had selected in the
installer, including the levels for infinite ammo, ability recharge, perfect
accuracy and bonus damage. Also say which weapon or ability you were using.
There are too many combinations to test every one, so knowing yours helps
narrow the problem down.
