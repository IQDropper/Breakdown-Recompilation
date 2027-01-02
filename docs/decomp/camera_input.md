# Camera and player input (P5.6)

How a stick or button becomes an action, and how the first-person view is made each frame. Everything here
was read from the code and from Derrick's motion script. **Nothing was checked in the running game.** Guesses
are marked as guesses. Names and proof per function: `config/function_names.csv`, section "Camera and
player input". The data side of cutscenes is in `docs/formats/cutscenes.md`.

Angles are 16-bit: 0x10000 is a full turn, 0x71C is 10 degrees.

## Short version

**Input.** `Input_PollGamepads` reads the pads. `Pad_UpdateAll` applies the button layout. `Key_Update`
makes each character's own copy: dead zone, inverted look, masks, and a history of 480 samples. Derrick's
script (`bhb_mo_hero`) reads that copy and decides what he does. So the game code has no "walk" or "punch"
function tied to a button: those choices are in the script.

**Camera.** The left/right look turns Derrick's whole body. Only up/down is a true camera angle.
`Look_BuildEyeMatrix` takes his head bone (or a camera animation), adds the look angles, a blend and any
shake. `Camera_SetFromHero` turns that into the world camera, and `View_DrawAll` draws it. The field of view
is a fixed 65 degrees, measured left to right.

## 1. From pad to action

| Step | Function | What it does |
|---|---|---|
| 1 | `Input_PollGamepads` 0x18C5A0 | XInput state into 0x434038 + port*0xDC. Sticks become -256..255. A, B, X, Y, Black, White and the triggers count as pressed over 30 of 255. |
| 2 | `Pad_UpdateAll` 0x22E80 | Runs steps 3 and 4 for 4 ports and 4 players. If 0x2A8C70 bit 0 is set it clears everything for one frame instead. |
| 3 | `Pad_ReadPort` 0x22B50 | Raw block for menus, 0x2988B0 + port*100. The stick also works as a D-pad here. |
| 4 | `Pad_ApplyLayout` 0x22C80 | Game block, 0x29BE70 + player*0x1B0, with buttons moved by the layout. Triggers need over 140. Sticks are copied as they are. |
| 5 | `Key_Update` 0x540E0 | One item per character: dead zone, look invert, masks, history (section 2). |
| 6 | Script pad commands | `Pad_Pressed`, `Pad_MoveAngle` and so on, run inside `Char_Update`. |

Order inside `CharTask_Update`: choose the current pad item (`Key_SetCurrent`) and virtual pad, run the AI
brain step, tell the pad code if there is a lock-on target (`Key_SetLockOn`), `Key_Update`, `Char_Update`
(script and eye matrix), then `Key_EndFrame`. The hero's task finishes with `Camera_SetFromHero`.

### Button and stick layouts

- `Pad_SetLayout` 0x22A10 copies one of 8 button rows (0x241958, 16 bytes each). The menus offer fewer; code
  that uses the number treats anything over 4 as 0.
- It also copies a stick row (0x241944, 4 bytes), but `Pad_ApplyLayout` never uses it. The stick swap is
  done later, by `Key_GetAxis` and `Key_GetAxisLockOn`.

| Stick layout option | No lock-on | Locked on |
|---|---|---|
| 0 (also 2 and 3 if they are ever set) | left stick left/right **turns**, right stick left/right **side-steps** | left side-steps, right turns |
| 1 | left side-steps, right turns | the same |

So option 1 is the usual modern setup all the time, and option 0 only becomes that while locked on. In every
layout, left stick up/down walks and right stick up/down looks.

### Dead zones

There are two, one after the other:

1. `Key_UpdateItem` 0x53CA0: the low 5 bits are dropped, then anything under 65 of 256 (25%) becomes 0.
   It is done per axis, and the value is not stretched afterwards.
2. The script commands divide by 220, so full speed comes at 86% of the stick. `Stick_Tilt` and `Stick_Angle`
   then drop each axis under 0.3 again.

A cut per axis, instead of by stick length, pulls small diagonal moves onto the straight directions. That
may be part of why the original feels stiff (a guess).

### Look speed

The script does it, not the C code. Turning is `Move_SetTurn(stick * step * m)`, and up/down is `Look_SetSpeed`
with steps from 0.3 to 2.1 (2.6 in one place). `m = (look speed option + 2) / 4`; the default option is 2, so m = 1.
Walking speed is `(tilt - 0.2) / 0.8`.

### The option word

`[[0x29F6D8] + 0x58] + 0xC + slot*4`. Slot 4 is the single-player profile (`Option_ApplyMain`).

| Bits | Option | Getter |
|---|---|---|
| 0-2 | look speed | 0x20870 |
| 3-4 | stick layout | 0x20930 |
| 5-7 | button layout | 0x20AB0 |
| 8 | invert look | 0x209E0 |
| 9 | unknown, goes to status +0x799C bit 0 | 0x20B60 |
| 10 | rumble | 0x20C20 |
| 12 | unknown, goes to status +0x799C bit 1 | 0x20CE0 |

## 2. The per-character pad item (key_mgr)

Pool 0x2A9BA8, named `key_mgr` in the game, 0x1E3C bytes per item. The slot number is at task +0x140.
0x244C1C holds the slot that the script commands read.

| Offset | Type | Meaning |
|---|---|---|
| +0x00 | s16 | 1 when this character has a lock-on target |
| +0x02 | s16 | port; below 0 = read the virtual pad |
| +0x04, +0x06 | s16 | AI has the pad; the port to give back |
| +0x08, +0x0C | u32 | buttons now; buttons last frame |
| +0x10, +0x14 | s32 | right stick left/right; up/down (up is negative, flipped by invert look) |
| +0x18, +0x1C | s32 | left stick left/right; up/down (up is negative) |
| +0x20 | s16 | off: everything reads 0 (set on death) |
| +0x22, +0x24 | u16 | buttons hidden this frame; hidden until cleared |
| +0x26..+0x2C | s16 x4 | axis locks for this frame |
| +0x2E | s16 | frames left to ignore input |
| +0x30 | float | seconds without input |
| +0x34, +0x38 | s32 | history position; history size |
| +0x3C | 0x10 x 480 | history: 4 axes, buttons, frame time |

The history is for timing moves. `Key_PressedInTime` asks "was this button pressed in that window?", and the
flick tests ask "did the stick just cross this limit?". The script commands
`Pad_Flick*` are these tests (once named `Pad_Vibrate*`, but they have nothing to do with rumble, section 7).

The **virtual pad** is a small block {buttons, right X, right Y, left X, left Y} in the AI brain
(pool 0x2A9B88, item +0xE10). Enemies and friends "press" buttons on it, and run through the same pad code.

## 3. Where control is switched off

| What | How | Used for |
|---|---|---|
| Skip a frame | 0x2A8C70 bit 0 | clears every block once |
| Mute a player | 0x2A8C71[player] bit 0 | game block stays 0, menus still work |
| `Pad_ClearAll` 0x22FB0 | clears pressed (and held) buttons | game over, moving between screens |
| AI takes the pad | `Key_AITakePad` 0x54610, script `AI_PadTake` #668 | a script drives Derrick through the virtual pad |
| Hide buttons | `Key_MaskFrame` / `Key_MaskAdd` / `Key_MaskClear`, script #1471, #1473, #1474 | some buttons off, sticks still work |
| Ignore input for 4 frames | `Key_Flush` 0x546E0 | when the pause menu closes |
| Turn off | `Key_SetDisabled` 0x54690 | death |
| Script just does not ask | a motion state with no pad commands | attacks, hits, grabs, cutscene moves |

The last one is the most common: a hit or grab state plays its animation and does not read the stick.

## 4. The camera each frame

| Step | Function | What it does |
|---|---|---|
| 1 | `ForcedLook_Apply` 0x4D810 | If a script wants Derrick to look at something, writes those angles. |
| 2 | `Look_Update` 0x5C610 | Moves the look angles by their speed, or toward the lock-on target. Keeps them inside the limits. |
| 3 | `Look_BuildEyeMatrix` 0x5C910 | Eye matrix in body space, by mode. Then field of view, blend and shakes. |
| 4 | `Camera_SetFromHero` 0x64220 | Body matrix (status +0x70) x eye matrix (+0x3D0), turned half round, to `View_Set`. |
| 5 | `View_MakeCurrent` 0x21F90 | Copies the view to the current-view globals and builds the culling shape. |
| 6 | `View_DrawAll` 0x222C0 | View matrix, `Gfx_SetProjection`, viewport, then draws the world. |

### Look modes (controller +0xC, script `Look_SetMode` #77)

| Mode | Eye position | Eye direction | Uses in Derrick's script |
|---|---|---|---|
| 0, 7 | head bone | body forward + look angles | 152 |
| 1, 8 | head bone | head bone + look angles | 49 |
| 2 | camera animation | camera animation | 106 |
| 3 | camera animation | camera animation + stick peek | 0 |
| 4 | head bone | body forward + stick peek | 0 |
| 5 | head bone | head bone + stick peek | 0 |
| 6 | camera animation | camera animation + look angles | 1 |

- The eye sits at (-0.4, 0, 1.058) from head bone 5, plus an offset a script can set (`Look_SetEyeOffset`).
- **Walking bob** comes from the head bone in the walk animation. There is no separate bob code on this path.
- "Stick peek" lets the right stick look up to 10 degrees each way during a scene.
- Changing mode blends from the old view over 10 frames.
- One argument makes modes 2, 3 and 6 act as mode 0, so the camera animation is ignored.

### Field of view

`Camera_DefaultFov` 0x1BE60 returns 65 degrees, and step 3 writes it every frame. Only the blend and the zoom
kick change it afterwards. Camera animation files seem to carry a field-of-view track (type 0xF), but this
path overwrites it, so it looks unused here (not proven for other paths).

### Recoil, hits and grabs

- **Shake** has two slots, each with a rotation shake, a position shake and a zoom kick. `CamShake_Apply` uses
  the stronger slot. Derrick's script starts a rotation shake 63 times.
- **Hits and grabs** play a camera animation (`gym_*_CM_*`) in mode 2. The hit code first resets the mode to 0.
- **Recoil**: no separate recoil code was found. It is the gun animation plus shake (likely, not proven).
- Explosions and other events shake the view through `Obj_StartCamShake` 0x3CE30.

### How a script takes the camera

1. `Look_SetMode` 2, 3 or 6 with `Camera_SetAnim` #584: a camera animation drives the eye, still fixed to
   Derrick's body.
2. Forced look (#211, #212, #1727-#1741): he looks at an object, a bone or a point, then eases back.
3. `Look_SetPitch`, `Look_SetYaw` and the limits: direct control of the angles.

All three end in the same call, `View_Set` 0x21D80.

## 5. Camera structures

### Look controller, character status +0x3A0

| Offset | Meaning |
|---|---|
| +0x00..+0x08 | blend: record, step, weight |
| +0x0C, +0x0E | mode; mode just changed |
| +0x14, +0x18, +0x1C | pitch, and two offsets added to it |
| +0x24, +0x28 | yaw, and an offset |
| +0x30 | eye matrix in body space (status +0x3D0) |
| +0x70 | eye matrix the blend started from |
| +0xB0, +0xB4 | field of view (status +0x450); the one before |
| +0xD0..+0xD8 | extra eye offset |
| +0xDC | `cam_ctrl` slot, -1 for everyone but Derrick |
| +0xE0..+0xEC | yaw speed, acceleration, top speed, friction |
| +0xF0, +0xF4 | yaw limits (100 degrees each way) |
| +0xF8..+0x104 | the same four values for pitch |
| +0x108, +0x10C | pitch limits |
| +0x110..+0x11C | return to centre: speeds and timers |
| +0x120 | flags: 1, 2 and 4 stop the head or body bending with the look; 8 not read |

### `cam_ctrl`, pool 0x2A9EE0 (one item, 0xE8 bytes)

+0x00 / +0x04 peek pitch and yaw, +0x08..+0x14 peek limits, then two shake slots at +0x18 + n*0x68:

| In the slot | Meaning |
|---|---|
| +0x00..+0x24 | rotation shake: duration, time, 2 sweeps, 2 phases, left/right size from/to, up/down size from/to |
| +0x28..+0x3C | zoom kick: duration, time, sweep, phase, field of view from/to |
| +0x40..+0x64 | position shake: duration, time, 2 sweeps, 2 phases, x size from/to, y size from/to |

### Forced look, status +0x5AEC

+0x00 state (0 off, 3 object, 4 point, 5 and 6 going back), +0x02 bone, +0x1C / +0x20 object and id,
+0x24 point, +0x30 yaw, +0x34 pitch.

### View block, 0x29BD50 + n*0x1B0 (count at 0x29BD48)

| Offset | Meaning |
|---|---|
| +0x00, +0x40 | player body matrix; its inverse |
| +0x84 | area the body is in |
| +0x90 | camera matrix (position at +0xC0) |
| +0xD0 | inverse of the camera matrix |
| +0x110, +0x114 | area the camera is in; the one before |
| +0x120 | that player's pad block from section 1 |
| +0x184 | field of view |
| +0x188..+0x194 | viewport x, y, width, height (0, 0, 640, 448) |
| +0x198 | aspect, 1.2987 |

Current view: 0x29BC30 camera matrix, 0x29BC70 body matrix, 0x29BCF0 inverse, 0x29C5D4 aspect, 0x29C5D8 field
of view, 0x29C5FC far distance.

There are also developer cameras: a free walk (`DevCamera_FreeFly` 0x1E5C0) and an orbit camera task called
`TK_CAMERA` (0x173240). Whether the finished game can still start them was not checked.

## 6. What this means for two ideas

Both are plans from reading the code. Nothing was built or tried.

### Wide view that keeps Derrick's body at the 4:3 view (F1)

- The view angle is left to right, so a wider picture alone cuts off the top and bottom. To keep the same
  height, widen angle and aspect together: `new = 2 * atan(tan(32.5) * wide / (4/3))`. For 16:9 that is about
  81 degrees, with the aspect multiplied by the same 4/3.
- **Culling is separate.** `View_BuildFrustum` 0x24880 is always called with 65 degrees, 1.3333 and 2000. It
  must be widened too, or things vanish at the sides.
- **Derrick's body** is an ordinary character draw. The idea: set the 4:3 projection just before his draw, and the
  wide one right after. `View_Reapply` 0x220E0 already sets the projection again in mid-frame, so the engine
  allows it.
- Risks: his hands would no longer line up exactly with things he touches away from the middle of the screen
  (ledges, doors, grabbed enemies). Both projections must keep the same near and far distance, or depth
  will be wrong. His shadow should stay in the wide view.

### Shoulder camera

- There is one place to change: the matrix `Camera_SetFromHero` passes to `View_Set`. Move it back and to the
  side there, and everything after it follows.
- Aiming should still work, because the script aims with the body and look angles, not with the view. The
  crosshair would need a check, since the camera no longer sits on the aim line.
- Needed as well: a ray so the camera does not go through walls, and Derrick's full body. `Roster_FpToTp`
  0x64BA0 already maps the first-person model (10) to the third-person one (9).
- Go back to first person for modes 2, 3 and 6 and during a forced look. Those camera animations were made
  for his eyes.
- The camera's own area decides which rooms are drawn, so the moved position must also be used for the area lookup.

## 7. Renamed here

| Address | Old name | New name | Why |
|---|---|---|---|
| 0x893B0, 0x893D0 | `Script_PadVibrate2`, `3` | `Script_PadFlickLeftXRaw`, `LeftYRaw` | they test the stick history; no rumble code is called |
| 0x89430, 0x89450, 0x89470 | `Script_PadVibrate4`, `Script_PadVibrate`, `Script_PadVibrate5` | `Script_PadFlickLeftXLockOn`, `LeftYLockOn`, `RightXLockOn` | same |
| 0x88620 | `Script_PadStickTiltR2` | `Script_PadStickTiltLeft` | reads axes 2 and 3, the left stick |
| 0x87D50 | `Script_PadSetting1` | `Script_OptionStickLayout` | returns that option |
| 0x979F0, 0x82620 | `Script_LookSetParams2`, `Script_HeroLookSetParams` | `Script_CamShakeRotation`, `Script_HeroCamShakeRotation` | start a rotation shake |
| 0x826B0, 0x82820 | `Script_HeroLookCmd5D850`, `5D9B0` | `Script_HeroCamShakeRotationStop`, `ZoomStop` | stop a shake or zoom kick |
| 0x99430, 0x99450 | `Script_LookSetPitchSpeed`, `Script_LookReset1220` | `Script_LookSetBlendFrames`, `Script_LookCancelBlend` | they set and stop the view blend |
| 0x996A0, 0x996D0 | `Script_LookSetYawMin`, `Max` | `Script_LookSetPitchMin`, `Max` | `Look_Update` uses these limits for pitch |
| 0x83400, 0x83420 | `Script_HeroSetObjFlags140`, `Clear...` | `Script_HeroMaskButtons`, `Script_HeroClearButtonMask` | task +0x140 is the pad item, not flags |
| 0x83430 | `Script_HeroDist140` | `Script_HeroPadIdleTime` | returns the idle time, not a distance |
| 0x81E80, 0x81D80, 0x81DC0 | `Script_AIGrabTarget`, `GrabChar`, `GrabRelease` | `Script_AILookAtTarget`, `LookAtChar`, `LookStop` | they drive the forced look, not grabs |

`config/aas2_natives.csv` and `docs/formats/aas2.md` use the matching command names. `Pad_LookAxisY` (#262) was once
`Pad_TriggerL`, but it is right stick up/down, not a trigger.

## 8. Left open

- Option bits 9 and 12.
- The button hidden by each layout in `Key_MaskLayoutButtons` 0x61440.
- Which events start the zoom kick and position shake in play.
- Whether any other code path uses the field-of-view track of camera animations.
- All feel claims (stiff diagonals, recoil, bob) need a look in the running game.
