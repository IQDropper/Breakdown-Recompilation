"""story_flags.py - work out Breakdown's story flags for every checkpoint, from the game's own scripts (P4.7).

How the game tracks story progress (docs/formats/save_story.md):
  * a store of 2048 on/off flags and 1000 numbers (task 0x2A8E04), saved at 0x6964 (flags) and 0x59C4 (numbers);
  * each chapter has a hero control script bhb_ai_sNN_HE. Its state 'FlagCheck' walks the scene flags in story
    order ('wake', 'tut1', 'tut2', ...): for the first scene whose 'done' flag is off it loads that scene's block
    pack (cmd_982/cmd_866) and, once Derrick walks into the scene's trigger box (cmd_848 == 2), switches to
    'Change_<scene>_AI', which hands control to the scene's own AI script (cmd_678). That scene script sets the
    scene's 'done' flag (cmd_769(flag, 1)) and hands back.

This tool replays that loop without the game: it runs FlagCheck in a small AAS2 interpreter (Global_IsOn answered
from the current flag set, every trigger box reported as touched), takes the scene it picks, switches on the flags
that scene's scripts set with constants, and repeats. The result is the story as a list of scenes, each with the
flags that are on when it starts. Checkpoints are then placed on that list (save_checkpoint.py --progress).

Usage:
  python tools/story_flags.py                       the scene list, every chapter
  python tools/story_flags.py --json tools/checkpoint_progress.json   the per-checkpoint table save_checkpoint.py uses
"""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import aas2_dis as A  # noqa: E402
import bdpk  # noqa: E402
import evd_dump  # noqa: E402

# game commands used here (config/aas2_natives.csv)
C_STATE_CHANGE, C_FLAG_SET, C_FLAG_ON, C_VAR_SET, C_VAR_GET = 19, 769, 770, 759, 760
C_BLOCK_FIND, C_BLOCK_LOAD, C_EV_EXISTS, C_EV_MODE, C_SET_AI, C_CPAI = 982, 866, 865, 848, 678, 1519
DEBUG_FLAGS = set(range(2000, 2048))   # 2000-2005 debug starts (Pad_Held), 2007 written by the save code itself
SCENE_ID = re.compile(r'_(s\d\d[a-z]?\d\d_\d\d\d)_')
C_AREA_ID = 871               # byte 0x29C5F5 = id of the area being played (romdata area table)

# area order of the story and the chapter control script each area runs (bhb_ai_sNN_HE in the area's pack)
AREAS = ['opening', 'hon_under', 'bettou', 'hon_hon', 'plant', 'labo1', 'labo2', 'shaft', 'kyodo1', 'gesui',
         'tunnel2', 'park', 'hill', 'silo', 'future', 'future2', 'park2', 'hill2', 'silo2', 'axis', 'park3', 'ending']


# labo1 / labo2 have no chapter script: each scene's own script (bhb_ai_s05XNN_010_HE) is handed to Derrick by an
# OBSERVE_AND event when he walks into the previous scene's areahit_s05XNN_o box (docs/formats/save_story.md 7).
# Which scene each lab save box belongs to, from where it sits against those hand-off boxes, the scene block packs
# (block_<section>_s05XNN_*) and the checkpoint table's chapter column. '?' marks a best guess.
LAB_SCENES = {
    'save_cp05a_02': 'a01', 'save_cp05a_03': 'a02', 'save_cp05a_04': 'a02', 'save_cp05a_05': 'a02',
    'save_cp05a_06': 'a03', 'save_cp05a_07': 'a03', 'save_cp05a_08': 'a03', 'save_cp05a_09': 'a03',
    'save_cp05a_10': 'b01', 'save_cp05a_11': 'b01', 'save_cp05a_12': 'b01', 'save_cp05a_13': 'b01',
    'save_cp05a_14': 'b01', 'save_cp05a_15': 'b02', 'save_cp05a_16': 'b02', 'save_cp05a_17': 'c01',
    'save_cp05a_18': 'c01',
    'save_cp05b_02': 'c02', 'save_cp05b_03': 'c02', 'save_cp05b_04': 'c02', 'save_cp05b_05': 'c03',
    'save_cp05b_06': 'c03', 'save_cp05b_07': 'c04', 'save_cp05b_08': 'c06', 'save_cp05b_09': 'c06?',
    'save_cp05b_10': 'c07?', 'save_cp05b_11': 'd01', 'save_cp05b_12': 'd02', 'save_cp05b_13': 'd02',
    'save_cp05b_14': 'd02?',
}
LAB_SCENE_VAR = 56         # story number each lab scene script sets first thing (11 .. 51); Alex's script reads it
# future / future2 (chapter 8): bhb_ai_s08_HE picks its scene from the first of these flags that is OFF
# (1401 a02, 1406 a03, 1408 a04, 1410 a05, 1412 a06, 1415 a07, 1425 a08, 1426 a09). Only 1401/1406 (a02, a03),
# 1408 (a04) and 1412 (a06) are ever switched on, so from a05 on the save must hold the scene script itself.
# {checkpoint: (Derrick's script, or '' to keep bhb_ai_s08_HE, the pick flags the earlier scenes switched on)}.
CH8_SCENES = {
    'save_cp08a_02': ('', []), 'save_cp08a_03': ('', []),
    'save_cp08a_04': ('bhb_ai_s08a03_010_HE?', [1401, 1406]), 'save_cp08a_05': ('bhb_ai_s08a03_010_HE?', [1401, 1406]),
    'save_cp08a_06': ('', [1401, 1406]),                              # s08_HE then picks a04 (1408 off)
    'save_cp08a_07': ('bhb_ai_s08a05_010_HE?', [1401, 1406, 1408]),
    'save_cp08a_08': ('bhb_ai_s08a05_010_HE?', [1401, 1406, 1408]),   # box LE_0_004 then hands a06
    'future2': ('bhb_ai_s08a06_010_HE', [1401, 1406, 1408, 1412]),    # what Derrick carries in; box LE_0_000 -> a07
    'save_cp08b_02': ('bhb_ai_s08a07_010_HE', [1401, 1406, 1408, 1412]),
    'save_cp08b_03': ('bhb_ai_s08a07_010_HE', [1401, 1406, 1408, 1412]),
    'save_cp08b_04': ('bhb_ai_s08a07_010_HE', [1401, 1406, 1408, 1412]),
    'save_cp08b_05': ('bhb_ai_s08a07_010_HE', [1401, 1406, 1408, 1412]),  # box LE_0_008 then hands a08
    'save_cp08b_06': ('bhb_ai_s08a07_010_HE', [1401, 1406, 1408, 1412]),
}

# park / hill / silo (chapter 7) and the chapter 9 areas: like the lab, each scene's script is handed to Derrick by an
# OBSERVE_AND event when he walks into a leareahit_trigger box. bhb_ai_s07_HE always hands bhb_ai_s07a02_HE, which only
# park carries, so hill and silo must start on bhb_ai_s07_HE2 (what Derrick carries out of park and hill). bhb_ai_s09_HE
# only sets the life group, so it is right wherever no scene has started yet. {checkpoint or area: script, '?' = guess}
SCENE_SCRIPTS = {
    'save_cp07a_05': 'bhb_ai_s07b02_HE', 'save_cp07a_06': 'bhb_ai_s07b02_HE', 'save_cp07a_07': 'bhb_ai_s07b02_HE?',
    'save_cp07a_08': 'bhb_ai_s07b02_HE?', 'save_cp07a_09': 'bhb_ai_s07b02_060_HE?',
    'save_cp07a_10': 'bhb_ai_s07b03_HE', 'save_cp07a_11': 'bhb_ai_s07b03_HE',
    'hill': 'bhb_ai_s07_HE2', 'save_cp07b_02': 'bhb_ai_s07b04_HE', 'save_cp07b_03': 'bhb_ai_s07b05_020_HE',
    'save_cp07b_04': 'bhb_ai_s07b05_020_HE?', 'save_cp07b_05': 'bhb_ai_s07b05_020_HE?',
    'save_cp07b_06': 'bhb_ai_s07c01_000_HE?', 'save_cp07b_07': 'bhb_ai_s07c01_000_HE?',
    'silo': 'bhb_ai_s07_HE2', 'save_cp07c_14': 'bhb_ai_s07d04_HE', 'save_cp07c_15': 'bhb_ai_s07d04_HE?',
    'save_cp09b_02': 'bhb_ai_s09a03_HE', 'save_cp09c_07': 'bhb_ai_s09b03_HE', 'save_cp09c_08': 'bhb_ai_s09b03_HE?',
    'save_cp09e_03': 'bhb_ai_s09d01_020_HE?',
}
SCENE_SCRIPTS.update({'save_cp07c_%02d' % n: 'bhb_ai_s07d01_HE' for n in range(2, 14)})
SCENE_SCRIPTS['save_cp07c_16'] = 'bhb_ai_s07d01_HE'

# hon_hon (chapter 3): bhb_ai_s03_HE stays Derrick's script and loads each scene pack when he walks into its
# Pack_Load_* box, then switches that pack's flag on so it never loads again. So a save past a box must hold both the
# pack and the flag. 431 CD, 451 E, 462 FG, 471 H c02, 491 H c03, 513 I d02, 522 I d03, 541 K; 452 gas mask, 453 / 454
# sprinkler panel. {checkpoint: (scene pack, flags it adds to the checkpoint before, script or '', position box / point or '')}
_CH3 = 'area/hon_hon/block_'
CH3_SCENES = {
    'save_cp03_02': (_CH3 + 'CD_s03b01_010_p', [431], '', ''),
    'save_cp03_03': (_CH3 + 'CD_s03b01_010_p', [], '', ''),
    'save_cp03_04': (_CH3 + 'CD_s03b01_010_p', [], '', ''),          # switched off in the level (MODE 4)
    'save_cp03_05': (_CH3 + 'CD_s03b01_010_p', [], '?', ''),         # beside the gas mask: 452 may be on already
    'save_cp03_06': (_CH3 + 'CD_s03b01_010_p', [452], '', ''),       # the panel switches this save off and 07 on
    'save_cp03_07': (_CH3 + 'CD_s03b01_010_p', [453], '', ''),
    'save_cp03_08': (_CH3 + 'E_s03b04_010_p', [451, 454], '', ''),
    'save_cp03_09': (_CH3 + 'E_s03b04_010_p', [], '', ''),
    'save_cp03_10': (_CH3 + 'FG_s03b05_010_p', [462], '', ''),
    'save_cp03_11': (_CH3 + 'FG_s03b05_010_p', [], '', ''),
    'save_cp03_12': (_CH3 + 'FG_s03b05_010_p', [], '', ''),          # Pack_Load_H010 is the next step
    # Alex's scripts make these two; 488 / 514 tell them they were just resumed (each clears its own)
    'save_cpai03_01': (_CH3 + 'H_s03c03_010', [470, 471, 479, 483, 484, 485, 487, 489, 491, 488], '?', 'hero01'),
    'save_cpai03_02': (_CH3 + 'I_s03d02_010', [-488, 511, 512, 513, 514], 'bhb_ai_s03d03_020_HE?',
                      (725.0, 600.0, -1850.0)),                  # where that script's own test start puts him
    'save_cp03_13': (_CH3 + 'K_s03e01_010', [-514, 522, 534, 538, 541], '?', ''),       # switched off in the level
    # the game has s03d03_040_HE here, which waits for the switchboard; our saves hold no object states, and
    # s03_HE takes the roof door by itself
    'save_cp03_14': (_CH3 + 'K_s03e01_010', [542], '', ''),
    'save_cp03_15': (_CH3 + 'K_s03e01_010', [-542, 543], '', ''),
}


def game_files():
    if os.environ.get('BREAKDOWN_GAME_FILES'):
        return os.environ['BREAKDOWN_GAME_FILES']
    d = os.path.abspath(os.path.join(HERE, '..'))
    while True:
        if os.path.exists(os.path.join(d, 'game_files', 'default.xbe')):
            return os.path.join(d, 'game_files')
        up = os.path.dirname(d)
        if up == d:
            return os.path.join(HERE, '..', 'game_files')
        d = up


ROM = os.path.join(game_files(), 'romdata')


class Script:
    """One BHEV script: states by number and name, each with its start/run/stop programs."""

    def __init__(self, name, data):
        self.name = name
        top = A.parse(data)
        self.root = top[0]
        self.states = []          # [(name, {'start': aas2, 'run': aas2, 'stop': aas2})]
        self.subs = []
        for tag, i, nm, part, aas2 in A.programs(self.root):
            lst = self.states if tag == 'STAT' else self.subs
            while len(lst) <= i:
                lst.append(['', {}])
            lst[i][0] = nm
            lst[i][1][part] = aas2

    def state_index(self, name):
        return next((i for i, (n, _) in enumerate(self.states) if n == name), None)

    def all_programs(self):
        for _, parts in self.states + self.subs:
            for a in parts.values():
                yield a

    def const_calls(self, cmd):
        """Every call of game command cmd with its (constant where known) arguments, in file order."""
        for a in self.all_programs():
            for pc, op, arg, ln, extra in A.walk(a):
                if op == 'CAL' and arg - A.NATIVE_BASE == cmd:
                    yield extra


def load_scripts():
    """{id: Script} and {name: id} for every script, first pack wins (packs list the shared ones again)."""
    by_id, ids, packs = {}, {}, {}
    for r, _, fs in sorted(os.walk(ROM)):
        for f in sorted(fs):
            if not f.endswith('.pak'):
                continue
            p = os.path.join(r, f)
            d = None
            for k, i, sz, off, name in bdpk.entries(p):
                if k != 3:
                    continue
                packs.setdefault(name, []).append(os.path.relpath(p, ROM).replace('\\', '/'))
                if i in by_id:
                    continue
                d = d or open(p, 'rb').read()
                try:
                    by_id[i] = Script(name, d[off:off + sz])
                    ids[name] = i
                except ValueError:
                    pass
    return by_id, ids, packs


class Halt(Exception):
    pass


def run(aas2, flags, vars_, log, limit=20000, touched=2, area_id=0):
    """Run one program once. flags/vars_ are read and written. log collects (what, value) events.
    Returns the state number given to State_Change, or None."""
    code = aas2.find('CODE')
    if code is None:
        return None
    ctbl = aas2.find('CTBL')
    ins = A.decode(code.data)
    at = {pc: k for k, (pc, *_r) in enumerate(ins)}
    ints = [0] * 64
    st = []
    k = 0
    steps = 0

    def push(v):
        st.append(v)
        if isinstance(v, int):
            ints[0] = v

    while 0 <= k < len(ins):
        steps += 1
        if steps > limit:
            raise Halt('step limit')
        pc, op, arg, ln = ins[k]
        nxt = k + 1
        if op in ('PSHIN', 'PSHINC', 'PSHINS'):
            push(arg)
        elif op in ('PSHIN0', 'PSHIN1'):
            push(int(op[-1]))
        elif op in ('PSHS', 'PSHSC'):
            st.append(A.cstr(ctbl.data if ctbl else None, arg))
        elif op in ('PSHID', 'PSHIDC'):
            st.append(('var', arg))
        elif op == 'PSHI':
            push(ints[arg] if 0 <= arg < 64 else 0)
        elif re.match(r'PSHI[0-7]$', op):
            push(ints[int(op[-1])])
        elif op.startswith('PSHF') or op.startswith('PSHFN'):
            st.append(0.0)
        elif op == 'POP':
            del st[len(st) - max(arg, 0):]
        elif op.startswith('POP'):
            del st[len(st) - int(op[3:]):]
        elif op == 'MV_I1_I0':
            ints[1] = ints[0]
        elif op in ('CMP_I1_IN', 'CMP_I1_INC', 'CMP_I1_INS'):
            ints[0] = ints[1] - arg
        elif op == 'END':
            break
        elif op in A.ABS_JUMPS or op in A.REL_JUMPS:
            target = arg if op in A.ABS_JUMPS else pc + ln + arg
            base = op.rstrip('CS') if op not in ('BRA', 'BRAC') else 'BRA'
            take = True
            if base in ('JPZ', 'BRZ'):
                take = ints[0] == 0
            elif base in ('JPNZ', 'BRNZ'):
                take = ints[0] != 0
            if take:
                nxt = at[target]
        elif op == 'CAL' and arg < A.NATIVE_BASE:
            o = A.CAL_OPS.get(arg, '')
            a = st[-2] if len(st) >= 2 else 0
            b = st[-1] if st else 0
            ai = a if isinstance(a, int) else 0
            bi = b if isinstance(b, int) else 0
            r = None
            if o == 'set' and isinstance(a, tuple):
                ints[a[1]] = bi
                r = bi
            elif o in ('preinc', 'postinc', 'predec', 'postdec'):
                if isinstance(b, tuple):
                    old = ints[b[1]]
                    ints[b[1]] += 1 if o.endswith('inc') else -1
                    r = ints[b[1]] if o.startswith('pre') else old
            elif o in A.BINOPS and not o.startswith('f'):
                sym = A.BINOPS[o]
                r = {'+': ai + bi, '-': ai - bi, '*': ai * bi, '/': int(ai / bi) if bi else 0,
                     '==': int(ai == bi), '<': int(ai < bi), '<=': int(ai <= bi), '>': int(ai > bi),
                     '>=': int(ai >= bi), '!=': int(ai != bi), '%': ai % bi if bi else 0, '&': ai & bi,
                     '|': ai | bi, '^': ai ^ bi, '<<': ai << (bi & 31), '>>': ai >> (bi & 31),
                     '&&': int(bool(ai) and bool(bi)), '||': int(bool(ai) or bool(bi))}.get(sym)
            elif o == 'neg':
                r = -bi
            elif o == 'not':
                r = ~bi
            elif o == 'lnot':
                r = int(not bi)
            if r is not None and not o.startswith('f'):
                ints[0] = r
        elif op == 'CAL':
            n = arg - A.NATIVE_BASE
            cnt = len(A.ARGTYPES.get(n, ''))
            args = st[len(st) - cnt:] if cnt else []
            r = 0
            if n == C_FLAG_ON:
                r = int(args[0] in flags)
                log.append(('ask', args[0]))
            elif n == C_FLAG_SET:
                (flags.add if args[1] else flags.discard)(args[0])
                log.append(('flag', args[0], args[1]))
            elif n == C_VAR_GET:
                r = vars_.get(args[0], 0)
            elif n == C_VAR_SET:
                vars_[args[0]] = args[1]
                log.append(('var', args[0], args[1]))
            elif n == C_BLOCK_FIND:
                r = -1
            elif n == C_BLOCK_LOAD:
                log.append(('block', args[0]))
            elif n == C_EV_EXISTS:
                r = 1
            elif n == C_EV_MODE:
                r = touched
                log.append(('trigger', args[0]))
            elif n == C_SET_AI:
                log.append(('ai', args[0]))
            elif n == C_CPAI:
                log.append(('cpai', args[0]))
            elif n == C_AREA_ID:
                r = area_id
            elif n == C_STATE_CHANGE:
                return args[0]
            ints[0] = r if isinstance(r, int) else 0
        k = nxt
    return None


def flag_check(script, flags, vars_, area_id):
    """Run FlagCheck (start, then run) once. -> (state index or None, log)."""
    i = script.state_index('FlagCheck')
    log = []
    for part in ('start', 'run'):
        a = script.states[i][1].get(part)
        if a is not None:
            s = run(a, set(flags), dict(vars_), log, area_id=area_id)
            if s is not None:
                return s, log
    return None, log


def scene_writes(by_id, first, chapter_id, seen=None):
    """Constant flag and number writes of a scene's AI script and every AI script it hands to (not back to the
    chapter script). -> ({flag: set of values}, {var: last value}, [script names])."""
    seen = set() if seen is None else seen
    fl, vs, names = {}, {}, []
    todo = [first]
    while todo:
        sid = todo.pop()
        if sid in seen or sid == chapter_id or sid not in by_id:
            continue
        seen.add(sid)
        sc = by_id[sid]
        names.append(sc.name)
        for args in sc.const_calls(C_FLAG_SET):
            if len(args) == 2 and isinstance(args[0], int) and isinstance(args[1], int):
                fl.setdefault(args[0], set()).add(1 if args[1] else 0)
        for args in sc.const_calls(C_VAR_SET):
            if len(args) == 2 and isinstance(args[0], int) and isinstance(args[1], int):
                vs[args[0]] = args[1]
        for args in sc.const_calls(C_SET_AI):
            if args and isinstance(args[0], int):
                todo.append(args[0])
    return fl, vs, names


def replay(by_id, ids, chapter_name, flags, vars_, area_id, max_scenes=80):
    """Walk one chapter script's scenes in order. Yields scene dicts; flags/vars_ are updated in place."""
    cid = ids[chapter_name]
    sc = by_id[cid]
    if sc.state_index('FlagCheck') is None:
        return
    seen_states = []
    for _ in range(max_scenes):
        s, log = flag_check(sc, flags, vars_, area_id)
        if s is None:
            break
        name = sc.states[s][0] if 0 <= s < len(sc.states) else '?'
        blocks = [e[1] for e in log if e[0] == 'block']
        trig = [e[1] for e in log if e[0] == 'trigger']
        cpai = [e[1] for e in log if e[0] == 'cpai']
        before = sorted(flags)
        # what the picked state itself does, then the scene scripts it hands to
        slog = []
        st_flags, st_vars = set(flags), dict(vars_)
        for part in ('start', 'run'):
            a = sc.states[s][1].get(part)
            if a is not None:
                try:
                    if run(a, st_flags, st_vars, slog, area_id=area_id) is not None:
                        break
                except Halt:
                    break
        ai = [e[1] for e in slog if e[0] == 'ai']
        fl, vs, names = {}, {}, []
        for x in ai:
            f2, v2, n2 = scene_writes(by_id, x, cid)
            for f, vals in f2.items():
                fl.setdefault(f, set()).update(vals)
            vs.update(v2)
            names += n2
        # the scene's other characters (Alex 'NV', researchers 'R0', soldiers ...) share its id 'sNNxNN_NNN'
        keys = {m.group(1) for n in names for m in [SCENE_ID.search(n)] if m}
        for other, oid in ids.items():
            m = SCENE_ID.search(other)
            if m and m.group(1) in keys and other not in names:
                f2, v2, n2 = scene_writes(by_id, oid, cid)
                for f, vals in f2.items():
                    fl.setdefault(f, set()).update(vals)
                names += n2
        new_on = set(e[1] for e in slog if e[0] == 'flag' and e[2]) | {f for f, v in fl.items() if v == {1}}
        new_on -= set(DEBUG_FLAGS)
        scene = {'chapter': chapter_name, 'state': name, 'block': blocks[-1] if blocks else '',
                 'trigger': trig[-1] if trig else '', 'cpai': cpai, 'scripts': names,
                 'flags_before': before, 'sets': sorted(new_on), 'vars_set': vs}
        yield scene
        if (name, tuple(before)) in seen_states:
            break
        seen_states.append((name, tuple(before)))
        grow = new_on - flags
        if not grow:
            # the scene's own flags were already on, or it only writes flags both ways: try those once
            grow = {f for f, v in fl.items() if 1 in v} - flags
            if not grow:
                break
        flags |= grow
        vars_.update(vs)


def area_ids():
    import save_checkpoint
    return save_checkpoint.area_ids()


def story(by_id, ids, packs):
    """Every scene of the story in order: replays each area's chapter script(s) with that area's id."""
    aid = area_ids()
    flags, vars_ = set(), {}
    out = []
    for area in AREAS:
        chs = sorted(n for n, pl in packs.items() if re.match(r'bhb_ai_s\d\d_HE$', n)
                     and any(p.startswith('area/%s/%s.pak' % (area, area)) for p in pl))
        for ch in chs:
            for sc in replay(by_id, ids, ch, flags, vars_, aid.get(area, -1)):
                sc['area'] = area
                out.append(sc)
    return out, flags, vars_


def area_flag_sets(by_id, ids, packs):
    """{area: flags that scripts in the area's own packs switch on (constant 1, never 0)}. Chapter control scripts
    and flags 2000+ (debug / save-code flags) are left out."""
    out = {}
    for area in AREAS:
        vals = {}
        for name, pl in packs.items():
            if re.match(r'bhb_ai_s\d\d_HE$', name) or not any(p.startswith('area/%s/' % area) for p in pl):
                continue
            sc = by_id.get(ids.get(name))
            if sc is None:
                continue
            for args in sc.const_calls(C_FLAG_SET):
                if len(args) == 2 and isinstance(args[0], int) and isinstance(args[1], int):
                    vals.setdefault(args[0], set()).add(1 if args[1] else 0)
        out[area] = {f for f, v in vals.items() if v == {1} and f not in DEBUG_FLAGS}
    return out


_sections = {}


def sections(area):
    """{section name ('area/hon_under_B'): (minx, maxx, minz, maxz, miny, maxy)} from every positioned event of each
    section."""
    if area in _sections:
        return _sections[area]
    folder = os.path.join(ROM, 'area', area)
    out = {}
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not f.endswith('.evd') or f[:-4] == area or not re.match(re.escape(area) + r'_[A-Z]+\.evd$', f):
            continue
        at = []
        for ev in evd_dump.read_evd(os.path.join(folder, f)):
            if evd_dump.get(ev, 'TYPE') not in ('EV_TYPE_CELL', 'EV_TYPE_PORTAL', 'EV_TYPE_OBJ'):
                continue
            x, y, z = (evd_dump.get(ev, 'POSITION_' + c) for c in 'XYZ')
            if isinstance(x, float) and isinstance(z, float):
                at.append((x, z, y if isinstance(y, float) else 0.0))
        if at:
            out['area/' + f[:-4]] = tuple(fn(c) for c in zip(*at) for fn in (min, max))
    _sections[area] = out
    return out


FLOOR_SLACK = 40.0         # lights and doors sit this far above / below the floor Derrick stands on
FLOOR_WEIGHT = 3           # the wrong floor is worse than the wrong room (fits the scene packs' section letters best)


def section_at(area, x, z, y=None):
    """The section whose events' bounds are closest to a point, smallest first. Give y too: areas stack floors, and
    from above alone hon_hon's roof (K) covers its 7F corridors."""
    best = None
    for name, (x0, x1, z0, z1, y0, y1) in sections(area).items():
        dx = max(x0 - x, 0, x - x1)
        dz = max(z0 - z, 0, z - z1)
        dy = max(y0 - y - FLOOR_SLACK, 0, y - y1 - FLOOR_SLACK) if y is not None else 0
        key = (math.hypot(dx, dz, FLOOR_WEIGHT * dy), (x1 - x0) * (z1 - z0))
        if best is None or key < best[0]:
            best = (key, name)
    return best[1] if best else 'area/%s_A' % area


def boxes(area):
    """{NAME_ID: (x, y, z, sx, sy, sz)} for every trigger box (EV_TYPE_AREAHIT) of an area."""
    folder = os.path.join(ROM, 'area', area)
    out = {}
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if f.endswith('.evd'):
            for ev in evd_dump.read_evd(os.path.join(folder, f)):
                if evd_dump.get(ev, 'TYPE') == 'EV_TYPE_AREAHIT':
                    v = [evd_dump.get(ev, k) for k in ('POSITION_X', 'POSITION_Y', 'POSITION_Z', 'SCALE_X',
                                                         'SCALE_Y', 'SCALE_Z')]
                    if all(isinstance(a, float) for a in v):
                        for key in (evd_dump.get(ev, 'NAME_ID'), evd_dump.get(ev, 'NAME')):
                            if key:
                                out.setdefault(key, tuple(v))
    return out


# Derrick's powers are one number, his power level (0..8, +0xE4 of his block). Scripts raise it (save_story.md 9):
# 1 s02d02_010_pow1, 2 s02d03_010_3tbt, 3 s03_HE Pow_Up, 4 / 5 s05c07_020 / _030, 6 s06a03_020_pow4, 8 s08a08_030;
# the axis rooms take it away (s09c04_020_room0) and give 8 back (the injection in room 3).
# What he has on entering each area:
AREA_LEVEL = {'opening': 0, 'hon_under': 0, 'bettou': 0, 'hon_hon': 2, 'plant': 3, 'labo1': 3, 'labo2': 3, 'shaft': 5,
              'kyodo1': 5, 'gesui': 6, 'tunnel2': 6, 'park': 6, 'hill': 6, 'silo': 6, 'future': 6, 'future2': 6,
              'park2': 8, 'hill2': 8, 'silo2': 8, 'axis': 8, 'park3': 8, 'ending': 8}
# Checkpoints after a step inside their area. '?' = the checkpoint's place in the story is a guess. None = the data
# does not say, so the input save's level stays.
CP_LEVEL = {'save_cp02b_%02d' % n: '1?' for n in (4, 5, 6, 8, 10, 11, 12)}       # flag 379 on, 389 off
CP_LEVEL.update({'save_cp03_%02d' % n: '3' for n in (13, 14, 15)})
CP_LEVEL.update({'save_cp05b_09': '3?', 'save_cp05b_10': '3?'})                  # before / in scene c07
CP_LEVEL.update({'save_cp05b_%02d' % n: '5' for n in (11, 12, 13, 14)})
CP_LEVEL.update({'save_cp06b_%02d' % n: '6' for n in (4, 5, 6)})                 # flags 1031 / 1034 on
CP_LEVEL.update({'save_cp09d_09': '0?',                                          # between axis rooms 2 and 3
                 'save_cpai09d_02': None})                                       # no script makes this save
# No script ever hands Derrick a gun: he picks them up or takes them from enemies, so what he holds is the player's
# choice and the input save's guns stay. Only where he cannot have any is it certain: up to the end of the tutorial
# (s02a02_100_tut3 empties his hands), and on entering the area after a script that strips him (s07d05_010 at the end
# of silo, s09c04_030 at the end of axis).
NO_WEAPONS = {'opening', 'hon_under', 'save_cp02a_02', 'save_cp02a_03', 'save_cp02a_04', 'save_cp02a_05', 'future',
              'park3'}
# The two saves Alex's own scripts make: {checkpoint: (her script, where its LoadFlgCheck puts her)}
ALEX_SCRIPTS = {
    'save_cpai03_01': ('bhb_ai_s03c03_010_grn_NV', (986.74, 560.58, -1486.26)),
    'save_cpai03_02': ('bhb_ai_s03d02_010_rng_NV', (708.86, 596.0, -1793.83)),
}
# In-scene saves where the saving script puts Derrick on a fixed spot just before it saves
CPAI_SPOTS = {'save_cpai09a_01': (2183.76, -1465.14, 784.52)}      # bhb_ai_s09a01_020_HE, NORMAL


def hero_script(area, ids, packs):
    """The AI script Derrick should run in an area: its chapter control script bhb_ai_sNN_HE (the lowest chapter
    in the area's own pack), else the area's earliest scene script ending in _HE (labo1, labo2, opening, ending).
    Derrick's saved block keeps this id at +0x2E; a script that is not in the new area's packs leaves him out."""
    mine = sorted(n for n, pl in packs.items() if n.endswith('_HE') and 'area/%s/%s.pak' % (area, area) in pl)
    chapter = [n for n in mine if re.match(r'bhb_ai_s\d\d_HE$', n)]
    own = [n for n in mine if len(packs[n]) == 1]      # scene scripts only this area carries (ending also has s09e01)
    return (chapter or own or mine or [''])[0]


def checkpoint_progress():
    """{checkpoint: entry} for all 192 checkpoints. See docs/formats/save_story.md for how each field is found."""
    import save_checkpoint
    by_id, ids, packs = load_scripts()
    scenes, _f, _v = story(by_id, ids, packs)
    per_area = area_flag_sets(by_id, ids, packs)
    rows = save_checkpoint.checkpoints()
    # flags on when each area starts: everything the earlier areas switch on, plus the replayed scenes' flags
    start, acc = {}, set()
    for area in AREAS:
        start[area] = set(acc)
        acc |= per_area[area]
        for sc in scenes:
            if sc['area'] == area:
                acc |= set(sc['flags_before']) | set(sc['sets'])
    out = {}
    lower = {}                   # (area, chapter) -> earliest scene index allowed (chapters run in story order)
    order = sorted(range(len(rows)), key=lambda i: (AREAS.index(rows[i][1]) if rows[i][1] in AREAS else 99,
                                                     rows[i][3], i))
    for i in order:
        name, area, place, chapter = rows[i]
        bx = boxes(area)
        e = {'index': i, 'area': area, 'chapter': chapter}
        box = bx.get('areahit_' + name[len('save_'):]) if name.startswith('save_') else None
        mine = [sc for sc in scenes if sc['area'] == area]
        lb = max([v for (a, c), v in lower.items() if a == area and c < chapter] or [0])
        pending = None
        if name.startswith('save_cpai'):
            pending = next((sc for sc in mine if name in sc['cpai']), None)
            if pending and pending['trigger'] in bx and box is None:
                box = bx[pending['trigger']]
        if box is None and name == area and mine:
            pending = mine[0]
            box = bx.get(pending['trigger'])
        if box is not None:
            x, y, z, sx, sy, sz = box
            e['position'] = [round(x, 2), round(y - sy + 1.5, 2), round(z, 2)]
            e['section'] = section_at(area, x, z, e['position'][1])
            if pending is None and mine:
                scored = sorted((math.hypot(bx[sc['trigger']][0] - x, bx[sc['trigger']][2] - z), k)
                                for k, sc in enumerate(mine) if sc['trigger'] in bx and k >= lb)
                if scored:
                    # a save box usually sits just after one scene and before the next: on a near tie take the later
                    near = [k for d, k in scored if d <= scored[0][0] * 1.25]
                    last = mine[max(near)]['trigger']
                    pending = mine[min(k for k in near if mine[k]['trigger'] == last)]
        if pending is not None:
            k = mine.index(pending)
            lower[(area, chapter)] = max(lower.get((area, chapter), 0), k)
            block = next((sc['block'] for sc in reversed(mine[:k + 1]) if sc['block']), '')
            e.update(method='scene', scene=pending['state'], block=block,
                     flags=sorted(set(start[area]) | set(pending['flags_before'])))
        else:
            e.update(method='area', flags=sorted(start[area]))
        hero = pending['chapter'] if pending is not None else hero_script(area, ids, packs)
        lab = LAB_SCENES.get(name) or ({'labo1': 'a01', 'labo2': 'c02'}.get(name) if name == area else None)
        if lab:
            hero = 'bhb_ai_s05%s_010_HE' % lab.rstrip('?')
            sets = [a for a in by_id[ids[hero]].const_calls(759) if a and a[0] == LAB_SCENE_VAR]
            if sets and isinstance(sets[0][1], int):
                e['vars'] = {str(LAB_SCENE_VAR): sets[0][1]}
            if lab.endswith('?'):
                e['guess'] = 'lab scene'
        if name in CH8_SCENES:
            script, pick = CH8_SCENES[name]
            if script:
                hero = script.rstrip('?')
            if script.endswith('?'):
                e['guess'] = 'chapter 8 scene'
            e['flags'] = sorted(set(e['flags']) | set(pick))
        if name in CH3_SCENES:
            e['block'], _adds, script, at = CH3_SCENES[name]
            on = set()
            for cp, row in CH3_SCENES.items():           # in story order: a minus switches a flag off again
                on = (on | {f for f in row[1] if f > 0}) - {-f for f in row[1] if f < 0}
                if cp == name:
                    break
            e['flags'] = sorted(set(e['flags']) | on)
            if at:
                if isinstance(at, str):
                    x, y, z, _sx, sy, _sz = bx[at]
                    at = (x, y - sy + 1.5, z)
                e['position'] = [round(v, 2) for v in at]
                e['section'] = 'area/hon_hon_' + e['block'][len(_CH3)]       # the scene's own section: H, I
            if script.rstrip('?'):
                hero = script.rstrip('?')
            if script.endswith('?'):
                e['guess'] = 'chapter 3 scene'
        if name in SCENE_SCRIPTS:
            hero = SCENE_SCRIPTS[name].rstrip('?')
            if SCENE_SCRIPTS[name].endswith('?'):
                e['guess'] = 'scene'
        e.update(hero_ai=ids.get(hero, 0), hero_ai_name=hero)
        if name in CPAI_SPOTS:
            x, y, z = CPAI_SPOTS[name]
            e.update(position=[x, y, z], section=section_at(area, x, z, y))
        level = CP_LEVEL.get(name, str(AREA_LEVEL[area]))
        if level is not None:
            e['level'] = int(level.rstrip('?'))
            if level.endswith('?'):
                e['level_guess'] = True
        if name in NO_WEAPONS:
            e['weapons'] = 'none'
        if name in ALEX_SCRIPTS:
            script, at = ALEX_SCRIPTS[name]
            e.update(alex_ai=ids[script], alex_ai_name=script, alex_position=list(at))
        out[name] = e
    out = dict(sorted(out.items(), key=lambda kv: kv[1]['index']))
    return out

# hand-offs the game itself makes on the way out of an area (the opening's last scene passes chapter 2's script on)
AREA_EXIT_HANDOFFS = {('bhb_ai_s01a01_010_HE', 'bhb_ai_s02_HE')}


def check_scripts(data=None):
    """Checkpoints whose Derrick script would leave him out: the script is not in the area's pack, or it is not a
    flag-driven picker (no Global_IsOn) and hands on a script the pack lacks (docs/formats/save_story.md 8)."""
    by_id, ids, packs = load_scripts()
    nm = {v: k for k, v in ids.items()}
    bad = []
    for name, e in (data or checkpoint_progress()).items():
        pak, hero = 'area/%s/%s.pak' % (e['area'], e['area']), e['hero_ai_name']
        if 'alex_ai' in e and pak not in packs.get(e['alex_ai_name'], []):
            bad.append((name, e['alex_ai_name'] + ' (Alex)'))
        if pak not in packs.get(hero, []):
            bad.append((name, hero))
            continue
        sc = by_id[ids[hero]]
        if not any(True for _ in sc.const_calls(770)):
            bad += [(name, nm.get(a[0])) for a in sc.const_calls(678) if a and pak not in packs.get(nm.get(a[0]), [])
                    and (hero, nm.get(a[0])) not in AREA_EXIT_HANDOFFS]
    return bad


def main():
    by_id, ids, packs = load_scripts()
    if '--check' in sys.argv:
        data = checkpoint_progress()
        bad = check_scripts(data)
        for name, script in bad:
            print('%s: would get %s, which this area does not carry' % (name, script))
        print('%d checkpoints checked, %d problems' % (len(data), len(bad)))
        return 1 if bad else 0
    if '--json' in sys.argv:
        dst = sys.argv[sys.argv.index('--json') + 1]
        data = checkpoint_progress()
        about = ('Story flags a save must hold for each checkpoint; made by tools/story_flags.py. '
                 'See docs/formats/save_story.md.')
        nl = chr(10)
        with open(dst, 'w', newline=nl) as f:     # one checkpoint per line
            f.write('{"about": %s,%s "checkpoints": {%s' % (json.dumps(about), nl, nl))
            f.write((',' + nl).join('  %s: %s' % (json.dumps(k), json.dumps(v)) for k, v in data.items()))
            f.write(nl + ' }' + nl + '}' + nl)
        print('wrote %s (%d checkpoints)' % (dst, len(data)))
        return 0
    scenes, flags, vars_ = story(by_id, ids, packs)
    for sc in scenes:
        print('%-9s %-14s %-22s block=%-44s trig=%-36s sets=%s%s' % (
            sc['area'], sc['chapter'][7:], sc['state'], sc['block'], sc['trigger'], sc['sets'],
            ' cpai=%s' % sc['cpai'] if sc['cpai'] else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
