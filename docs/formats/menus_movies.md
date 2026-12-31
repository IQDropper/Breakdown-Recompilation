# Menus (.asb / .ast) and movies (.xmv) (P4.9)

Read from the disc files and the code. Nothing here was checked in a running game.

## Menu files

The 2D/3D menus are four pairs of files in `romdata/common`:

| Menu | Files | Textures |
|---|---|---|
| Title / main menu / options / saving | `r_BD00` | 49 |
| Pause menu (weapons, items, map tags) | `r_PauseMain` | 12 |
| Extras gallery | `r_Gallery` | 8 |
| Sound room (music player) | `r_SoundRoom` | 12 |

Each menu has two copies: `r_X` and `r_X_USA` (`_US` for Gallery and SoundRoom). The Gallery and SoundRoom copies
are byte-identical. The title and pause copies differ only in a few textures with English text or layout:

- **Title:** SELBACK, License, PreSta (the "press start" screen), E_Opt_Sw_Tex, Akebono, ConConTug.
- **Pause:** Pause_Parts01, Paused_KNBN01, Paused_Moji01, P_Akebono, CC_Tug.

The `.asb` layouts differ more (687,898 bytes in the title file).

The code also names `romdata/test/r_Test00.asb`, a test menu used by 0x131BC0 and 0x131EC0. That file is not on the
disc.

### .ast: the textures

```
+0x00  "ASPT"
+0x04  count (u32)
+0x08  count x u32: offset of each texture's name (zero-terminated text, right after the table)
then   count x TIM2 block, one per name, in the same order; FF padding before the first block
```

Each block is a TIM2 picture, the PS2 texture container, kept from the PS2 version:

- The block header is `"TIM2"`, version 0x80, format 1 (128-byte aligned), and 1 picture.
- The picture header starts at +0x80: total size, palette size, image size, header size, ..., image type, width,
  height.
- All 162 textures on the disc use **image type 12** with no palette and 1 byte per pixel. That type is not one of the
  standard TIM2 types; one byte per pixel matches DXT3/DXT5 [guess: one of the two; not tested by decoding].
- Sizes go from 8x16 to 512x512.

The TIM2 check in the code is at 0x19BB90 / 0x19BBB0 (they compare against the "TIM2" word at 0x283468).

### .asb: the menu scene

The `.asb` is a small 3D scene: camera, light, the texture table, a script, and then animation blocks.

```
+0x00  "ASBF"
+0x04  float 2.02 (version)
+0x10  texture count (same as the .ast count)
+0x20  three counts [not traced]      e.g. BD00_USA 0x154 / 0x198 / 0x3FF, SoundRoom 9 / 0 / 0x20
+0x30  0x60, 0x180, 0, 0xF0           same in all four files
+0x48  size or offset fields          [not traced]
+0x58  first block
```

The blocks are named with a 4-letter tag padded with `a` characters to 16 bytes:

| Tag | What it holds |
|---|---|
| `Camr` | the menu camera (0x60) |
| `Ligt` | the light (0xF0) |
| `TXTS` ... `TXTE` | the texture table. Each 0x14-byte entry has a name offset, the TIM2 block's offset inside the `.ast`, the index, and the width and height as floats. The entries are stored last to first. So `TXT` means texture, not text. |
| `SCRS` ... `SCRE` | the menu script (offsets, counts and flags) [layout not traced] |
| `Start`, `Draw`, `RObj`, `RLgt`, `RCmr` | named states and draw entries. Their names are the menu parts, for example `aPlay`, `aStop`, `aaaDial`, `aaaVolLamp1` and `Glass_SR` in the sound room. |
| `ReOS`/`ReOE`, `ReVS`/`ReVE`, `ReCS`/`ReCE`, `ReLS`/`ReLE`, `ReMS`/`ReME` | one set per animation: object, V [guess: visibility or vertex], camera, light and motion tracks. The sound room has 9 sets; Start blocks match the set count. |

The SoundRoom file's script ends with the name `rootScript`.

### Which copy the game loads

The title menu loader 0x11CFC0 and the pause menu loader 0x1225C0 call 0x1FE80. If it returns **1** they load
`r_X`; otherwise they load `r_X_USA`. The loader (0x1133D0) creates the menu task and starts the async load.

**0x1FE80 is the game's region code, not a difficulty flag.** 0x1FDE0 sets it once, in the low 4 bits of
`[[0x29F6D8]+0x58]+8`, from the build's region:

- 0x979E0 returns the build region. It is a constant `return 1` on this disc.
- Region **0** gives code 1 (Japan).
- Region **1** gives code 0 (North America). **This disc** is region 1.
- Region **2** (Europe) maps the console language through a table: German 2, French 3, Spanish 4, Italian 5, English
  and others 6.

What each code changes:

| Code | Menu files | Difficulty set | Opening movie |
|---|---|---|---|
| 0 (North America; this disc) | `_USA` | 4-7 (stronger enemies) | `opening_b` |
| 1 (Japan) | plain `r_X` | 0-3 (kinder) | `opening_b` |
| 2 (Europe, German console) | `_USA` | 4-7 | `opening_bt` |
| 3-6 (Europe, other languages) | `_USA` | 4-7 | `opening_b` |

The North America build always runs with code 0, so the plain (Japanese) menu files are never loaded on this disc.
That explains a save that started on NORMAL storing difficulty 5.

## Movies

The movies are in `romdata/movie`. `movie/xmv_list` (read by 0x12300) lists 23 names plus `dummy`. A movie's place
in that list is its number. `Movie_PlayXmv` (0x11B30) builds `romdata/movie/%s.xmv` and takes (name, mode, caption
id); -1 means no caption.

**Header** (XMV, the Xbox video format):

- +0x0C is `"xobX"` and +0x10 is the version (4).
- Then width, height, length in ms, and the number of sound tracks.
- From +0x24 there are 12 bytes per sound track: codec (105 = Xbox ADPCM, 1 = PCM), channels, and rate.

| # | Movie | Size | Length | Sound |
|---|---|---|---|---|
| 0 | namcologo | 640x480 | 5.7 s | stereo ADPCM 44.1 kHz |
| 1 | warning | 640x480 | 4.0 s | stereo PCM |
| 2 | dolby | 640x480 | 5.0 s | 6 mono tracks, 48 kHz (5.1) |
| 3-4 | opening_b, opening_b51 | 640x480 | 123.2 s | stereo / 5.1 |
| 5-6 | opening_bt, opening_bt51 | 640x480 | 123.2 s | stereo / 5.1 |
| 7-8 | opening_credit, opening_credit51 | 640x480 | 54.1 s | stereo / 5.1 |
| 9 | E3Mov (the E3 trailer) | **640x540** | 274.4 s | stereo |
| 10-15 | hand_bone, sabaku, haikyo, nise_alex, kenkyu, genwaku_rush_last | 640x480 | 2.3-3.9 s | stereo |
| 16-18 | alex_death, gianni_death, stephania_death | 640x480 | 15-20 s | stereo |
| 19 | kyojin_miira | 640x480 | 13.5 s | stereo |
| 20-22 | ED_01, ED_02, ED_02E | 640x480 | 304 / 217 / 40 s | stereo (ED_02E is PCM) |

The opening is picked by 0x26500, using the name table at 0x2435B8 (8 entries of 20 bytes):

- **+1** if 0x20000 returns 5. 0x20000 reads the console's audio setting, so 5 means 5.1 sound; this picks the
  `51` file.
- **+2** if the region code is 1 (Japan).
- **+4** if 0x1FEB0 is false (region code 2, a German console). This picks `opening_bt`.

It plays with caption 0x6B7 (1719). `opening_bt` is the same length as `opening_b`; it is the version for German
consoles [guess: a cut or re-titled version for the German release; the picture was not compared].

**`true_end.xmv` is not a movie.** It is 2,688 bytes of keyboard-mash text ("jdkf jasf8hj aslfjdsklaf ..."). It is
not in `xmv_list`, and nothing in the code names it. It is a placeholder for an ending that was never made.

## Still open

- The `.asb` header counts, the `SCRS` script layout, and the track data inside the `Re??` blocks.
- Which DXT type image type 12 is (decode one texture to check).
- Show the menus in play: the TIM2 path and the "_USA" choice (F7 or a log on 0x1FE80).

## Code map

| Address | What it does |
|---|---|
| 0x11B30 | `Movie_PlayXmv` (name, mode, caption id) |
| 0x12300 | reads `movie/xmv_list` |
| 0x1FDE0 | sets the region code from the build region and console language |
| 0x1FE80 | `Game_RegionCode`: returns the region code (0 North America, 1 Japan, 2-6 Europe by language) |
| 0x1FEB0 | false only for region code 2 (German) |
| 0x20000 | console audio setting (5 = 5.1) |
| 0x26500 | picks and plays the opening movie |
| 0x979E0 | build region (constant 1 = North America) |
| 0x11CFC0 | title menu: loads `r_BD00(_USA).ast/.asb` |
| 0x1225C0 | pause menu: loads `r_PauseMain(_USA)` |
| 0x134830 | sound room: loads `r_SoundRoom(_US)` |
| 0x131BC0 / 0x131EC0 | test menu `romdata/test/r_Test00.asb` (not on the disc) |
| 0x1133D0 | creates a menu task and starts loading its files |
| 0x19BB90 / 0x19BBB0 | TIM2 checks |
