# Story progress in the save (P4.7)

How Breakdown remembers how far you are in the story, where that sits in the save, which code reads and writes it,
and what a save must hold to start at any of the 192 checkpoints. Worked out statically (no game run) on
2026-11-14, then checked against two real saves (sandbox copies).

Tools: `tools/story_flags.py` (replays the story scripts), `tools/checkpoint_progress.json` (its result for every
checkpoint), `tools/save_checkpoint.py` (writes a test save). Function names: `config/function_names.csv`, section
"Story progress and checkpoint saves".

**In one paragraph:** story progress is a store of **2048 on/off flags** and **1000 numbers**. Scripts switch flags
on as scenes finish ("tutorial 1 done", "burger room done"...). Each chapter has a control script for Derrick whose
`FlagCheck` state walks the scene flags in story order and starts the first unfinished scene. The save keeps a copy
of the store (**numbers at 0x59C4, flags at 0x6964**). The black screen after a checkpoint jump came from a save that
still held the old area's flags and event states: the chapter script then waits for a scene that is not in this
area. The new `save_checkpoint.py` writes the right flags, scene pack and position for each checkpoint.

## 1. The store

| What | Where | Size |
|---|---|---|
| Store task | `[0x2A8E04]`, made by `Progress_Create` 0x27D20 from `Game_CreateWorldTasks` 0x227A0 | |
| Buffer | task +0x40 -> pointer; **flags at +0** (bit `i & 7` of byte `i >> 3`), **numbers at +0x100** (u32 each) | 0x100 bytes of flags = 2048 flags; 1000 numbers |
| Clear | `Progress_Clear` 0x27A70 (new game) | |

| Code | Does | Script command |
|---|---|---|
| `Progress_SetFlag` 0x27C10 (i, on) | flag i on/off | **#769 `Flag_Set`** (wrapper 0xAC640) |
| `Progress_GetFlag` 0x27C80 (i, &on) | read flag i | **#770 `Global_IsOn`** (0xAC660) |
| `Progress_SetNumber` 0x27BB0 / `Progress_GetNumber` 0x27BE0 | number i | **#759 `Global_Set` / #760 `Global_Get`** |
| `Progress_Store` 0x27B40 (numbers dst, flags dst) | store -> save buffer | |
| `Progress_Load` 0x27AD0 (numbers src, flags src) | save buffer -> store | |

The numbers are used a lot by scripts (30,000 `Global_Set` calls) but as working values: **all 1000 are 0 in every
real save seen** (opening, cp02a_02 twice, cp02a_05). Flags 2000-2005 are debug starts (only set while a pad button
is held in `Setting`); **flag 2007** is written by the save code itself (`Save_BuildCheckpoint` sets it to
`0x12AB80(0) != 0` just before copying) and read back on load (`Resume_RestoreObjects` passes it to 0x12C480).

## 2. Where it sits in the save

The save is 0x1FC50 bytes (`UDATA/4e4d0009/<slot>/data.sav`). Full layout as far as known:

| Offset | What | Written by |
|---|---|---|
| 0x04 | save type bits: 1 = area start, 3 = checkpoint (bit 1 set by `Save_BuildCheckpoint` at the end) | |
| 0x08 | checkpoint table index (`Checkpoint_FindIndex` 0x12C660 of the name) | |
| 0x0C / 0x0E | u16 counts of the two event-state lists below | `Save_RecordEvent` 0x28480 |
| 0x10 | value of 0x1125C0 (not decoded) | |
| 0x14..0x24 | play-time / counters 0x29C5E4..0x29C5F0 (0x1C/0x6B08 = save count, max 999) | |
| 0x24..0x58 | 13 dwords copied from 0x29BB1C (the same 13 go into the settings save, `Save_WriteOptions`) | |
| 0x90 / 0xB8 / 0xE0 / 0x120 | area, section, **story-scene pack**, checkpoint name | |
| 0x140 | area check value = `romdata/area/vsn[area id]` | |
| 0x144 + 12*n | **event states**: u16 event id, u16 kind, u16 mode, u16 0, u32 extra (up to 0x600) | `Save_RecordEvent` |
| 0x4944 + 0x84*n | longer records for kind-4 events (up to 0x20) | `Save_RecordEvent` |
| **0x59C4** | **story numbers**, 1000 x u32 (to 0x6964) | `Progress_Store` |
| **0x6964** | **story flags**, 0x100 bytes (to 0x6A64) | `Progress_Store` |
| 0x6A64..0x6ABC | sizes, offsets and counts of the saved-object data at 0x7C30 (0x6A70 = Derrick's block, 0x6A80 = Alex's, 0x6A98 / 0x6AA8 / 0x6AB8 = counts of saved characters / type-0x11B / type-0x102 objects) | `Save_BuildCheckpoint` |
| 0x6AC0..0x6B5F | area-start copies: vsn, index, 0x6AD0 (0x30 bytes from 0x2BB90), counters 0x6B00, section 0x6B10, scene pack 0x6B38 | `Save_BuildAreaStart` 0x28030 |
| 0x6B60 / 0x7B00 | **area-start copy of the store** (numbers / flags) | `Save_BuildAreaStart` |
| 0x7C30.. | saved-object data: first the MI_EVENT list (size at 0x6A6C, 0x1400 = 64 x 0x50, `MiEvent_Collect` 0xC8F30, empty in every save seen), then Derrick's 0x454-byte block (offset at 0x6A70, 0x18A4 in real saves): +0x8 flags, +0xC position (0x94E0), +0x18 Alex's position (0x94EC), +0x28 turn, **+0x2C u16 motion script (11 = bhb_mo_hero), +0x2E u16 AI script he is running** (810 = bhb_ai_s02_HE at cp02a_05, 989 = the burger-room scene script at cp02a_02); then Alex (offset 0x6A80, size 0x6A84: 0 = not there, her 0x454 bytes stay reserved), then saved characters / objects. Full record layout: section 9 | `Save_BuildCheckpoint` |
| 0x1FC1C | 0xBD040119 marker + 4 values (0x12E40) | |
| 0x1FC30 | HMAC-SHA1 signature over 0..0x1FC30 (recomp key = 16 zero bytes) | `Save_WriteSlot` 0x29290 |

There are no separate inventory or power-up fields in the story block: weapons and powers are part of Derrick's
saved data at 0x7C30 (`0x3D7F0` serialises a character) and a few story flags.

## 3. Which code reads and writes it

**Saving.** A save point is an `EV_TYPE_LOAD` event with `SAVE_POINT 1` and `NAME_ID save_cpXX` in the area's
`.evd`. An `EV_TYPE_OBSERVE_AND` watches the trigger box `areahit_cpXX` (mode 2 = Derrick inside) and the save point
(mode 1 = armed) and (likely) sets the save point to mode 2. `EvSavePoint_Update` 0x370F0 then calls
`Save_BuildCheckpoint` 0x29E00 (name, SAVE_PLAYER, SAVE_NAVI). Other `OBSERVE_AND` events disarm save points as the
story moves on (mode 4: the burger room disarms cp02a_03..05). Scripts can also save directly: `Save_Checkpoint`
(#1519, 0x82940) is used for the 12 `save_cpaiXX` checkpoints. `Save_BuildCheckpoint` fills the header, runs
`Progress_Store(save+0x59C4, save+0x6964)`, copies the area / section / scene-pack names from the area task
`[0x2A8DE8]` (+0x2EC / +0x314 / +0x33C), walks every event task with `Save_RecordEvent`, and saves Derrick, Alex and
some characters and objects. `Save_WriteSlot` signs and writes it.

**Loading a checkpoint.** `Resume_CheckpointStep` 0x2A920 (a small state machine on task `[0x2A8E0C]`):
1. `Progress_Load(save+0x59C4, save+0x6964)`; counters back to 0x29C5E4.
2. Load the story-scene pack named at 0xE0 (0x2D120, then waits for 0x2DCC0).
3. Load the area at 0x90 (0x2DD50), wait 10 frames, load the section at 0xB8 (0x2DF10).
4. When the section is in: `Resume_RestoreObjects` 0x2A3F0 puts Derrick and Alex back from 0x7C30, applies flag
   2007, and `Resume_RestoreChars` / `RestoreObj11B` / `RestoreObj102` put saved characters and objects back **by
   event id**. While the level starts, events ask `Save_GetEventMode` 0x28B40 (event id) for their saved mode.

The area-start path (`Resume_Start` 0x2AC10 -> `Resume_AreaStep` 0x2A540) does the same from the copies at
0x6B60 / 0x7B00 / 0x6B38.

**Using it: the chapter control scripts.** Each chapter has a control script for Derrick, `bhb_ai_sNN_HE`, in the
area packs (s02: hon_under + bettou, s03: hon_hon (+ bettou), s04: plant, s06: shaft, kyodo1, gesui, tunnel2, s07:
park, hill, silo, tunnel2, s08: future, future2, s09: park2, hill2, silo2, axis, park3; labo1/labo2 have none).
In s02 and s06 its state `FlagCheck` runs every frame:
- `Area_GetId` (#871, the area id byte 0x29C5F5) picks the branch for this area;
- it tests the scene flags in story order with `Global_IsOn`; for the first scene not done it loads that scene's
  story pack (`Block_Find` #982 / `Block_Load` #866, e.g. `area/hon_under/block_B_s02a02_100_p`) and waits for
  Derrick to walk into the scene's trigger box (`Event_GetMode('areahit_hon_under_room3_mae') == 2`);
- then `Change_<scene>_AI` hands Derrick to the scene's own script (`AI_SetScript` #678, e.g.
  `bhb_ai_s02a02_100_tut3_HE`). That script and the other characters of the scene (`..._NV` Alex, `..._R0`
  researchers) switch the scene's flags on, and control returns to `FlagCheck`.

The `Setting` state of the same script also uses the flags to put doors, items and lights in the right state
(`cmd_850('room0_door_L', 4)` ...), so a save with the right flags rebuilds the area without its event list.
s03, s04, s07, s08 and s09 use other state layouts (`EV_Pack_check`, `NORMAL`, `s08a02`...) that are not replayed
yet.

**Scene order of chapter 2** (from the replay; flag that marks the scene done in brackets):
hon_under: wake (219), tut1+tut2 (239), tut3 (269), burger room / sykj (282), ammo (351, saves `save_cpai02a_01`),
cdky (299), ghel (328), map talk (321); bettou: gwhk (329), 1stt (339), rkrs (364), telr (369), omen (371), pow1
(379), 3tbt (389).

## 4. What each checkpoint needs

`tools/story_flags.py --json tools/checkpoint_progress.json` makes the table; `save_checkpoint.py --progress`
prints it. Per checkpoint:

| Field | How it is found |
|---|---|
| `flags` | **scene** method (chapters 2 and 6: hon_under, bettou, shaft, kyodo1, gesui, tunnel2): the flags on when the pending scene starts, from replaying `FlagCheck` (all trigger boxes reported as touched) and switching on every flag the finished scenes' scripts set with a constant 1 and never 0. **area** method (all other areas): every flag that earlier areas switch on (same rule), nothing of this area yet |
| `scene`, `block` | the pending scene and its story pack (goes to 0xE0) |
| `position` | the checkpoint's trigger box `areahit_cpXX`, Y moved down to the floor (box Y - box height + 1.5) |
| `section` | the section (`area/<area>_X`) whose cells and portals are closest to the box in 3D, height counting 3x (goes to 0xB8) |

The pending scene is the one whose trigger box is closest to the checkpoint's box; on a near tie (within 25%) the
later trigger wins, and checkpoints of a later table chapter never get an earlier scene than the chapter before.
The checkpoint numbers themselves are **not** story order (cp02a_05 is before cp02a_02); the table's chapter
column is.

**Checked against real saves** (sandbox copies, Foster's saves untouched): rebuilding cp02a_05 from a cp02a_02 save
gives exactly the real cp02a_05 save's flags (25), numbers (all 0), area, section `hon_under_B` and pack
`block_B_s02a02_100_p`; Derrick lands 16 units from where the real save had him. For cp02a_02 the scene, pack and
section match; the flags differ by 3 (270 missing: set when the burger scene starts; 354/356 extra).

**Less sure:** the mid-area checkpoints of bettou (several land on the last scene, 3tbt), and every "area" method
checkpoint (hon_hon, plant, labo1, labo2, park..ending): their areas' own scene flags are left off, so the chapter
script there restarts the area's story from its first scene while Derrick stands at the checkpoint. Area starts are
the safest jumps there.

## 5. What `save_checkpoint.py` writes now

Index 0x08, area 0x90, section 0xB8, pack 0xE0, name 0x120, vsn 0x140 (as before), plus:
- numbers 0x59C4 = 0, flags 0x6964 = the table's flags (flag 2007 kept from the input save);
- event-state counts 0x0C / 0x0E = 0 and saved-object counts 0x6A98 / 0x6AA8 / 0x6AB8 = 0, so the level uses its
  own defaults (the input save's event ids belong to its own area; the chapter script's `Setting` rebuilds doors and
  items from the flags);
- Derrick and Alex at the checkpoint's trigger box;
- Derrick's AI script id (+0x2E of his block) = the area's chapter control script (`hero_ai` in the table; for
  labo1, labo2, opening and ending, which have none, the area's earliest own scene script); the MI_EVENT list is
  emptied with the event lists;
- Derrick's power level with full life and stamina for it, his guns emptied where he cannot have any, and Alex's
  record for the two saves her scripts make (P4.7d, section 9). `--keep-weapons` and `--keep-alex` turn these off.

**Why cross-area jumps stayed black (in-game test of the first version, 2026-11-14):** jumps inside hon_under
worked, jumps to bettou loaded the area and then never updated Derrick, with or without the new flags and event
lists. The input save (cp02a_02) was made while Derrick ran the burger-room scene script (id 989), which only
hon_under's pack carries. In bettou that script does not exist, so he is never rebuilt. A real cp02a_05 save holds
810 (the chapter script, in both areas' packs); the rebuilt cp02a_05 now matches it byte for byte in that block.
`--keep-ai` keeps the input's id (for bisecting).

**Slot folders:** each slot needs its own `SaveMeta.xbx` with `Name=GAME nn` next to `data.sav`, or the load
menu shows EMPTY. Copy the input slot's folder, replace `data.sav`, set the Name line.
`--keep-flags`, `--keep-events`, `--keep-pos` and `--block` turn each part off.

## 6. Open

- ~~Chapter 8 (future, future2) scene per checkpoint~~ (done, P4.7b part 1: section 8).
- ~~Chapters 7 and 9 scene per checkpoint~~ (done, P4.7b part 2: end of section 8). s03 (hon_hon) is
  done too (part 3: end of section 8); s04 (plant) has no scene switch. Check the `?` guesses in `SCENE_SCRIPTS` and
  `CH3_SCENES` in game.
- ~~Alex's AI script~~ (done, P4.7d: section 9) for `save_cpai03_01` / `_02`. An input save that holds Alex still
  carries her, on her old script, to every other checkpoint.
- In-scene saves still without a position: `save_cpai04_01`, `05b_01`, `08a_01`, `09c_01`, `09d_01`, `09d_02`,
  `09e_01`. The game saves wherever Derrick stands and no script fixes the spot (`09a_01` does, and is filled in).
  These saves also still get their area's chapter script, not the scene script that makes them.
- ~~labo1 / labo2 have no chapter script: find what drives their story~~ (done, P4.7c: section 7).
- ~~Give lab checkpoints the scene script and number 56 of their own scene~~ (done, P4.7e: end of section 7).
  Check `save_cp05b_09`, `_10` and `_14` in game: their scenes are guesses.
- Decode the 0x84-byte records (0x4944) and the saved-object blocks.
- Carried items (key cards, gas mask, body armour) are mapped but not set per checkpoint.
- Nothing in section 9 has been tried in the game yet.
- Confirm in game (test plan in the PR and in the kit's P4.7 notes).

## 7. What drives the story in labo1 / labo2 (P4.7c)

Found from the area event files and the scripts, not in play. The lab areas have no chapter control script.
Instead, **the level's events hand Derrick each scene's script**, and the scene scripts do the rest.

**1. Events switch Derrick's script.** An `EV_TYPE_OBSERVE_AND` event watches Derrick's trigger box and his current
script. When both match, it writes his new script with `MOVE_TGT HERO`, `MOVE_SUBJECT AI_SCRIPT` and `MOVE_VALUE`
(the script id), and sets `AI_SCRIPT_ARG` to 0. The check `LOOK_FLAG 32` means "not equal", so the event fires once.
In labo1.evd:

| Event | When | Derrick gets |
|---|---|---|
| EVENT_OBSERVE_AND_055 | in `areahit_s05a01_o`, script is not a02 | `bhb_ai_s05a02_010_HE` |
| _056 | in `areahit_s05a02_o` | `..._s05a03_010_HE` |
| _057 | in `areahit_s05a03_o` | `..._s05b01_010_HE` |
| _058 | in `areahit_s05b01_o` | `..._s05b02_010_HE` |
| _059 | in `areahit_s05b02_o` | `..._s05b03_010_HE` |
| _060 | in `areahit_s05b03_o` | `..._s05c01_010_HE` |
| _007 | first trigger box, with the red ceiling alarm light (`obj_keihoutou_aka_tenjo`) off | `..._s05a01_010_HE` |
| _199 | in `areahit_b01_TGS_start` | `..._s05b01_010_HE` [guess: a start point left over from the Tokyo Game Show demo] |
| labo1_J _001 | the labo2 load is done and Derrick is in the last trigger box | `bhb_ai_dummy` (while the area changes) |

In labo2.evd: `areahit_s05c01_o` gives c02, `areahit_s05c02_o` gives c03, `areahit_s05c05_o` gives c06,
`areahit_s05c07_o` gives d01, and `areahit_s05d01_o` gives d02. When `obj_knobdoor_ug_HA_L_LE_999_011` is open
(mode 4), Derrick gets e01.

**2. Inside a scene, scripts hand him on.** Some steps have no trigger box; another script switches Derrick there:
- `AI_SetScriptOf(Hero_GetId(), ...)` #747: chapter 4's `bhb_ai_s04_HE` (plant) gives `s05a01`. The enemy/boss
  scripts `_WU` give c03 to c04, c06_021 to c06_022, c06_022 to c07_010, c07_010 to c07_020, and c07_021 to c07_030.
- `AI_SetScript` #678 from Derrick's own script: c04 to c05, and c07_020 to c07_021.

Every scene script also gives Alex his scene script (`AI_SetScriptOf(Hero2_GetId(), ..._NV)`) or the shared
follow scripts (`bhb_ai_s05a01_GLalex_sx`, `bhb_ai_s05_GLalex_xt`).

**3. Story numbers, not flags, keep the place.** The lab scene scripts set almost no story flags (only 907, 903,
827, 830 and the debug flag 2006). Instead:
- **Number 56 = the lab scene.** Each Derrick scene script sets it when it starts: a01 = 11, a02 = 12, a03 = 13,
  b01..b03 = 21..23, c01..c07 = 31..37, d01 = 41, d02 = 42, e01 = 51. Alex's follow script reads it to choose his
  walking routes (`PATH_CT_LABO1_00` below a value, `PATH_CT_LABO2_00` / `_01` above).
- **Number 50 = messages between Derrick and Alex.** Derrick's scene scripts write negative codes (-1101 ... -4201:
  scene and step). Alex's scene scripts read them and answer with small values (0, 10, 12, 13, 14).

**Other areas** use the same events alongside their chapter scripts:
- hon_hon has 8 (mostly back to `bhb_ai_s03_HE`), and the opening has 1 (gives `s01a01_010_HE`).
- The ending has 1 (`s10a01_010_endg_HE`), and plant has none.
- Counts per area: axis 5, bettou 4, future 4, future2 4, gesui 2, hill 3, hill2 2, hon_under 5, kyodo1 3, park 5,
  park2 2, park3 3, shaft 1, silo 4, silo2 3, tunnel2 2.

**What it means for checkpoint jumps (P4.7e).** Before this, every lab checkpoint gave Derrick the area's first
scene script (a01 / c02) with number 56 at 0, so a later lab checkpoint would replay the first scene's setup where
Derrick stands. Now `story_flags.py` (`LAB_SCENES`) gives each lab checkpoint its own scene's script, and
`checkpoint_progress.json` carries `"vars": {"56": N}` with the value that script sets first thing;
`save_checkpoint.py` writes it into the story numbers. The scene for each save box was picked from where it sits
against the hand-off boxes, the scene block packs (`block_<section>_s05XNN_*`) and the chapter column:

| Scene (56) | Checkpoints |
| --- | --- |
| a01 (11) | labo1, cp05a_02 |
| a02 (12) | cp05a_03, _04, _05 |
| a03 (13) | cp05a_06 .. _09 |
| b01 (21) | cp05a_10 .. _14 |
| b02 (22) | cp05a_15, _16 |
| c01 (31) | cp05a_17, _18 |
| c02 (32) | labo2, cp05b_02 .. _04 |
| c03 (33) | cp05b_05 (on the c03 start box), _06 |
| c04 (34) | cp05b_07 (inside the c04 enemy check box) |
| c06 (36) | cp05b_08 (on the c05 end box), _09 (guess) |
| c07 (37) | cp05b_10 (guess: c07 is started by a boss script, not a box) |
| d01 (41) | cp05b_11 |
| d02 (42) | cp05b_12, _13, _14 (guess: e01 starts when knob door 011 opens, so d02 is the safe pick) |

`save_cpai05b_01` has no box and is left as it was. The jump clears the event states, so doors and bosses start
at their level defaults: a jump past a boss may still meet that boss. Not checked in game.

## 8. The other chapter scripts: s03, s04, s07, s08, s09 (P4.7b)

Only s02 and s06 have the `FlagCheck` state that `story_flags.py` replays. The other five work differently:

| Script | Areas | How it picks the scene |
| --- | --- | --- |
| s03 | bettou, hon_hon | `Loop` polls object and event states every frame (the gas mask, control panel, switchboard, trigger boxes LE_0_010 / 042 / 068 / 092, event `s03_kemumot`) and flags 431-541; `EV_Pack_check` picks a scene pack from its own local numbers 4-9. Eight hon_hon events hand Derrick back to s03 when he walks into their boxes. See "Chapter 3" below. |
| s04 | plant | No scene switch at all: `Normal` waits on object `ds_bg4010`, event `areahit_herinige` and flag 603, then hands over by script. The area has no hand-off events. |
| s07 | park, hill, silo, tunnel2 | Loads `block_AB_s07a02_010_p`, gives Alex his script and then Derrick script 2518; after that the level's events hand Derrick each scene (park 5, hill 3, silo 4 events). Same pattern as the lab. |
| s08 | future, future2 | Flags, see below. |
| s09 | park2, silo2, hill2, park3, axis | Does nothing but set the life group; every scene comes from the level's events (2-5 per area). Same pattern as the lab. |

**Chapter 8 (done).** `Setting` goes to the first scene whose flag is off: 1401 a02, 1406 a03, 1408 a04, 1410 a05,
1412 a06, 1415 a07, 1425 a08, 1426 a09 (all on: clear them and start a02). The scenes switch on only 1401 / 1406
(a02, a03), 1408 (a04) and 1412 (a06); 1410, 1425 and 1426 are never set, so from a05 on the game resumes through
the scene script kept in the save, not through s08. Before this fix every future2 checkpoint got s08 with 1401 /
1406 / 1408 on, so s08 would pick a05, whose script is only in future's pack: Derrick would be left out.
`CH8_SCENES` in `story_flags.py` now gives:

| Checkpoints | Derrick's script | Pick flags on |
| --- | --- | --- |
| future, cpai08a_01, cp08a_02, _03 | s08 (starts a02) | - |
| cp08a_04, _05 (guess) | s08a03_010 | 1401 1406 |
| cp08a_06 | s08 (picks a04) | 1401 1406 |
| cp08a_07, _08 (guess) | s08a05_010; box LE_0_004 then hands a06 | 1401 1406 1408 |
| future2 | s08a06_010 (what Derrick carries in); box LE_0_000 hands a07 | + 1412 |
| cp08b_02 .. _06 | s08a07_010; box LE_0_008 hands a08 | + 1412 |

Where a checkpoint sat between two scenes the earlier scene was picked when the next one starts from a trigger
box, so walking on still hands the later scene. A scan of all 192 checkpoints now finds none whose script is
missing from its area's pack. Not checked in game.

### Chapters 7 and 9 (P4.7b part 2)

`bhb_ai_s07_HE` has no flag checks: it always loads the park block and hands Derrick `bhb_ai_s07a02_HE` (2518),
which only park carries. Every hill and silo checkpoint used to start on it, so Derrick would have been left out
there (23 checkpoints, the same failure as future2). Derrick really walks out of park and hill on
`bhb_ai_s07_HE2` (2511), which only sets the life group, so hill and silo now start on that. `bhb_ai_s09_HE` is the
same kind of do-nothing script, so it stays right wherever no chapter 9 scene has started yet.

The rest comes from the `leareahit_trigger` boxes whose OBSERVE_AND event sets HERO AI_SCRIPT, placed between the
area's save boxes (`SCENE_SCRIPTS` in `tools/story_flags.py`):

| Area | Checkpoints -> Derrick's script |
|---|---|
| park | 02-04 `s07_HE` (area start); 05-08 `s07b02_HE` (07, 08 guess); 09 `s07b02_060_HE` (guess); 10-11 `s07b03_HE` |
| hill | start `s07_HE2`; 02 `s07b04_HE`; 03-05 `s07b05_020_HE` (04, 05 guess); 06-07 `s07c01_000_HE` (guess) |
| silo | start `s07_HE2`; 02-13 and 16 `s07d01_HE`; 14-15 `s07d04_HE` (15 guess) |
| hill2 | 02 `s09a03_HE` |
| silo2 | 07-08 `s09b03_HE` (08 guess); the rest `s09_HE` (their save boxes share spots with the scene boxes, so the order is unclear) |
| axis | all `s09_HE` (every scene box is past cp09d_08; cp09d_09 sits among the room boxes, left alone) |
| park3 | 03 `s09d01_020_HE` (guess); 02 sits on its own scene box |

`python tools/story_flags.py --check` now fails if any checkpoint's script, or a script it always hands on, is
missing from that area's pack (flag-driven pickers such as s02/s06/s08 are skipped; the opening's own hand-off
to chapter 2 is allowed). It finds the 23 old hill/silo problems in the previous data and none now.

### Chapter 3 (P4.7b part 3)

`bhb_ai_s03_HE` stays Derrick's script for most of hon_hon. Its `EVENT_PACK_LOAD` loads each scene pack when he enters
that pack's box, then switches the pack's flag on so it never loads again. A save past a box therefore needs both the
pack and the flag (`CH3_SCENES` in `tools/story_flags.py`); before this, hon_hon saves had neither.

| Box | Pack | Flag | First save after it |
|---|---|---|---|
| `Pack_Load_b01` (lift, basement) | `block_CD_s03b01_010_p` | 431 | cp03_02 |
| gas mask (855, 560, -1752) | - | 452 | cp03_06 (05 is beside it: guess) |
| sprinkler panel (809, 564, -1452) | - | 453, then 454 on the way out | 07 (453), 08 (454) |
| `Pack_Load_b05` | `block_E_s03b04_010_p` | 451 | 08 |
| `Pack_Load_FG` | `block_FG_s03b05_010_p` | 462 | 10 |
| `Pack_Load_H010` (one step past 12) | `block_H_s03c02_010` | 471 | cpai03_01 |
| end of the office scene | `block_H_s03c03_010` | 489, 491 | cpai03_01 |
| `areahit_hon_hon_powerup` | `block_I_s03d02_010` | 513 | cpai03_02 |
| after the switchboard | `block_K_s03e01_010` | 534, 541 | 13, 14, 15 |

- The panel's events switch save 06 off and save 07 on, which fixes their order. 04 and 13 are switched off in the level.
- 488 and 514 mean "just resumed from cpai03_01 / _02": Alex's scripts set them as they save, and clear them on load.
- 542 / 543 are set by `bhb_ai_s03d03_040_HE` as Derrick touches saves 14 / 15. The game has him on that script there,
  but it waits for the switchboard's object state, which our saves do not hold. `s03_HE` takes the roof door by itself,
  so 14 and 15 use that.

**Sections are now picked in 3D.** From above, hon_hon's roof (K) covers the 7F corridor, so cp03_09 would have loaded
the roof and dropped Derrick through the floor. Scored against the section letters in the scene packs' names (81
checkpoints), mismatches went from 23 to 15 with none added. 16 checkpoints moved to another section: bettou, cp02b_08,
_12, cp03_09, cp04_02, cp05a_11 to _13, cp05b_05, cp06c_03, _05, _06, cp08a_07, _08, cp08b_03, _04. Some of the other 15 may be
right as they are: a pack can also be named for the section ahead.

## 9. Powers, guns and Alex (P4.7d)

Found by reading the game's code and scripts; **not checked in game**.

### The character record (0x454 bytes, Derrick and Alex alike)

Written by `CharRecord_Write` 0x3A5C0, `LifeSave_Write` 0x49630 and 0x52690; read by `CharTask_Create` 0x3EDE0,
`Char_ApplySpawnLife` 0x504F0 and 0x52770. Offsets are from the start of the record. All sure unless marked.

| Offset | What |
|---|---|
| +0 / +2 / +0x450 | u16 0x1122, size 0x454, end mark 0x7532. Any other value: the character is not put back (`CharRecord_IsGone`) |
| +4, +8 | event id, task flags |
| +0xC, +0x28 | position, u16 turn |
| +0x18 | second position (Derrick's record: taken as Alex's, a guess) |
| +0x2C, +0x2E | u16 motion script, u16 AI script; +0x30 and +0x34 are their start arguments |
| +0x38 | AI brain data (4 slots) |
| +0xE0 | u16 life flags (1 = dead), +0xE2 u16 class (0 Derrick, 1 Alex) |
| **+0xE4** | **u16 power level** |
| +0xE8, +0xEC | f32 life, maximum life |
| +0xF0, +0xF4 | f32 stamina, maximum stamina |
| +0xF8 | 10 x s16 carried item ids, -1 = empty |
| **+0x10C** | **10 weapon slots of 0x4C bytes**: s16 weapon id (-1 = none), then at +4 the weapon data: u16 clip size, in the clip, chamber size, in the chamber, reserve maximum (-1 = none), in reserve, then flags, mode and range / spread numbers |
| +0x404 | s16 grenade id (-1 = none); +0x410 / +0x412 u16 most / held now |

Derrick's slots: 0 fists (-2), 1 handgun (104), 2 MP5 (94), 3 rocket launcher (401), 4 T'lan laser (445).
`bhb_mo_hero` sets up the slots of everyone but Derrick each time it starts; Derrick's only on a fresh start, so what
the save holds for him survives a load.

### Powers

Powers are not separate fields. Every power comes from the level (the skills panel 0x123C90 reads the same number).
On load the game works out maximum life and stamina again from the level (`Life_InitMax` 0x48B40) and cuts the saved
values to fit.

| Level | Life / stamina | Given by |
|---|---|---|
| 0 | 170 / 0 | start |
| 1 | 250 / 0 | `s02d02_010_pow1` (bettou, flag 379) |
| 2 | 250 / 150 | `s02d03_010_3tbt` (end of bettou, flag 389) |
| 3 | 250 / 150 | `s03_HE` Pow_Up, `s03d03_020` (hon_hon, after `save_cpai03_02`) |
| 4, 5 | 400 / 300 | `s05c07_020`, `s05c07_030` (labo2) |
| 6 | 400 / 300 | `s06a03_020_pow4` (kyodo1, flags 1031-1034) |
| 8 | 600 / 600 | `s08a08_030` (end of future2). 7 is never given |
| 0, then 8 | | axis: `s09c04_020_room0` takes the powers away, the injection in room 3 (`bhb_mo_hero` state 595) gives 8 back |

Derrick's life is also multiplied by the difficulty; the tool takes that factor from the input save. Alex: 400.

`AREA_LEVEL` and `CP_LEVEL` in `tools/story_flags.py` hold the level per checkpoint. Guesses (`level_guess` in the
table), because the checkpoint's own place in the story is a guess: `save_cp02b_04`, `05`, `06`, `08`, `10`, `11`,
`12` (1), `save_cp05b_09`, `10` (3), `save_cp09d_09` (0: its box is between axis rooms 2 and 3). `save_cpai09d_02`
is left as in the input save: no script makes it.

### Guns

**No script hands Derrick a gun.** The `Weapon_Give` calls in the scene motions are only for the other characters. He
picks guns up or takes them from enemies, so what he holds is the player's choice and the input save's guns stay.
Three places empty his hands, which makes "none" certain:

| Script | When | Checkpoints set to none |
|---|---|---|
| `s02a02_100_tut3` (0x51D10: guns, rounds, grenades) | end of the tutorial, flag 264 | `opening`, `hon_under`, `save_cp02a_02` to `_05` |
| `s07d05_010` (0x529A0: guns and items) | end of silo | `future` |
| `s09c04_020_room0`, `s09c04_030` (same) | axis | `park3` |

Later checkpoints in future, axis and park3 are left alone: he may have picked something up by then. The tool empties
only what 0x51D10 does; it does not remove items.

### Alex

Her record has the same layout, so her AI script is at +0x2E too. `Resume_RestoreObjects` 0x2A3F0 only makes her when
the size at 0x6A84 is not 0. In hon_hon the level's own Alex (`obj_navi_skin_shimono_L_LE_0_000`) waits until `s03_HE`
switches her on while loading a scene pack that these two saves mark as already loaded (flag 491). So without a record
she would likely be missing.

| Save | Her script | Where her script puts her on load |
|---|---|---|
| `save_cpai03_01` | 198 `bhb_ai_s03c03_010_grn_NV` (flag 488) | 986.74, 560.58, -1486.26 |
| `save_cpai03_02` | 199 `bhb_ai_s03d02_010_rng_NV` (flag 514) | 708.86, 596.0, -1793.83 |

If the input save has Alex, only her position and scripts change. If not, the tool makes a plain record: the marks,
motion script 11, full life, empty hands (`bhb_mo_hero` arms her). The fields come from the code that reads them; that
a made-up record loads well is a guess until someone tries it.
