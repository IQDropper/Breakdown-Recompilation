# The guessed-flag sites (P3.4, fixed in P3.4a)

Made by `tools/flag_sites.py` (read-only, about 20 s). **Nothing here was checked in the game.** Everything comes from
reading the original code and the generated C.

## Result

| Class | Before (P3.4) | Now (P3.4a) | Meaning |
|---|---|---|---|
| Proven right | 547 | 548 | 516 are data that was translated as code, 3 are jump tables translated as code, 29 are spare copies of code that nothing enters |
| **Proven wrong** | **3** | **0** | the game really gets there, and the branch is never taken when it should be |
| Not proven | 2 | 2 | almost surely spare copies too, but one stored number each could not be explained |
| **Total** | **552** | **550** | |

One more wrong place was **not** in the 552: `0x1B01A7`. So there were **4 places to fix, and all 4 are fixed**. The next
two sections describe them as they were before the fix.

`0x1000DD` still shows up as a site: the translator keeps a small spare copy that starts exactly there. Nothing
enters that copy any more. The code the game runs now has the compare and the branch together (`sub_001000C0`,
`sub_001000C4`).

## What a "guess" is

`if (_flags /* je */) goto ...`. Nothing ever sets `_flags` there, so it is always 0 and **the branch is never
taken**. It is not a guess that is sometimes right. The site is right only if the original cannot take the branch, or
can never be there.

## Wrong (before the fix) and unproven sites, highest risk first

No row has its own name in `config/function_names.csv`; the nearest known name is given. "Effect" is read from the
code; what the player sees is a guess.

| Risk | Site | Function | What should happen | What the translation did |
|---|---|---|---|---|
| High: wrong | `0x30410` `jl` | `0x30320`, draw callback of the Shadow Draw task (installed by `ShadowDraw_Create`, `0x30680`) | For each shadow in the list, a loop runs 3 times (`cmp esi,3`) and switches off the shadow slots this character must not use, then draws, then switches all 3 on again | The loop runs once. Only slot 0 is ever switched off; slots 1 and 2 stay on. Guess: a character's shadow is drawn into light boxes where it does not belong, and costs extra time |
| Medium: wrong | `0x1000DD` `je` | `0x100084`, state 2 of the handler `0x100540` (pointer at `0x251338`; owner not known) | `0x101BF0(1.0)` says "did the animation just pass frame 1?". If yes, start sound `ds_se7145`, once | The sound start (`0x104260`) is called on **every** frame of that state. Guess: the sound stutters or restarts |
| Low: wrong, **not in the 552** | `0x1B01A7` `je` | C library `pow` (`0x1B0154`, 3 callers: `0x12C949`, `0x12C95C`, `0x1A29A8`) | If the base is infinite or not-a-number, use the special-case code | The special case is skipped and the normal formula runs. Only matters for a broken input number |
| Very low: wrong | `0x1B0A42` `je` | C library arc cosine (`0x1B0A20`, called at `0x1A231E` and `0x1A2426`) | Same special case for infinity and not-a-number | Falls into the normal compare, which still ends at the same "return not-a-number" code (`0x1B0ABF`). Infinity gives the same result; for a not-a-number input only its bits and the error code can differ |
| Very low: not proven | `0xC0024` `je` | spare copy `0xC0021` of code inside `0xC0000` | never entered | The number `0x000C0021` is stored at `0x249F64`, in what looks like a (sound bank, sound) table. No reader of that table was found |
| Very low: not proven | `0x30005` `jl` | spare copy `0x30001` of code inside `0x2F9B0` | never entered | The bytes of `0x00030001` are at `0x241949`, in the middle of a table of small byte numbers. No reader was found |

For both unproven sites the same branch inside the whole function gets its flags from a known compare. Only the spare
copy guesses.

## How they were fixed (P3.4a)

1. **`0x30410`**: the seed `0x30410` (source `ptr-table @0x1ea350`) is gone from `config/seed_functions.json`. That
   address is inside a video codec table, so the "pointer" was two 16-bit table numbers. The seed cut the loop in
   half: the `cmp` ended up in one C function and the `jl` in the next. The whole function is now one piece.
2. **`0x1000DD`**: the 60 seeds `0x100010` to `0x10005A` and `0x1000C0` to `0x1000DF` are gone. They came from a list of
   counted numbers (`0x100050, 0x100051, ...` at `0x28F1A0`, `0x1000D9, ...` at `0x28F3C4`), not pointers.
3. **`0x1B0A42`** and **`0x1B01A7`**: `patch_flag_spots.py` (run by `APPLY_ANALYSIS_PATCHES.cmd`) gives both branches
   the condition `(eax & 0x7FF00000) == 0x7FF00000`. Every exit of the helpers `0x1B2DD0` and `0x1B2D8D` leaves eax so
   that this is exactly the lost flag, and nothing changes eax in between. No other reached code reads flags across a
   call, so a general rule in the translator was not needed.

Checked by translating twice, with and without the fix, and comparing every function: 24 functions changed, all at
these four places, and no new guesses appeared.

Still open, optional, no change in behaviour expected: add these ranges to `config/data_spots.json`. It removes 519 of
the sites: `0x1E4568-0x1E47F0`, `0x1E5C2B-0x1FE3D0`, `0x200F03-0x202914`, `0x202EC3-0x203D1C` (video codec tables),
`0x655DC-0x655E4`, `0xE7C80-0xE7C8C`, `0x1302D0-0x130330` (jump tables).

## How it works

The tool walks the original program from its entry point along every call, branch and jump table. It then adds
functions that are only reached through a stored address: addresses loaded by code already reached, and aligned values
in the data that point right behind the end of another function. That gives 532,019 instructions from 12,059 starts.
Nine pairs overlap, in two spots (`0x3FFFF`, `0x1DB04F`), neither near a site.

Rules, in the order they are tried:

- **Data.** The site is inside `0x1E4568-0x203D1C`. Proof: no reached instruction is in there and no branch or call of
  one leads in; the code that uses the tables (`0x1E2AFA`, `0x1E2B00`, `0x1E05EF`, `0x1E3AFB`, `0x1E3B01`) loads
  the pointers and then reads plain 8 and 16-bit numbers through them. The tool re-checks all of this on each run.
- **Switch table.** The site's bytes are entries of a jump table that reached code jumps through.
- **No effect.** The branch goes to the next instruction anyway. (No remaining site needs this one.)
- **Never entered.** The site is in a spare C copy that starts in the middle of a real function. Proof needs both
  halves: (1) going back through every caller in the generated C never gets to a real start, a jump table target, or
  a function our own C files call; (2) every place in the program file that holds the copy's address as a number, at
  any alignment, is shown to be something else: the sound chip's program, a text string, bytes across an
  instruction, a vertex shader header, a run of counted numbers, or one of eight places read by hand (listed in the
  tool). If even one is unexplained, the site is "not proven".
- **Wrong.** The copy is entered from a real start, and going backwards over every path (through calls and their
  returns too) always ends at an instruction that sets the needed flags. Then the original has a real condition where
  the translation has "never".

What the proof leans on:

- The game never works out a code address by arithmetic, other than through jump tables. Nothing seen suggests it
  does, but a tool like this cannot exclude it.
- The sound chip's program (`DOLBY` section) is never used as a list of addresses by the main processor.
- The walk does not reach 422 listed functions that are not in the data ranges. If one of them leads to a spare copy,
  that copy's stored addresses must still be explained, so this cannot turn an open site into a proven one.

## Looking for guesses outside the 552

The tool also asks, at every return from a call and every start of a translated piece: does the code read a flag that
was set before this point? In all reached code this happens only at the listed sites and at `0x1B01A7`. This covers the
carry flag too, which the translator keeps in its own variable.

Eight `loopne` lines also use the unset `_flags`. All are in the video codec tables.

Not covered: whether the flags are right where the translator *does* know which instruction set them.

## Checked by hand

22 places, against the disassembly:

| Places | Class | Seen |
|---|---|---|
| `0x30410`, `0x1000DD`, `0x1B0A42` | wrong | the compare is in one C function and the branch in the next; call path followed from the real start |
| `0x1B01A7` | wrong (extra) | C line reads `CMP_EQ(_fa, _fb)` left from before the call |
| `0x1EE5C0`, `0x1EEDB0`, `0x1E46F4`, `0x2031E2` | data | bytes are counting 16-bit numbers (`0A 00 1A 00 2A 00 ...`), the reader loads 16 bits |
| `0x655DC`, `0xE7C81`, `0x130320` | switch table | values point back into the function that jumps through them |
| `0x20007`, `0x50C42`, `0x5A403`, `0xA0A74`, `0xD04FC`, `0xD1002`, `0x100052`, `0x142078`, `0x208F00` | never entered | flag-setting instruction is right before; the whole function's C uses it correctly |
| `0x30005`, `0xC0024` | not proven | stored look-alikes looked at, no reader found |

What hand checking changed in the tool:

- The disassembler library reports no flags for `test [memory], register`. The first version therefore reported more
  than 200 false "flags cross a call" places. The tool now has its own table of which instructions set which flags.
- The first version missed that `0x1B0A42` and `0x1000DD` are entered: it overlooked calls written through a macro and
  pieces entered through a jump table.
- The other way round, `0x100052` looked like a second copy of the `0x1000DD` bug, but the real state 1 is translated
  whole (`sub_00100009`) and the cut-up pieces are never entered.
- Three sites started as not proven. `0xA6625` became proven after reading its last look-alikes: a debug string and
  the joins of two (name pointer, length) records.

## Running it

```
python tools/flag_sites.py --check
python tools/flag_sites.py --show 0x0A0A74 --out D:\Emulation\packs\parallel_2027\flag_sites
```

`--check` fails if the totals change, or if the two helper branches lose their real condition. If a later translation
changes the totals on purpose, update `EXPECT`.
