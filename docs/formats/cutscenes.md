# Engine-drawn story scenes (P4.8)

How Breakdown runs the story scenes it draws itself (not the `.xmv` movies): camera, who moves when, lines, sounds,
and how control leaves and returns to the player. Worked out on 2027-01-01 from the code, the scripts and the data
files only. **Nothing here was checked in a running game.**

Tool: `tools/cutscene_dump.py <scene>` prints a scene as a timeline; `--list` and `--count` cover all scenes.
Related: [aas2.md](aas2.md) (scripts), [skeleton_animation.md](skeleton_animation.md), [captions.md](captions.md),
[sound.md](sound.md), [save_story.md](save_story.md).

**In one paragraph:** there is no timeline file. Each character in a scene has its own **director** script, a list of
steps. A step puts the character on a small **clip script**, and the clip script starts one **motion set**: body,
hands, face, camera, caption and voice together. The director goes to its next step when the clip ends, a time has
passed, a flag is set, or Derrick walks into a box. The camera is an ordinary animation with three tracks, played on
Derrick, and it *is* his eyes. Derrick cannot act because a clip script has replaced his normal move script, and in
some scenes the pad is also unplugged from him.

Labels: **sure** = read directly in code or data; **likely** = fits all the evidence, one link not traced;
**guess** = an idea.

## 1. The parts of a scene

| Part | Where it is | Driven by |
|---|---|---|
| Director, one per character | script `bhb_ai_sNNxNN_NNN_<who>` (HE Derrick, NV Alex, BN Burns, ...) | level event `CHAR_CREATE` / `AI_SCRIPT`, or `AI_SetScript` #678, `AI_SetScriptOf` #747 |
| Clip script | script `bhb_mo_sNNxNNNNN_<who>_<line>` | `AI_SetMotScript` #456, `AI_SetMotScriptNow` #1003 |
| Motion set | block at character +0x5B8C | `Motion_PlaySet` #878, #879, `Motion_PlaySetEx` #950, #951 |
| Animations | `gym_sNNxNN_NNN_<who>_<part>_<line>`: BD body, HL / HR hands, FC face, CM camera | the motion set |
| Line on screen | caption id in the `cap_s*` files | the motion set, a level sound, or `Caption_Play` #532 |
| Voice | sound stream `ds_sNNxNN_NNN_<who>_VO_<line>` | the motion set, or a level sound |
| Other sound, music | level sound `ds_*` switched by `Obj_SetMode2` #624, `Obj_SetModeIfNew` #648, #850 (2 = on, 3 / 4 = off) | directors |
| Fades, movies | #925, #926, #1517, #1518; `Movie_Play` #1254 | directors |
| Scene data on disc | packs `block_*_sNNxNN_NNN*` (132 of them hold scene animations) | `Block_Load` #866, `Block_LoadAsync` #867 |

Some scenes have no director of their own: a chapter-wide script such as `bhb_ai_s07d04_HE` runs Derrick's part.
The tool finds those and prints only the steps that belong to the scene.

## 2. The motion set (sure)

Argument order, from the command wrappers 0x9EB30 and 0x9ED90:

    Motion_PlaySet  (#878)  face, left hand, right hand, body, CAPTION, voice stream, SYNC GROUP
    Motion_PlaySetEx(#950)  LOOK MODE, CAMERA, then the same seven
    Motion_SetFaceHands (#209)  face, left hand, right hand, body: older way, animations only, a few clips
    #879 / #951             as #878 / #950, with a sound bank and tone instead of the stream name

-1 means "none". The names in `config/aas2_natives.csv` are off: in #950 `b` is the camera, in both `animProp` is the
caption id and `flag` is the sync group.

| Offset | Meaning | Offset | Meaning |
|---|---|---|---|
| +0x02 | state (below) | +0x30 | camera animation |
| +0x0C / +0x10 | voice stream / 3D sound handle | +0x32 | face |
| +0x14 / +0x16 | tone / bank | +0x34 / +0x36 | left / right hand |
| +0x1C | sync group | +0x38 | body |
| +0x28 / +0x2C | time waited / frames waited | +0x3A | caption |
| +0x2E | look mode | +0x3C | voice stream name |

`MotionSet_Update` 0x60430 runs it each frame, from `Char_Update`:

1. Put every animation on its first frame at speed 0 (0x5FE10) and ask for the voice stream.
2. If there is a voice, wait until it has loaded, for at most 120 frames (2 s, constant 0x21105C).
3. If the sync group is not 0, wait until every character in that group is ready too (0x602E0), for at most
   180 frames (3 s, constant 0x211180).
4. Start everything together (0x5FF70): speed 1 on all parts, and the caption.
5. Play until the camera, body and face clips have ended (0x60010).

So picture, voice and text stay together because they **start** together. Nothing found re-aligns them later.
Scripts use sync group 0 (1701 calls), 1 (211) and 2 (10). 692 of the 1922 calls name a voice stream.

**How a clip ends (sure).** The clip script tests `MotionSet_IsPlaying()` and then calls command #455, which stops the
script (0x5F0D0, 0x5EDE0, 0x5ED30). The director sees `AI_CharIdle()` (#454) become 1. A looping clip never calls
#455: it holds until the director gives another clip.

**If the character is hit.** The clip scripts also carry hit code: 413 motion-set calls take their body from a
variable. In every one the possible values are among the same eight hit and death animations (`..Yarare..`, `..Die..`,
`gym_YR_NN_BD_Fda..`). They are not part of the scene, and the tool prints them as a note.

## 3. The camera (sure, except where marked)

A camera path is **data**: a normal animation `gym_*_CM_*`. 306 exist and 298 have exactly these three tracks:

| Track type | Content |
|---|---|
| 0xB | position x, y, z |
| 7 | rotation x, y, z |
| 0xF | one number: vertical view angle in radians (1.1865 = 68 degrees, 1.1426 = 65 degrees) |

- The clip sits in the slot at character +0x4934 (animation id at +0x4936). `CamAnim_Update` 0x860C0 samples it only
  when the look mode is 2, 3 or 6 **and** it has three tracks. The matrix goes to +0x48F0, the view angle to +0x4930.
- `Look_Update` 0x5C910 then builds the eye view: character matrix x clip camera, turned by 180 degrees. Jump table
  0x5D404 picks the variant:

| Look mode | View | Used with a camera in scene clips |
|---|---|---|
| 2 | the clip only, the player cannot look around | 107 |
| 3 | the clip plus a turn read from the stick axes (`Script_PadAxis0` / `1`, in 0x5C270) | 57 |
| 6 | the clip plus the stored look angles | 0 |

- **Space:** positions are relative to the character. Scenes that need an exact spot first call `Char_SetPos(0,0,0)`
  and `Char_SetYaw(0)`, which makes the numbers area coordinates. Example: the `s03c02_020` loop has its camera at
  (988, 569, -1389) and its body root at (988, 565, -1387). Others start near (0, 15, 1), which is head height where
  the character already stands.
- **Guess:** mode 3 is meant for "hold" moments. It fits `s07d04_050`, where the pad is given back in the same step
  that switches from mode 2 to 3.

## 4. Taking and giving back control

There are two separate locks.

1. **The clip script (sure).** Derrick's moves live in the script `bhb_mo_hero` (id 11). On any other clip script none
   of that code runs, so there is no walking, fighting or picking up. Clip scripts carry their own small piece of
   look-turning code. Control returns with
   `AI_SetMotScript(bhb_mo_hero)`. Most scenes use only this lock.
2. **The pad (sure).** `AI_PadTake(1)` (#668, 0x83930) unplugs the controller: 0x54610 saves the port number of
   Derrick's key record and sets it to -1, then clears the held keys. With port -1 the character reads the script's
   own make-believe pad (likely how a director walks Derrick around). `AI_PadTake(0)` puts the port back
   (0x54650). Only Derrick's directors use it, 76 times.

Nearby: `#727` switches the life lock (1 = cannot be hurt), and story flags are set at the end of the scene, so a
reload does not replay it ([save_story.md](save_story.md)).

## 5. Timing (sure)

Script time and clip time are both in frames at 60 a second (0x599C0 multiplies seconds by 60), whatever the real
frame rate is. Two checks from data:

- A 181-frame loop is paired with the test `State_Time() > 181`.
- In `s01a01_010` the voice starts at timer 475, its caption pages last 15.15 s = 909 frames, and the script moves on
  at timer 1404. 475 + 909 = 1384, just inside.

Directors talk to each other through story flags, or a number: `AI_SetValueF88(0, 1000)` in one and
`Char_GetF88(HERO, 0) == 1000` in another.

## 6. Walk-through: `s01a01_010`, waking up (chapter 1)

Two characters: Derrick (`bhb_ai_s01a01_010_HE`) and the man at the bed (`bhb_ai_s01a01_010_WU`, spawned by the level
as `GLEN`). Times are worked out from the scripts. Loading can add a little.

| Time | Who | Step | What happens |
|---|---|---|---|
| 0.00 | Derrick | Setting | Placed at (-300, -160, 88). Clip `hero_sleep`: camera `HE_CM_BreathAct_lp`, look mode 2, 65 degrees, looping. **Control is gone**: he is off `bhb_mo_hero`. |
| 0.00 | GLEN | Setting, Talk_00 | Stands on the shared moves and waits for Derrick's number to become 1000. |
| 2.00 | Derrick | WhiteInWait | Starts timer 0. |
| 9.92 | Derrick | Voice | Timer reaches 475. Level sound `ds_s01a01_010_WU_VO_Total` on, with caption 486 (7 pages, 15.15 s). The camera still loops. |
| 25.40 | Derrick | Talk_00, Talk_01 | Timer reaches 1404. Sets the number to 1000, then starts clip `hero_hey`: camera `HE_CM_HeyAct`, 20.02 s, sync group 1. Timer restarts. |
| 25.40 | GLEN | Talk_01 | Sees 1000 and starts `wu_hey`: body, face, voice `.._VO_Hey`, caption 489, sync group 1. Both clips hold on frame 0 until both are ready, then start together. |
| +2.95, +5.25 | GLEN | | The two pages of caption 489. |
| 38.73 | Derrick | Talk_End | Timer reaches 800: fade out to white over 180 frames, over the rest of the clip. |
| 41.73 | Derrick | Event_End | Story flag 1 on, GLEN removed, a trigger box switched off. |
| 41.90 | Derrick | Event_End_2 | `AI_SetMotScript(bhb_mo_hero)`: **control is back**. He goes on with the chapter 2 director `bhb_ai_s02_HE`. |

The camera clip is 20.02 s but is cut off after about 16.5 s, behind the white screen.

Also read through by hand: `s02d02_010` (chapter 2, pad lock plus three clips in a row), `s07d04_050` (chapter 7,
three characters, sync group 2, Derrick's part in the chapter script) and `s09c04_010` (chapter 9, pad lock, pack load,
one camera clip, fade).

## 7. Count over all scenes

From `--count`:

| | |
|---|---|
| Scene ids with scripts | 244 |
| ... with clips that play | **170** |
| ... only gameplay scripts (no clips) | 59 |
| ... clips exist but nothing starts them | 15 |
| Clip scripts | 1185, of which 314 are never started (left-overs) |
| Scenes read fully | **163 of 170** |

"Read fully" means every clip the scene starts has known animations, camera, caption and sync. It does **not** mean
every time is known: a step that waits for a fight, a trigger box or another character prints as `WAITS`.

What is missing in the other 7:

| Missing | Scenes |
|---|---|
| The animation is in no pack on the disc | `s02b04_010`, `s02d02_020`, `s02d03_010`, `s03d02_010` |
| The animation is chosen by a number set elsewhere | `s05c07_030`, `s09a04_030` |
| The caption id (645) has no text | `s10a01_011` |

Checks run on the tool: every scene prints without an error; all 871 started clip scripts appear in their scene's
printout; all 164 camera clips used decode; of 662 motion sets with a caption, 632 start their last page before the
clip ends. In the rest, 15 have no animation to compare with and 15 run past it, mostly face-only or looping clips.

## 8. Corrections to other files (not changed here)

1. **Greater and less are swapped** in `tools/aas2_dis.py` (`CAL_OPS`) and [aas2.md](aas2.md). The handlers in table
   0x24D580 say 7 `gt` (0xAA6F0, `setg`), 8 `ge`, 9 `lt` (0xAA750, `setl`), 10 `le`; and 40 `fgt`, 41 `fge`, 42 `flt`,
   43 `fle`. `cutscene_dump.py` corrects this for itself. `tools/story_flags.py` uses the swapped table, so its
   checkpoint results should be run again after the fix. Whether any of them change is not known.
2. **Command #455 is `Script_End`**, not `State_Restart`.
3. The argument names of #209, #878, #879, #950 and #951 (section 2).

## 9. Still open

- What fills the record that look mode 3 uses for its turn limits (pool 0x2A9EE0, index at look +0xDC).
- The 8 camera animations that do not have three tracks: `CamAnim_Update` skips them.
- Which scenes can be skipped with a button, and how.
- Everything above, in a running game.

## 10. Names to add

Functions: 0x60900 `MotionSet_Play`, 0x60A50 `MotionSet_PlaySelf`, 0x60AA0 `MotionSet_PlayOther`,
0x60430 `MotionSet_Update`, 0x5FE10 `MotionSet_ApplyHeld`, 0x5FEE0 `MotionSet_HoldFrame0`, 0x5FF70 `MotionSet_Go`,
0x60010 `MotionSet_IsFinished`, 0x600B0 `MotionSet_Time`, 0x60120 `MotionSet_UpdateBankVoice`,
0x601E0 `MotionSet_Init`, 0x602E0 `MotionSet_GroupReady`, 0x60390 `MotionSet_GroupGo`, 0x60860 `MotionSet_Stop`,
0x60C10 `MotionSet_IsPlaying`, 0x860C0 `CamAnim_Update`, 0x861E0 `CamAnim_Reset`, 0x590B0 `CamAnim_SetFrame`,
0x59050 `CamAnim_SetIfNew`, 0x5C910 `Look_Update`, 0x5C270 `Look_StickTurn`, 0x5D480 `Look_SetMode`,
0x54610 `Key_DetachPad`, 0x54650 `Key_RestorePad`, 0x53B60 `Key_Clear`, 0x535A0 `AI_SetPadTaken`,
0x3CFB0 `Char_ScriptStopped`, 0x5F0D0 `Runner_End`, 0x5ED30 `Runner_Stop`, 0x5EC40 `Runner_Load`,
0x5EDE0 `Runner_Update`.

Commands: #455 `Script_End`; #454 `AI_ClipEnded` (now `AI_CharIdle`).
