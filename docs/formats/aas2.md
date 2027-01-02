# Behaviour scripts: BHEV files and AAS2 bytecode (P4.6)

Breakdown runs every character's moves, every enemy brain and most story events as small compiled programs.
This page explains the file layout, the interpreter in `default.xbe`, every opcode, and how a script reads buttons,
plays animations, deals damage, branches and calls. Worked out statically (no game run) on 2026-11-14.

Tools: `tools/aas2_dis.py` (disassembler, move table) and `config/aas2_natives.csv` (the 1,839 game commands;
all 1,009 commands the scripts use are named, with a confidence and a reason per name). Function names: `config/function_names.csv` (section "AAS2 script interpreter").

**In one paragraph:** each script is a set of **states** (a start block, a run block that runs every frame, a stop
block) plus **subroutines** and **data tables**. The code is a small stack machine with 65 opcodes; the game's own
table even holds their names (`OP_PSHI`, `OP_CAL`, `OP_JMP`...). Almost all real work is done by **game commands**
(1,839 of them) that the script calls by number: "play this animation", "is this button pressed", "add a hit
window", "change life". All characters, Derrick and enemies alike, share one move script, `bhb_mo_hero`, which picks
values per **character type** from its data tables. Enemy brains (`bhb_ai_*`) decide what to do.

## 1. Where scripts live

Data kind 3 in the BDPK packs (`tools/bdpk.py`): 2,156 scripts in 23 packs. Names: `bhb_mo_*` = motion (moves, 1 big
shared one + many cutscene ones), `bhb_ai_*` = AI brains, `bhb_bo_*` = other. Levels pick them by id
(`CHAR_CREATE AI_SCRIPT / MOT_SCRIPT` in `.evd`).

## 2. File layout

Chunks: 4-char tag, u32 length, data padded to 8 bytes. **Bit 0 of the length set = the chunk holds more chunks**
(the real length is `len & ~1`). `PROG` is the one exception: bit 0 clear, but it always holds one `AAS2` chunk.

```
BHEV                      the script
  UPDT  build date text   ("Mon Jan 26 20:37:17 2004")
  NAME  script name       ("mo_hero")
  ATR   8 bytes           (0 for the hero, 6 for most AI brains; not decoded)
  DATA* a data table      NAME + PROG > AAS2 > IFDT (u32 type 0=int 1=float, u32 dims, u32 size...) + DATA (values)
  STAT* a state           STRT (on enter) / RUN (every frame) / STOP (on leave), each PROG > AAS2; then NAME
  SUB*  a subroutine      PROG > AAS2, NAME
  STOP  (once, top level)

AAS2 (one program)
  INFO  16 bytes          i32 -1, u16 extra int variables, ... (u16 at +0xC/+0xE of the loaded module = counts)
  CODE  the bytecode
  FTBL  float constants   (PSHFN n pushes FTBL[n])
  CTBL  strings           (PSHS n pushes the string at byte offset n; mostly debug text)
```

States, subs and data tables are numbered separately, in file order (`STATE 276` = the 277th `STAT`). Scripts call
them by these numbers. The hero script has 603 states, 156 subs and 398 data tables.

DATA tables are indexed `[character type][column]`. Example `Life_Stmina` (17 x 4: life, max life, stamina, max
stamina per character type) and 397 `Motion_*` tables (17 x 1: the animation id each character type uses for that
state). Bytes after the values are left-over build data; the game reads only `product(dims)` values.

## 3. The interpreter

| Address | Name | What |
|---|---|---|
| 0x96CC0 | AAS_Init | makes the AASExeMgr: one 0x200-slot stack (+0x800 = stack pointer, grows down) |
| 0x96CF0 / 0x96D20 | AAS_RunProgram / AAS_RunSubProgram | check the `AAS2` magic, run on a fresh / the current stack |
| 0xAB6C0 | AAS_Exec | sets up, calls the loop |
| **0xAB4E0** | **AAS_Interpret** | **the loop**: `op = code[pc]`; length from the table at **0x24D270** (12-byte rows: opcode, name pointer, length); operand = the next `length-1` bytes little-endian, top byte sign-extends; `pc += length`; `op == 0x0F` (END) stops; `op < 0x41` calls handler **0x24D640[op]**, else error 8 |
| 0x96CE0 | AAS_CallNative | `jmp [0x24B478 + n*4]`: game command n |
| 0xAB8C0 / 8E0 / 900 | AAS_ArgInt / ArgFloat / ArgString | read argument n of a game command (`stack[sp+n]`, n = 0 is the last pushed) |
| 0xAB920 / 930 | AAS_ReturnInt / ReturnFloat | a game command's result goes to I0 / F0 |

On entry the loop reserves two frames on the stack: `4 + extra ints` int slots and `4 + extra floats` float slots.
**Variables:** `I0` = the result register (every push, call and compare writes it), `I1` = switch value, `I2..I3`
spare, `I4...` = local variables of this block. Same for floats `F0...`. Errors are flags: 1 divide by zero,
2 stack overflow, 4 stack underflow, 8 bad opcode.

Persistent values live outside the VM and are reached by game commands:

| Store | Where | Commands |
|---|---|---|
| script-instance ints / floats (40 each) | runner +0x4C / +0xEC | Local_Get/Set (#25/#26), LocalF_Get/Set (#27/#28) |
| character ints (84) | char +0x5DB4 | CharVar_Get/Set (#31/#32). **43 = attack power x10, 44 = defence x10** |
| character timers (15) | char +0x5F08 | Timer_Get (#33), Timer_Reset (#36) |
| game-wide ints (story flags) | 0x2A8E04 table +0x100 | Global_Get/Set (#760/#759) |

## 4. Opcodes (all 65; names from the game)

"push" = put on the stack and also copy into I0. Operand sizes: C = 1 byte, S = 2 bytes, no letter = 4 bytes.

| Op | Name | Len | Does |
|---|---|---|---|
| 00 | NOP | 1 | nothing |
| 01 | POP n | 2 | drop n slots |
| 02 | PSHI n | 2 | push int variable n |
| 03 | PSHIN v | 5 | push int v |
| 04 | PSHF n | 2 | push float variable n |
| 05 | PSHFN n | 3 | push FTBL[n] |
| 06 | PSHS off | 3 | push a string (CTBL offset) |
| 07 | PSHID n | 3 | push the *number* of variable n (for `set`, `++`) |
| 08 | CAL n | 3 | n < 0x30: built-in op (below); n >= 0x30: game command n-0x30. Does not pop: a POPn follows |
| 09 | LBL | 1 | nothing (label) |
| 0A / 0B / 0C | JMP / JPZ / JPNZ a | 5 | pc = a (always / if I0 == 0 / if I0 != 0) |
| 0D | CMP_I1_IN v | 5 | I0 = I1 - v (switch-case test) |
| 0E | MV_I1_I0 | 1 | I1 = I0 (start of a switch) |
| 0F | END | 1 | stop |
| 10 | PSHCIN | 5 | nothing in this build (unused) |
| 11-18 | POP1..POP8 | 1 | drop 1..8 |
| 19-20 | PSHI0..PSHI7 | 1 | push int variable 0..7 |
| 21-28 | PSHF0..PSHF7 | 1 | push float variable 0..7 |
| 29 / 2A | PSHIN0 / PSHIN1 | 1 | push 0 / 1 |
| 2B / 2C | PSHINC / PSHINS v | 2 / 3 | push a 1- / 2-byte int |
| 2D / 2E / 2F | PSHFN0 / PSHFNP1 / PSHFNM1 | 1 | push 0.0 / 1.0 / -1.0 |
| 30 | PSHFNC n | 2 | push FTBL[n] |
| 31 / 32 | PSHSC / PSHIDC | 2 | short PSHS / PSHID |
| 33 / 34 | CMP_I1_INC / INS | 2 / 3 | short CMP_I1_IN |
| 35-3A | JMPC JMPS JPZC JPZS JPNZC JPNZS | 2-3 | short absolute jumps |
| 3B / 3C | BRA / BRAC | 3 / 2 | pc += offset (from the next instruction) |
| 3D / 3E | BRZ / BRZC | 3 / 2 | branch if I0 == 0 |
| 3F / 40 | BRNZ / BRNZC | 3 / 2 | branch if I0 != 0 |

The compiler uses 46 of the 65 (the long absolute jumps are never used; branches are relative).

**Built-in ops (CAL 0x00-0x2F)**, on a = second from top, b = top: 1 add, 2 sub, 3 mul, 4 div, 5 neg, 6 eq, 7 gt,
8 ge, 9 lt, 10 le, 11 ne, 12 set (variable a = b), 13-16 ++/-- (pre/post), 17 mod, 18 and, 19 or, 20 xor, 21 shl,
22 shr, 23 not, 24 logical not, 25 &&, 26 ||, 27 float->int, 28 int->float, 29-47 the same for floats (fadd ...
flnot; 40 fgt, 41 fge, 42 flt, 43 fle). The compares are read from the handlers (table 0x24D580: 7 = `setg` at
0xAA6F0, 9 = `setl` at 0xAA750). Integer results go to I0, float results to F0.

**Typical code** (from `SudeTachiAttack1`): `damage = 8 * CharVar(43) / 10`:
```
PSHINC 8 ; PSHINC 43 ; CAL CharVar_Get ; POP1 ; PSHI0 ; CAL .mul ; POP2 ; PSHI0 ; PSHINC 10 ; CAL .div ; POP2 ; PSHI0
```
An `if` is `<condition> ; BRZC else`. A `switch` is `<value> ; MV_I1_I0 ; CMP_I1_INC 1 ; BRZC case1 ; CMP_I1_INC 2 ...`.

## 5. How a script does things

| Task | How | Example |
|---|---|---|
| **Read buttons** | `Pad_Pressed(mask)` #6 (this frame), `Pad_Held(mask)` #5, `Pad_Released(mask)` #7. Bits are the key manager's (0x2A9BA8), remapped from the pad by 0x53BA0 | Attack 1 = bit **0x800** = right trigger, Attack 2 = bit **0x200** = left trigger (full list below) |
| **Button names** | the hero's `SUB Debug` prints a name per key bit: BTN1 0x8, BTN2 0x1, BTN3 0x1000, BTN4 0x4000, BTN5 0x8000, BTN6 0x2000, BTN7 0x10, BTN8 0x40, BTN9 0x80, BTN10 0x20, BTN11 0x400, BTN12 0x100, BTN13 0x2, BTN14 0x800, BTN15 0x200, BTN16 0x4 (BTN13 = guard, BTN14 = Attack 1, BTN15 = Attack 2) | |
| **Back / Select** | Back = key bit **0x1** (BTN2), Start = **0x8** (BTN1), see the button list below. Over all 2,156 scripts the only check of 0x1 (and of 0x8) is in the hero's `SUB Debug`, which only prints "BTN2" (empty in retail). **No script uses Back in play.** | |
| **Play an animation** | `Motion_SetB(layer, anim)` #588, `Motion_SetIfNew(layer, anim)` #107, `Motion_PlayLayer(layer, anim, a, b)` #85; hands `Motion_SetHands` #147; camera `Camera_SetAnim` #584. Anim = a global id (pack kind 0) or `Data_Get(Motion_X, Char_GetType(), 0)` | Attack1: `Motion_SetB(0, gym_HE_FT_NN_BD_Rstr_NT)` (right straight) |
| **Timing** | `Motion_GetFrame(layer)` #111, `Motion_FramePassed(layer, f)` #114, `State_Time()` #23, timers | "if frame >= 22 and <= 28" |
| **Deal damage** | `Attack_Set(type, level, damage, push, layer, boneA, boneB, from, to)` #703 adds a hit window (up to 8) to char+0x4A10; see "Attack windows" below. Damage is written as `N * power / 10` | Attack1: `Attack_Set(0, 0, 8P, 40, 1, 13, 3, 22, 28)` = punch, right hand to chest, frames 22-28 |
| **Take damage** | the victim's own script reads `Hit_Count` #163, `Hit_Type/Level/Damage(i)` #164-166 and calls `Life_AddFrom(amount)` #1456 (0x97760 -> Life_AddWithSource 0x48DA0) | hero: `Life_AddFrom(-Hit_Damage(0) * 10 / CharVar(44))` (22 places) |
| **Branch** | BRZ/BRNZ on I0 after a compare | |
| **Change state** | `State_Change(n)` #19 (next frame), `State_Get` #21, `State_GetPrev` #22 | |
| **Call** | `Sub_Call(n)` #24 runs SUB n now on the same stack | `Sub_Call(AttackStart)` |
| **Data tables** | `Data_Get(table, i, j)` #347 | `Data_Get(Motion_SudeTachiKamae, Char_GetType(), 0)` |
| **Debug text** | #0, #227-#232 print: empty in the retail game, but the strings are still there and name many values ("Life", "MLife", "ImpactLevel", "aasChrSetMotionSpeed"...) | |

**Damage, start to end:** attacker's state -> `Attack_Set(... damage = N x power/10, frames ...)` -> the engine's
hit check makes a hit record on the victim (type, level, damage) -> victim's script -> `Life_AddFrom(-damage x 10 /
defence)`. Power and defence are character variables 43 and 44 (10 = 100 %), set by `SUB POWERUP` (power 6..30).
`Life_AddWithSource` (0x48DA0) is called **only** by script commands, so every hit in the game goes through
#1456/#1457/#1103/#1458 - one hook there covers all damage (tuning range "damage taken / dealt x").

### Buttons: pad -> script key bits (P4.6a)

Three steps, all read from the code. (1) `Input_PollGamepads` (0x18C5A0) reads XInput: the 16-bit word holds the
digital buttons (0x1 up, 0x2 down, 0x4 left, 0x8 right, 0x10 Start, 0x20 Back, 0x40 / 0x80 left / right stick
click) and sets 0x100 A, 0x200 B, 0x400 X, 0x800 Y, 0x1000 Black, 0x2000 White, 0x4000 left trigger, 0x8000 right
trigger when the analog value is over 30. (2) `Pad_ApplyLayout` (0x22C80) moves each bit through the player's
button layout (16-byte rows at 0x241958, picked by bits 5-7 of a saved option word, 0x22A10; the triggers need over
140 here). (3) `Key_RemapPadBits` (0x53BA0) turns pad bits into the script key bits. Result:

| Button | Key bit in layouts 0 / 1 / 2 / 3 / 4 | Hero script use |
|---|---|---|
| Right trigger | 0x800 / 0x800 / 0x800 / 0x8000 / 0x800 | **Attack 1** (BTN14) |
| Left trigger | 0x200 / 0x200 / 0x200 / 0x1000 / 0x200 | **Attack 2** (BTN15) |
| A | 0x8000 / 0x8000 / 0x2000 / 0x200 / 0x2000 | BTN5 |
| B | 0x4000 / 0x4000 / 0x400 / 0x800 / 0x4000 | BTN4 |
| X | 0x2000 / 0x2000 / 0x8000 / 0x2000 / 0x8000 | BTN6 |
| Y | 0x1000 / 0x400 / 0x1000 / 0x400 / 0x1000 | BTN3 |
| Black | 0x400 / 0x1000 / 0x4000 / 0x4000 / 0x400 | BTN11 |
| White | 0x4 (all) | BTN16 |
| Left stick click | 0x2 (all) | BTN13 (the guard checks use 0x2) |
| Right stick click | 0x100 (all) | BTN12 |
| D-pad up / down / left / right | 0x10 / 0x40 / 0x80 / 0x20 (all) | BTN7 / BTN8 / BTN9 / BTN10 |
| Start / Back | 0x8 / 0x1 (all) | BTN1 / BTN2 |

The attack buttons are on the triggers in 4 of the 5 layouts; layout 3 moves them to B (Attack 1) and A (Attack 2).

**Default layout: 0 (P4.6e).** The option word is `[[0x29F6D8]+0x58] + 0xC + port x 4` (bits 3-4 = stick row from
0x241944, bits 5-7 = button layout, bit 10 = a flag); `Pad_SetLayout` (0x22A10) copies both rows. The only setter is
`Options_SetButtonLayout(port, layout)` (0x20A30, 0..7). `Options_ResetControls(port)` (0x111010) always calls it
with layout **0** and is run from the new-profile and "default" paths (0x206E7, 0x216FB, 0x118F3C, 0x123262); the
menus (0x11A0BB, 0x124BDF) pass the player's choice. So a fresh save uses layout 0: right trigger = Attack 1, left
trigger = Attack 2.

**Key bits above 0xFFFF are never set by a pad (P4.6e).** Each frame `Keys_Update` (0x53CA0) builds the key word at
key object +8. A character with a pad (port at +2 >= 0) gets only `Key_RemapPadBits` (0x53BA0), which returns 16 bits
(sticks go to +0x10..+0x1C as axis values, not key bits). A character without a pad (port < 0) copies the full
32-bit word from the fake controller `[0x2A9F60]` (0x641F0), which `CharTask_Setup` / `_Activate` / `_Update`
(0x3DCF0 / 0x3E470 / 0x3E710) point at the AI's own key block (0x64200) before the update. So 0x10000 and up are
**AI-only buttons**: the moves that check them (11 Solus, 5 MCLONE / FCLONE, plus two branches of SudeTachiAttack1
and SudeTachiBMove1Attack1) only fire for computer-controlled copies of the fighter script, never for the player.

### Attack windows and hits (P4.6c)

`Attack_Set` (#703 -> 0x9AFD0 -> `AttackList_Add` 0x6F420) stores up to 8 windows of 0x40 bytes at char+0x4A14
(count at +0x4A12). A new window with the same two bones replaces the old one.

| Argument | Stored | Meaning |
|---|---|---|
| type | +0x00 | hit type ("ImpactType" in the script's own debug print), copied to the victim's hit record (`Hit_Type`). Used by the fighter script: 0 (most punches and kicks), 9, 10, 11, 16 - see "Hit types" below |
| level | +0x02 | strength 0..3, copied to the hit record (`Hit_Level`); the victim picks a small or big reaction from it |
| damage | +0x04 | copied to the hit record (`Hit_Damage`); written `N x power / 10` |
| push | +0x08 | float, copied to the hit record (read by #167); the victim's script feeds it to `Move_Push` (#181) as knock-back |
| layer | +0x0C | motion layer whose frame is checked (0 or 1) |
| boneA, boneB | +0x0E / +0x10 | two of the attacker's own bones (body track numbers from `skeleton_animation.md`: 3 chest, 5 head, 9 / 13 left / right hand, 17 / 21 left / right foot, 18 / 22 toes ...). The hit is the line between them, swept from last frame's pose to this frame's. boneB < 0 = boneA and the bone above it (0x6F580) |
| from, to | +0x38 / +0x3C | live animation frames (inclusive) |

The check (`Attack_CheckHits` 0x6FB40, run for each character from 0x5B020) tests every live line against the
level's characters (collision queries 0x19420 / 0x18E60), remembers who was already hit (up to 8 per window,
0x6EB50) and writes the victim's hit record with `HitRecord_Set` (0x19910): +0 type, +2 level, +4 damage, +8 push,
+0xC attacker, +0x20 contact point, +0x30 direction. When every window has passed its last frame, the list is
cleared.

### Hit types: what the victim does (P4.6h)

All fighters (Derrick, Navi, the clones, Solus, the soldiers) run states of the one fighter script `bhb_mo_hero`, so
its hit handlers (`SudeTachiIC` SUB 109 standing, `SudeSyagamiIC` SUB 117 crouching, `SudeHuseIC` SUB 120 lying)
decide every reaction. Read from those handlers (`tools/aas2_dis.py`), not tested in play:

| Type | Attacks that use it (fighter script) | Victim, normal hit | Victim, guarding | Killing blow |
|---|---|---|---|---|
| 0 | most punches and kicks | flinch (`TachiYarareShift0`) | normal guard | `TachiDeathShift0` |
| 9 | low and sweeping hits: slides, back-step kicks, rocket hit, back kicks (SudeTachiBMove1Attack1/2, SlidingAttack1, Sliding, HandGun_BMoveAttack1/2, Rocket_Attack1, MCLONE_BMoveTachiAttack1, Navi_usiro_kick_t) | flinch, same as 0 | normal guard | `TachiDeathShift0` |
| 10 | heavy and air hits: midair attack (KucyuuAttack1), jump and dash attacks (MCLONE_jump_Attack1, MCLONE_FMoveTachiAttack1), Solus parries (inasi), last hits of combos | **knocked away** (`TachiYarareShift_blow`) | **pushes the guard back like a level-4 hit** (push x 6 instead of x 2-3) | **falls down dead** (`TachiDeathShift0_Down`) |
| 11 | knife attacks: Navi_knife_Attack1-3 / _t, FAKE_ and FCLONE_ moves | flinch, same as 0, with the fight hit sound | normal guard | `TachiDeathShift0` |
| 16 | finishers: SudeTachiAttack1andAttack2, SlidingAttack2 (sliding uppercut), GuardAttack2, KucyuuAttack1, SudeTachiFMove1Attack1, long combo enders | **blast reaction** (`TachiYarareShift_EXPL`, the same as an explosion, type 13) | counts as a fight hit, but not in the first guard check (0, 9, 10, 11, 12) | `TachiDeathShift0` |

Special cases: character type 6 (Burns) uses its own reaction (`TachiYarare_Burns`) for 9, 10, 12, 14, 15 and 16;
character type 3 gets the plain flinch for 10 and 16 (no knock-away, no blast); character type 1 stops its motion
and ignores type 16 completely; type 16 from an attacker with power 0 and attacker type 0 does nothing to
character type 2. The other types seen in the handlers: 2 and 13 also give the fall-down death, 12 = energy hit
(`TachiEnerYarareShift0`), 13 = explosion (`TachiYarareShift_EXPL`), 14 and 15 = laser (`TachiLaserYarareShift0`).
The small scene scripts (shooters, talking people) treat 0, 9, 10, 12 and 16 alike and only split off 1, 2 and 14.

**Damage formula with real numbers.** Dealt = `N x power / 10`, power = character variable 43 (10 normally; the
hero's `SUB POWERUP` sets 6..30). Taken = `dealt x 10 / defence`, defence = variable 44 (10 for everyone in the
scripts). Whole numbers, rounded down. Right straight: 8 x 10 / 10 = 8 dealt, 8 x 10 / 10 = 8 life lost. With power
13: 8 x 13 / 10 = 10. Rising kick (48P) at power 30: 144.

### Life and stamina: why 400 in the table and 170 in the game (P4.6d)

The `Life_Stmina` DATA table (row 0 = 400 / 400 / 500 / 500) is **never read**: no script calls `Data_Get` on table
0 and the game code does not look it up by name. It is left-over data.

The real values come from C code. `Life_InitMax` (0x48B40) sets max life and stamina of the life block
(char+0x5AAC: +2 type, +4 life, +8 max life, +0xC stamina, +0x10 max stamina, +0x22 life level) from the character
type, then multiplies life by a difficulty factor (`Life_DifficultyScale` 0x48AD0: byte 0x29C5EE, tables 0x244B58 /
0x244B78 / 0x244B98).

| Type | Max life (stamina) |
|---|---|
| 0 Derrick | by life level (block +0x22, set from the spawn / save data by 0x48E10): **0 -> 170** (0), 1 -> 250 (0), 2-3 -> 250 (150), 4-6 -> 400 (300), 7+ -> 600 (600) |
| 1, 14 | 400 |
| 2 | 75 |
| 3 | 300 |
| 4, 9 | 60 |
| 6 | 1000 |
| 7 | 25 |
| 8, 11 | 120 |
| 10 | 40 |
| 12, 15, 16 | 100 |
| others | 1 |

Difficulty factor by the byte at 0x29C5EE (0..7) - Derrick: 1.6, 1.2, **1.0**, 0.667, 1.2, 1.0, 0.667, 0.5;
type 1: 1, 1, 1, 0.5, 1, 1, 0.5, 0.5; most enemies: 0.667, 1, 1, 1.3, 0.75, 1, 1.3, 1.5; type 5: always 1.
`Char_ApplySpawnLife` (0x504F0) then applies the spawn record (life level, saved life) and, for types 0 and 1 with
a save loaded, scales by 0.9 / 0.8 / 0.7 by that same byte. So Derrick at the start (life level 0, factor 1.0) has
**170**, as seen in the game; life upgrades raise it to 250, 400 and 600.

**What the difficulty values mean (P4.6g, read from the code 2026-12-30).**

| Byte (0x29C5EE) | Name shown | Derrick's life x | Most enemies' life x |
|---|---|---|---|
| 0 / **4** | EASY | 1.6 / 1.2 | 0.667 / 0.75 |
| 1 / **5** | NORMAL | 1.2 / 1.0 | 1 / 1 |
| 2 / **6** | HARD | 1.0 / 0.667 | 1 / 1.3 |
| 3 / **7** | EXPERT | 0.667 / 0.5 | 1.3 / 1.5 |

- **Names:** the save-slot line (0x28E20 area) prints `names[byte & 3]` from the table at 0x243658: EASY, NORMAL,
  HARD, EXPERT. So 4-7 show the same four names as 0-3.
- **Who writes it:** only `Game_SetDifficulty` (0x203E0; accepts 0..7, logs the value, returns 1). It is called when a
  new game starts (0x115683 / 0x115695, a 5-way menu switch): the value is the menu choice, plus 4 unless 0x1FE80
  returns 1. 0x1FE80 is the game's region code (0 North America, 1 Japan, 2-6 Europe by language; see
  [menus_movies.md](menus_movies.md)). So 4-7 are the harder set every non-Japanese build uses.
- The save keeps it in its slot header: header +0x00 = play time in seconds (0x374 = 884 = 000'14''44 on screen),
  header +0x0A = difficulty. In `data.sav` the header starts at file offset 0x14, so the byte is at 0x1E.
- **Seen in a real save:** a PC new game that shows NORMAL has byte **5**, not 1. So the 4-7 set is the one a normal
  game uses (this North American disc always has region code 0), and Derrick's NORMAL factor is 1.0, which matches
  the 170 life above. The 0-3 set (kinder) is the Japanese one (region code 1), so it never appears on this disc.

### Naming every command (P4.6f)

All 1,009 commands that scripts call now have a name (before: 434). Each was named from its handler's code (what it
reads and writes, which engine functions it calls) and from how the scripts call it (arguments, nearby debug
strings, where the result goes). The `confidence` column says how sure: **sure** 172, **likely** 328, **maybe** 501,
**guess** 8. The handlers are in `config/function_names.csv` as `Script_<Command>`.

What came out of it:

- **Sounds.** `Char_PlaySound(kind)` #627 (1,858 calls) and `Char_PlaySoundEx(kind, variant, bone)` #704 both go to
  0x74F70 on char+0x5B30: kind 0..15, the sound picked per character type from tables at 0x24A220.. and passed
  through `Sound_RemapByArea`. #704 was called `Target_Set` before (a guess).
- **Life block** (char+0x5AAC): +4 life, +8 max life, +0xC stamina, +0x10 max stamina, +0x1C flags. So the old
  `AI_GetPosInt` #431 is really `AI_Life`. `Life_SetFlag1` #40 / `Life_SetFlags12` #1486 set flags 1 and 2.
  `AI_LifeLock` #727, `Char_LifeLock` #1579 and `Char_LifeLockOf` #1719 share the same lock handlers.
- **Difficulty**: `Difficulty_Get` #1724 and #1660 return the byte at 0x29C5EE (see P4.6g).
- **Data tables**: `Data_GetFloat(table, row, col)` #355 (was `Effect_Command`) reads a float DATA table, e.g. table
  392 by `Char_GetType()`. #354 / #356 are the 2- and 3-index forms.
- **Near lists**: three object lists the AI filters and sorts: 0x380FF8 (characters, `Near_*`), 0x381290
  (`Near2_*`) and 0x381528 (`Near3_*`). `Near_FirstId` #1455 (was `Event_GetCurrent`) returns the first entry.
- **Lock-on** (char+0x4F54): `Lock_HasTarget` #185 (was `Char_HasLight`), `Lock_Start` #182, `Lock_Cancel` #184,
  `Lock_GetTargetId` #410; debug strings 'LockOnF', 'lock cansel'.
- **Captions / voice** (char+0x4F98): `Caption_Play` #532, `Caption_PlayData` #1797, `Caption_StopChar` #1128.
- **Pad**: raw axes `Pad_Axis0/1` #1559 / #1560; stick flicks `Pad_Flick*(limit, frames)`
  #1498-#1509, #1545-#1548 ("did the stick just cross this limit?", not vibration); `Option_LookSpeed` #1764 is a pad setting the hero uses to scale look speed.
- **Screen and sound**: `Fade_In` #925, `Fade_Out2` #1517, `Fade_OutColor` #1518, `Volume_FadeIn/Out` #1770 / #1771
  ('MASTER_VOL' task), `Movie_Play(name)` #1254 ('ED_01', 'alex_death'...), `Stream_PlayName` #932.
- **Slow motion**: `Hero_SlowMotion(scale, recover, frames)` #1754 sets the game time scale for Derrick's hits.
- **Empty in retail**: #82, #106, #151, #157, #820, #851, #897, #1032, #1061, #1091 call the empty debug print
  (0x161680, a bare `ret`); they are named `Nop_<n>`.

## 6. Who runs what

- `bhb_mo_hero` (773 KB, 603 states, 156 subs, 398 data tables) is the move set of **every fighting character**:
  Derrick, soldiers, T'lan, Solus, Navi, the clones. `Char_GetType()` (#701, char+0x5AAE, 17 types) picks the row in
  each data table; type 0 = Derrick (row 0 animations are `gym_H*` hero ones).
- `bhb_ai_*` are brains: they pick targets, read distances (`DIST_E`, `E_DIR` debug labels), roll `Random`, and drive
  the body. Example `bhb_ai_g_enemy_sx_02`: 24 states (`GE_SX_Approach`, `GE_SX_Attack`, `GE_SX_GetAway`...), 76
  subs, a float table `GE_SX_AtkSetting_Tbl` (5 x 6 attack settings by distance).
- Cutscene `bhb_mo_s..._*` scripts play one animation and voice.

## 7. Check over every script

`python tools/aas2_dis.py game_files/romdata --check` (2026-11-14):

```
scripts 2156, failed 0, states 11992, subs 6613, code blocks 24317, instructions 2204031
opcodes used 46 of 65; game commands used 1009 of 1839 (highest #1835); named 1013
```
Also run on `bhb_mo_hero` (295k lines of listing), `bhb_ai_g_enemy_sx_02`, `bhb_ai_g_enemy_at_01` and
`bhb_ai_s02a03_010_sykj_SX` (hon_under) without errors. Listings are not committed (game data).

## 8. Open

- ~~Which button layout is the default, and where the key bits above 0xFFFF come from.~~ Done (P4.6e): layout 0;
  the high bits are AI-only (fake controller at 0x2A9F60).
- About 500 command names are only "maybe" (read from the code once). Confirm the most used ones in play, starting
  with the AI sense/hit-record readers (#1591, #1642, #1646, AI_SensedValue*) and the weapon-box slot fields. (P4.6f rest)
- ~~The difficulty byte 0x29C5EE: which value is Easy / Normal / Hard.~~ Done (P4.6g): 0-3 = EASY, NORMAL, HARD,
  EXPERT; 4-7 = the same names, harder factors (a normal PC new game uses 4-7: NORMAL = 5). Still open: what
  selects the 0-3 set.
- ~~Attack hit types 9, 10, 11, 16 and what the victim's script does with each.~~ Done (P4.6h), read from the
  script: 9 = low hit (plain flinch), 10 = knock-away (and fall-down death), 11 = knife (plain flinch), 16 = blast
  reaction. Still to see in play.
