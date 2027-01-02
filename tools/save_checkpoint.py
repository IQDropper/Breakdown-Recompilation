"""save_checkpoint.py - list Breakdown's checkpoints and write a copy of a save that starts at any of them.

The game's checkpoint table (192 entries) is read from default.xbe at 0x270988: 16 bytes each,
(name pointer, place id, place id + 261, chapter). Names are area starts ("hon_under", "bettou", ...) or
checkpoints ("save_cp02a_02" ...). Checkpoint i belongs to the last area name above it. The checkpoint numbers are
NOT story order inside an area (cp02a_05 comes before cp02a_02); the chapter column is.

A save (UDATA/4e4d0009/<slot>/data.sav, 0x1FC50 bytes) is laid out in docs/formats/save_story.md. This tool sets:
  0x08 table index (must match the name or the slot shows DAMAGED GAME), 0x90 area, 0xB8 section, 0xE0 story-scene
  pack, 0x120 checkpoint name, 0x140 area check value (romdata/area/vsn[area id]);
  0x59C4 the 1000 story numbers (all 0, as in every real save seen so far, except
  the lab scene number 56) and 0x6964 the 2048 story flags, from
  tools/checkpoint_progress.json (made by tools/story_flags.py from the game's scripts);
  0x0C / 0x0E event-state list counts = 0 and the saved-object counts 0x6A98 / 0x6AA8 / 0x6AB8 = 0, so the level
  starts from its own defaults instead of another area's event states;
  Derrick's position (saved-object block + 0xC, 0x94E0 in real saves) = the checkpoint's trigger box, on the floor;
  Derrick's AI script id (hero block + 0x2E, u16) = the area's chapter control script. A script that is not in the
  new area's packs (a save made mid-scene, e.g. 989 burger room) leaves Derrick out after a cross-area jump;
  the 0x1400-byte MI_EVENT list at 0x7C30 is emptied with the event lists.
A slot folder also needs its SaveMeta.xbx ("Name=GAME nn"), or the load menu shows the slot as EMPTY: copy the
input slot's folder and replace data.sav, then set the Name line.
  Derrick's power level (+0xE4), and full life and stamina for it when it changes; his guns and grenades are emptied
  where the story leaves him none. Anywhere else guns are the player's own finds, so they stay as in the input save,
  as do carried items;
  Alex's record with her own script for the two saves her scripts make (save_cpai03_01 / _02).
Signature (0x1FC30, 20 bytes) = HMAC-SHA1 over 0..0x1FC30
with the recomp's console key (16 zero bytes, external/xboxrecomp kernel_bridge.c XboxSignatureKey).

Usage:
  python tools/save_checkpoint.py --list                         every checkpoint with its area and chapter
  python tools/save_checkpoint.py --progress                     what will be written for each checkpoint
  python tools/save_checkpoint.py IN.sav OUT.sav save_cp02b_02   copy IN to OUT at that checkpoint (re-signed)
      --block PACK      story-scene pack instead of the derived one     --keep-flags  leave flags/numbers as in IN
      --keep-events     leave IN's event-state and saved-object lists   --keep-pos    leave Derrick where IN had him
      --keep-ai         leave Derrick's AI script id as in IN           --keep-alex   leave Alex's record as in IN
      --keep-weapons    leave Derrick's power level, life, guns as in IN
  python tools/save_checkpoint.py --check FILE.sav               area/checkpoint, flags on, signature ok
Never point OUT at your real save folder; test with RECOMP_SAVE_DIR=<copy>.
"""
import hashlib
import hmac
import os
import struct
import sys

def _game_files():
    """game_files/ next to the repo; a git worktree under .claude/worktrees/ looks in the main checkout."""
    if os.environ.get('BREAKDOWN_GAME_FILES'):
        return os.environ['BREAKDOWN_GAME_FILES']
    d = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    while True:
        if os.path.exists(os.path.join(d, 'game_files', 'default.xbe')):
            return os.path.join(d, 'game_files')
        up = os.path.dirname(d)
        if up == d:
            return os.path.join(os.path.dirname(__file__), '..', 'game_files')
        d = up


XBE = os.path.join(_game_files(), 'default.xbe')
TABLE_VA = 0x270988
SIG_AT, SAVE_SIZE = 0x1FC30, 0x1FC50
INDEX_AT = 0x08                      # u32 table index of the checkpoint (must match the name)
AREA_AT, SECTION_AT, BLOCK_AT, CP_AT, FIELD = 0x90, 0xB8, 0xE0, 0x120, 32
# 0xB8 = loaded section ("area/hon_under_B"), 0xE0 = story-scene pack ("area/hon_under/block_B_s02a02_100_p")
SIZES = {AREA_AT: 0x28, SECTION_AT: 0x28, BLOCK_AT: 0x40, CP_AT: 0x20}   # text field sizes (to the next field)
VSN_AT = 0x140                       # u32 area check value = romdata/area/vsn[area id]
AREAS_VA = 0x2439D8                  # area table: 36-byte rows, name[16] inline, u32 id at +0x10
KEY = b'\0' * 16
VARS_AT, NVARS = 0x59C4, 1000        # story numbers (Global_Get/Set, script commands 760/759)
FLAGS_AT, FLAG_BYTES = 0x6964, 0x100  # story flags, bit i&7 of byte i>>3 (Global_IsOn / flag set, commands 770/769)
SAVE_FLAG = 2007                     # written by the save code itself (0x12AB80 != 0); kept from the input save
EVENTS_N_AT = 0x0C                   # u16 x2: 12-byte event-state records at 0x144, 0x84-byte records at 0x4944
OBJ_COUNTS = (0x6A98, 0x6AA8, 0x6AB8)  # saved objects put back by event id on load (0x28930 / 0x28A00 / 0x28A90)
BLOB_AT, HERO_OFF_AT = 0x7C30, 0x6A70  # saved-object data; u32 at 0x6A70 = offset of Derrick's block in it
MI_SIZE_AT = 0x6A6C                  # u32 size of the MI_EVENT list at the start of the saved-object data
HERO_AI = 0x2E                       # u16 in Derrick's block: his AI script id (+0x2C = motion script, 11)
# A character record (Derrick, Alex; CharRecord_Write 0x3A5C0, LifeSave_Write 0x49630, inventory 0x52690 / 0x52770)
REC_SIZE = 0x454                     # u16 0x1122 at +0, u16 size at +2, u16 0x7532 at +0x450
ALEX_OFF_AT, ALEX_SIZE_AT = 0x6A80, 0x6A84    # size 0 = no Alex in the save, her room stays reserved
LIFE = 0xE0                          # u16 flags, u16 class (0 Derrick, 1 Alex), u16 power level, f32 life, max, stamina, max
ITEMS, N_SLOTS = 0xF8, 10            # 10 x s16 carried item ids, -1 = empty
GUNS, GUN_SIZE = 0x10C, 0x4C         # 10 slots: s16 weapon id (-1 = none), then 0x48 bytes of weapon data
GUN_NOW = (0x4 + 2, 0x4 + 6, 0x4 + 0xA)       # u16 in the clip, in the chamber, in reserve (the maximum is 2 before each)
GRENADE = 0x404                      # s16 grenade id, then the same 0x48 bytes at +0x408: u16 max +8, u16 count +0xA
LEVEL_LIFE = [(170, 0), (250, 0), (250, 150), (250, 150), (400, 300), (400, 300), (400, 300), (600, 600), (600, 600)]
ALEX_LIFE = 400                      # life and stamina per level: Life_InitMax 0x48B40
PROGRESS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'checkpoint_progress.json')


def _xbe():
    d = open(XBE, 'rb').read()
    base = struct.unpack_from('<I', d, 0x104)[0]
    n, sh = struct.unpack_from('<II', d, 0x11C)
    secs = [struct.unpack_from('<6I', d, sh - base + i * 0x38)[1:5] for i in range(n)]

    def v2f(v):
        for va, vs, ra, rs in secs:
            if va <= v < va + rs:
                return ra + v - va
        raise ValueError(hex(v))
    return d, v2f


def area_ids():
    """{area name: id} from the game's area table (opening 0, hon_under 1, ... ending 22)."""
    d, v2f = _xbe()
    o, ids = v2f(AREAS_VA), {}
    for i in range(32):
        row = d[o + i * 36:o + i * 36 + 36]
        name = row[:16].split(b'\0')[0].decode('latin-1')
        if not name.replace('_', '').isalnum() or not name.islower():
            break
        ids[name] = struct.unpack_from('<I', row, 0x10)[0]
    return ids


def vsn_value(area):
    v = open(os.path.join(os.path.dirname(XBE), 'romdata', 'area', 'vsn'), 'rb').read()
    return struct.unpack_from('<I', v, 4 * area_ids()[area])[0]


def checkpoints():
    """[(name, area, place, chapter)] in story order."""
    d, v2f = _xbe()
    o, rows, area = v2f(TABLE_VA), [], None
    while True:
        p, a, _b, c = struct.unpack_from('<4I', d, o)
        if p == 0:
            break
        s = v2f(p)
        name = d[s:d.index(b'\0', s)].decode('latin-1')
        if not name.startswith('save_'):
            area = name
        rows.append((name, area, a, c))
        o += 16
    return rows


def sign(buf):
    buf[SIG_AT:SIG_AT + 20] = hmac.new(KEY, bytes(buf[:SIG_AT]), hashlib.sha1).digest()


def check(buf):
    def txt(at):
        return bytes(buf[at:at + FIELD]).split(b'\0')[0].decode('latin-1')
    ok = hmac.new(KEY, bytes(buf[:SIG_AT]), hashlib.sha1).digest() == bytes(buf[SIG_AT:SIG_AT + 20])
    return txt(AREA_AT), txt(CP_AT), ok


def section_of(area, name):
    """The section whose .evd holds the save point with NAME_ID == name, else the first section (area/<area>_A)."""
    sys.path.insert(0, os.path.dirname(__file__))
    import evd_dump
    folder = os.path.join(os.path.dirname(XBE), 'romdata', 'area', area)
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if f.endswith('.evd') and f[:-4] != area:
            for ev in evd_dump.read_evd(os.path.join(folder, f)):
                if evd_dump.get(ev, 'NAME_ID') == name:
                    return 'area/' + f[:-4]
    # save points are listed in the area's main .evd, not a section's: fall back to the first section
    if os.path.exists(os.path.join(folder, area + '_A.evd')):
        return 'area/%s_A' % area
    return 'area/' + area


def progress():
    import json
    with open(PROGRESS) as f:
        return json.load(f)['checkpoints']


def flags_of(buf):
    return [i for i in range(FLAG_BYTES * 8) if buf[FLAGS_AT + (i >> 3)] >> (i & 7) & 1]


def set_level(buf, hero, level):
    """Derrick's power level. A new level brings its own life and stamina, full; the difficulty's life factor is
    taken from the input save (its maximum against the base for its level). Same level: nothing changes."""
    was = struct.unpack_from('<H', buf, hero + LIFE + 4)[0]
    if was == level:
        return
    life_max = struct.unpack_from('<f', buf, hero + LIFE + 0xC)[0]
    factor = life_max / LEVEL_LIFE[was][0] if was < len(LEVEL_LIFE) and life_max > 0 else 1.0
    life, stamina = LEVEL_LIFE[level][0] * factor, LEVEL_LIFE[level][1]
    struct.pack_into('<H', buf, hero + LIFE + 4, level)
    struct.pack_into('<4f', buf, hero + LIFE + 8, life, life, stamina, stamina)


def clear_weapons(buf, hero):
    """What the game's own strip (0x51D10) does: no guns, no rounds, no grenades; fists (slot 0) and items stay."""
    for n in range(1, N_SLOTS):
        slot = hero + GUNS + n * GUN_SIZE
        struct.pack_into('<h', buf, slot, -1)
        for at in GUN_NOW:
            struct.pack_into('<H', buf, slot + at, 0)
    struct.pack_into('<h', buf, hero + GRENADE, -1)
    struct.pack_into('<H', buf, hero + GRENADE + 4 + 0xA, 0)


def set_alex(buf, script, pos):
    """Alex on her script. Where the input save has no Alex, a plain record is made: everything Resume_RestoreObjects
    0x2A3F0 reads, empty hands (bhb_mo_hero arms everyone but Derrick when it starts)."""
    off, size = struct.unpack_from('<II', buf, ALEX_OFF_AT)
    hero = struct.unpack_from('<I', buf, HERO_OFF_AT)[0]
    at = BLOB_AT + off
    if off < hero + REC_SIZE or at + REC_SIZE > SIG_AT:
        raise SystemExit('Alex\'s block offset (0x6A80) looks wrong in this save')
    if size != REC_SIZE:
        rec = bytearray(REC_SIZE)
        struct.pack_into('<HH', rec, 0, 0x1122, REC_SIZE)
        struct.pack_into('<H', rec, 0x450, 0x7532)
        struct.pack_into('<I', rec, 8, 2)                            # task flags: "not Derrick" (0x3AB60)
        struct.pack_into('<HHH', rec, LIFE, 0, 1, 0)
        struct.pack_into('<ff', rec, LIFE + 8, ALEX_LIFE, ALEX_LIFE)
        struct.pack_into('<%dh' % N_SLOTS, rec, ITEMS, *[-1] * N_SLOTS)
        for n in range(N_SLOTS):
            struct.pack_into('<h', rec, GUNS + n * GUN_SIZE, -1)
        struct.pack_into('<h', rec, GRENADE, -1)
        buf[at:at + REC_SIZE] = rec
        struct.pack_into('<I', buf, ALEX_SIZE_AT, REC_SIZE)
    struct.pack_into('<3f', buf, at + 0xC, *pos)
    struct.pack_into('<HH', buf, at + HERO_AI - 2, 11, script)       # motion script bhb_mo_hero, AI script
    struct.pack_into('<II', buf, at + 0x30, 0, 0)                    # their start arguments


def people(buf):
    """What the two records say: {'level', 'life', 'stamina', 'guns', 'grenades', 'items', 'alex_ai'}."""
    hero = BLOB_AT + struct.unpack_from('<I', buf, HERO_OFF_AT)[0]
    off, size = struct.unpack_from('<II', buf, ALEX_OFF_AT)
    life = struct.unpack_from('<4f', buf, hero + LIFE + 8)
    guns = {}
    for n in range(1, N_SLOTS):
        slot = hero + GUNS + n * GUN_SIZE
        gun = struct.unpack_from('<h', buf, slot)[0]
        if gun != -1:
            guns[gun] = [struct.unpack_from('<H', buf, slot + at)[0] for at in GUN_NOW]
    return {'level': struct.unpack_from('<H', buf, hero + LIFE + 4)[0], 'life': life[:2], 'stamina': life[2:],
            'guns': guns, 'grenades': struct.unpack_from('<H', buf, hero + GRENADE + 4 + 0xA)[0],
            'items': [i for i in struct.unpack_from('<%dh' % N_SLOTS, buf, hero + ITEMS) if i != -1],
            'alex_ai': struct.unpack_from('<H', buf, BLOB_AT + off + HERO_AI)[0] if size else None}


def set_checkpoint(buf, name, block='', keep_flags=False, keep_events=False, keep_pos=False, keep_ai=False,
                   keep_weapons=False, keep_alex=False):
    rows = checkpoints()
    idx = next((i for i, r in enumerate(rows) if r[0] == name), None)
    if idx is None:
        raise SystemExit('unknown checkpoint %s (see --list)' % name)
    area = rows[idx][1]
    p = progress().get(name, {})
    struct.pack_into('<I', buf, INDEX_AT, idx)
    struct.pack_into('<I', buf, VSN_AT, vsn_value(area))
    section = p.get('section') or section_of(area, name)
    block = block or p.get('block', '')
    for at, val in ((AREA_AT, 'area/' + area), (SECTION_AT, section), (BLOCK_AT, block), (CP_AT, name)):
        b, size = val.encode(), SIZES[at]
        if len(b) >= size:
            raise SystemExit('%r is too long for its %d-byte field' % (val, size))
        buf[at:at + size] = b + b'\0' * (size - len(b))
    if not keep_flags and 'flags' in p:
        keep = SAVE_FLAG in flags_of(buf)
        buf[VARS_AT:VARS_AT + 4 * NVARS] = bytes(4 * NVARS)
        buf[FLAGS_AT:FLAGS_AT + FLAG_BYTES] = bytes(FLAG_BYTES)
        for i in p['flags'] + ([SAVE_FLAG] if keep else []):
            buf[FLAGS_AT + (i >> 3)] |= 1 << (i & 7)
        for k, v in p.get('vars', {}).items():                   # e.g. 56 = lab scene (save_story.md 7)
            struct.pack_into('<i', buf, VARS_AT + 4 * int(k), v)
    if not keep_events:
        struct.pack_into('<hh', buf, EVENTS_N_AT, 0, 0)
        for at in OBJ_COUNTS:
            struct.pack_into('<I', buf, at, 0)
        mi = struct.unpack_from('<I', buf, MI_SIZE_AT)[0]           # MI_EVENT list (0xC8E30), put back by 0xC8F60
        if 0 < mi <= struct.unpack_from('<I', buf, HERO_OFF_AT)[0]:
            buf[BLOB_AT:BLOB_AT + mi] = bytes(mi)
    hero = BLOB_AT + struct.unpack_from('<I', buf, HERO_OFF_AT)[0]
    if hero + HERO_AI + 2 > SIG_AT:
        raise SystemExit('Derrick\'s block offset (0x6A70) looks wrong in this save')
    if not keep_pos and 'position' in p:
        struct.pack_into('<3f', buf, hero + 0xC, *p['position'])     # Derrick (0x94E0 in real saves)
        struct.pack_into('<3f', buf, hero + 0x18, *p['position'])    # Alex (0x94EC), next to him
    if not keep_ai and p.get('hero_ai'):
        struct.pack_into('<H', buf, hero + HERO_AI, p['hero_ai'])
    if not keep_weapons:
        if 'level' in p:
            set_level(buf, hero, p['level'])
        if p.get('weapons') == 'none':
            clear_weapons(buf, hero)
    if not keep_alex and 'alex_ai' in p:
        set_alex(buf, p['alex_ai'], p['alex_position'])
    assert len(buf) == SAVE_SIZE
    sign(buf)
    return p


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return 1
    if a[0] == '--list':
        for i, (n, ar, p, c) in enumerate(checkpoints()):
            print('%3d  chapter %2d  %-10s %s' % (i, c, ar, n))
        return 0
    if a[0] == '--progress':
        for n, e in progress().items():
            print('%3d %-9s %-16s ch%-2d %-6s %-16s %-42s %-18s flags=%d level=%s%s%s' % (
                e['index'], e['area'], n, e['chapter'], e['method'], e.get('scene', '-'), e.get('block', '-'),
                e.get('section', '-'), len(e['flags']), e.get('level', 'as input'), '?' if e.get('level_guess') else '',
                ' no guns' if 'weapons' in e else ''))
        return 0
    if a[0] == '--check':
        buf = bytearray(open(a[1], 'rb').read())
        print('area=%s checkpoint=%s signature_ok=%s' % check(buf))
        print('scene pack=%s section=%s flags on=%s' % (
            bytes(buf[BLOCK_AT:BLOCK_AT + 0x40]).split(b'\0')[0].decode('latin-1'),
            bytes(buf[SECTION_AT:SECTION_AT + 0x28]).split(b'\0')[0].decode('latin-1'), flags_of(buf)))
        print('power level=%(level)d life=%(life)s stamina=%(stamina)s guns=%(guns)s grenades=%(grenades)d '
              'items=%(items)s Alex script=%(alex_ai)s' % people(buf))
        return 0
    src, dst, name = a[:3]
    buf = bytearray(open(src, 'rb').read())
    if len(buf) != SAVE_SIZE:
        raise SystemExit('%s: %d bytes, expected %d' % (src, len(buf), SAVE_SIZE))
    if os.path.abspath(dst) == os.path.abspath(src):
        raise SystemExit('refusing to overwrite the input save')
    p = set_checkpoint(buf, name, a[a.index('--block') + 1] if '--block' in a else '', '--keep-flags' in a,
                       '--keep-events' in a, '--keep-pos' in a, '--keep-ai' in a, '--keep-weapons' in a,
                       '--keep-alex' in a)
    open(dst, 'wb').write(buf)
    print('wrote %s: area=%s checkpoint=%s signature_ok=%s' % ((dst,) + check(buf)))
    print('  scene=%s pack=%s flags=%d (%s) hero AI=%s %s' % (
        p.get('scene', '-'), p.get('block', '-'), len(p.get('flags', [])), p.get('method', 'no progress entry'),
        p.get('hero_ai', '-'), p.get('hero_ai_name', '')))
    print('  power level=%s%s guns=%s' % (p.get('level', 'as input'), ' (guess)' if p.get('level_guess') else '',
                                         p.get('weapons', 'as input')))
    if 'position' not in p:
        print('  no trigger box for %s: Derrick stays where the input save had him' % name)
    return 0


if __name__ == '__main__':
    sys.exit(main())
