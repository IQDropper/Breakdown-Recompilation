# Objects and characters placed in an area (`.evd` records to models)

Status: worked out from the event files and the game's own readers, 2027-01-01 (task P4.5d). **No game run: nothing
here was checked on screen.** Tool: `tools/area_gltf.py`. Event file layout: `tools/evd_dump.py`; models: `nud.md`.

## The short version

- Three record types put a model in the world: `EV_TYPE_OBJ` (6,809 in the game), `EV_TYPE_MVOBJ` (2,303) and
  `EV_TYPE_CHAR_CREATE` (732).
- **Objects:** `obj_id` *is* the model number. No table in between.
- **Characters:** `LECHAR` is a number in the character table in `default.xbe`, which lists the body parts (body, head,
  hair, hands). Insects and cats are not in that table; they use `obj_id` like an object.
- **Place:** `POSITION_X/Y/Z` in area units (10 = 1 m), the same space as the scenery. A missing field counts as 0.
- **Rotation:** `ROTATION_X/Y/Z` in **degrees**, matrix **Rz * Ry * Rx** (X is applied to the model first).
- **Scale:** `SCALE_X/Y/Z` is read and thrown away. Objects are always drawn at model size.

```
python tools/area_gltf.py game_files/romdata hon_under_A out.gltf      # one section
python tools/area_gltf.py game_files/romdata hon_hon out.gltf          # a whole area
python tools/area_gltf.py game_files/romdata hon_hon --check           # measure the placements (needs numpy)
python tools/area_gltf.py game_files/romdata --check-rotation          # rotation test over every area
```

## Sure: read by the game's code

Addresses are in `default.xbe`. The table at 0x2436E4 pairs each record type with the function that builds it.

| Field | Used by | Meaning |
|---|---|---|
| `NAME`, `NAME_ID` | 0x2B080 | record name; short id that rules and scripts use |
| `MODE` | 0x2B080 | start state, see below. A saved state replaces it (`Save_GetEventMode` 0x28B40) |
| `POSITION_*` | 0x2B130 | place, default 0 |
| `ROTATION_*` | 0x2B130 | degrees, default 0; multiplied by 182.044 (65536 / 360) and cut to a whole 16-bit angle |
| `ROTATION_TYPE` | 0x34C70 | order of the turns, 0-5. 0 = Rz * Ry * Rx. The 59 records that have it all say 0; the default is 0 |
| `SCALE_*` | 0x2B130 | read into local variables that nothing uses afterwards |
| `obj_id`, `OBJ_ID` | 0x2B350, 0x322C0 | model number; `OBJ_ID` wins if both are there |
| `LEOBJ` | 0x34A00, 0x322C0 | object kind: picks special behaviour (moving objects: which code runs). Not needed for the model |
| `LECHAR` | 0x413C0 | roster id in the character table 0x248FE0 (`docs/decomp/characters.md`, part 4); default 7 |
| `EFFECT`, `EFFECT_ARG1/2` | 0x34A00 | extra effect on an object (not exported) |

`HAITI_FLG`, `BLOCK` and `WEAPON` do not occur as names in the executable, so the game cannot be reading them by
name: they are leftovers of the level tool.

**The link `obj_id` -> model** is also proven by the names: record `obj_door_status1_lock_YG_050` has `obj_id` 1103,
and model 1103 is called `obj_door_status1_lock_YG`. Over the whole game: all 6,771 `OBJ` records with a known
model start with that model's name, and 1,875 of 2,261 `MVOBJ` records do. The other 386 use a model with a slightly
different name (`obj_door_status0_lock_unlock_YG` uses `obj_door_status0_lock_YG`). 41 records have a number that is
in no pak, 39 have none.
One `LEOBJ` always goes with one `obj_id`.

**Character parts:** roster row -> outfit set -> variant -> four part lists (body, extra, left hand, right hand), each
with the model numbers. The first outfit is used, except for Alex, whose outfit depends on the area
(`Outfit_PickAlex` 0x4CB20). The row also has a size factor: 1.6 for the heavy T'lan, 1.05 for five other T'lan
kinds, 1.0 for the rest. The tool puts it on the node.

### `MODE`: what is there at the start

| Type | There from the start | Not there yet |
|---|---|---|
| `OBJ` (0x343D0) | 0, 1, 2 (0 and 1 turn into 2 on the first update) | 3, 4 = hidden |
| `CHAR_CREATE` (0x411D0) | 2, 5 | 0, 1, 3, 4 = waits for a rule (694 of 732 have 1); 6-10 = waits for its own condition |
| `MVOBJ` | not decoded | not decoded: the number is a state of that kind of object (0, 1-8, 400) |

Nothing is dropped for being off. Each node's extras hold `off_at_start`, `start` (the reason in words), `mode` and
all raw fields, and the records that are off sit under their own top node, such as `characters (off at start)`.

## Guesses

- **Which section a record belongs to.** Records in `<area>_<X>.evd` are sure. Records in the area's own file (all
  characters, most story objects) carry no section the game reads. The tool takes the section whose own events lie
  nearest; for characters only among the letters in `BLOCK`. Without using `BLOCK`, the nearest section agrees with
  those letters for 24 of 24 characters in hon_under and 59 of 69 in hon_hon.
- **Doubled records.** Neighbour sections often both list the same record (same name, place, rotation, mode), such as
  what stands between them. A whole-area export places it once. That the game never shows two is assumed.
- **Variant.** Some characters have several part variants; the tool takes the first and notes the count.
- **Records without `obj_id`:** the tool tries the model with the record's name and says so in the extras. The game
  itself would get model 0.
- **Moving objects are all counted as present**, because their `MODE` is not decoded.
- **Characters use the full record rotation and the rest pose.** In the game they play an animation and may use only
  the turn around Y; 726 of the 732 have no other turn anyway.

## Results

| | hon_under_A | hon_under (whole) | hon_hon (whole) |
|---|---|---|---|
| objects: found / placed / skipped | 20 / 20 / 0 | 400 / 303 / 97 | 748 / 632 / 116 |
| moving objects | 24 / 24 / 0 | 129 / 117 / 12 | 156 / 142 / 14 |
| characters | 6 / 6 / 0 | 24 / 24 / 0 | 74 / 74 / 0 |
| placed but off at start | 13 objects, 6 characters | 20 objects, 24 characters | 8 objects, 74 characters |

Why records were skipped:

| Reason | hon_under | hon_hon |
|---|---|---|
| same record in two sections' files, placed once | 96 objects, 6 moving | 107 objects, 10 moving |
| `obj_id` is not a model in any pak | 1 object | 9 objects, 2 moving |
| no `obj_id` and no model of that name | 6 moving (`obj_HG_top_AM`, `obj_HG_noHole_AM`) | 2 moving |

## Measured check

The collision mesh (`collision.md`) comes from other files than the event records, so agreement is real evidence.
The control is the same set moved 6 m in X and Z. Units: 10 = 1 m.

**Characters: height of the record against the nearest floor**

| | within 0.5 | within 2 | within 5 | no floor at the spot |
|---|---|---|---|---|
| hon_under, 24 | 17 | 24 | 24 | 0 |
| hon_under, control | 5 | 7 | 7 | 14 |
| hon_hon, 74 | 52 | 61 | 69 | 1 |
| hon_hon, control | 21 | 22 | 25 | 10 |

Misses in hon_hon (over 5 units, or no floor): one woman researcher, one male researcher, two soldiers, one cat.

**Objects: closest the model comes to any collision surface (floor, wall or ceiling)**

| | n | within 0.5 | within 2 | within 5 | control within 0.5 |
|---|---|---|---|---|---|
| hon_under objects | 300 | 164 (55%) | 193 (64%) | 219 (73%) | 29 (10%) |
| hon_under moving objects | 109 | 75 (69%) | 87 (80%) | 98 (90%) | 16 (15%) |
| hon_hon objects | 624 | 443 (71%) | 504 (81%) | 532 (85%) | 137 (22%) |
| hon_hon moving objects | 140 | 93 (66%) | 100 (71%) | 104 (74%) | 45 (32%) |

The rest, 15-27% further than 5 units, was not looked at one by one. Records at exactly (0, 0, 0) are left out.
Few objects stand on a floor with their underside (hon_under 46 of 300, hon_hon 267 of 624 within 0.5): many hang on
walls or ceilings.

**Rotation: does the face of a flat model match the surface it sits on?** All areas with collision, models turned by
something else than multiples of 90 degrees, within 50 cm of a surface:

| Reading | upright, Y only (30): within 10 degrees | 2-3 axes (123): within 2 | within 10 | median |
|---|---|---|---|---|
| **Rz * Ry * Rx (the game's)** | **17** | **57** | **92 (75%)** | **2.7** |
| Rx * Ry * Rz | 17 | 11 | 40 | 19.7 |
| Ry * Rx * Rz | 17 | 22 | 52 | 15.6 |
| all turns the other way | 1 | 27 | 56 | 12.3 |
| no rotation | 3 | 16 | 60 | 10.6 |

So order and direction are right. In hon_hon alone the test is weak (13 tilted models, 5 within 10 degrees); most
misses there are `obj_obj_clean_sweeper0_yagi`, a thin tool leaning on something, not lying against it.

Across the other areas the character floor check is weaker in `shaft`, `silo`, `silo2`, `tunnel2` and `ending` (20-50%
within 5 units). Not explained; lifts and moving floors without area collision are a likely reason, not checked.
`hill` has 48 of 60 and `park` 57 of 67 characters within 5 units; the tool finds no collision for `park2`, `park3` and `hill2`, so those are not measured.

The finished files were checked too: all 50 placed nodes of hon_under_A and all 848 of hon_hon, multiplied out from
the glTF, land where the record and the raw model say. Three textures of hon_hon were not found in any pak.

## Left open

- `MODE` of moving objects per `LEOBJ`, so switched-off ones can be marked.
- The parts some moving objects add by code, and effects, lights and sounds (`effects.md`, `lighting.md`, `sound.md`).
- Posing characters with their start animation (`MOT_SCRIPT`), and how a variant is picked.
- The models behind `obj_HG_*_AM` (no `obj_id`, `LEOBJ` 278-280).
