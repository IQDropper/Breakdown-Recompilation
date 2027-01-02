"""cutscene_dump.py - print the timeline of one of Breakdown's engine-drawn story scenes (P4.8).

Format notes: docs/formats/cutscenes.md. In short: a scene has no timeline file. Each character has a "director"
script (bhb_ai_sNNxNN_NNN_*) that steps through states; a state puts the character on a small clip script
(bhb_mo_sNNxNNNNN_*), and the clip script starts one body / hands / face / camera animation, one voice line and one
caption together. This tool follows the scripts without running the game and prints that as text.

Usage:
  python tools/cutscene_dump.py s02d02_010                 timeline of one scene
  python tools/cutscene_dump.py s02d02                     every step of s02d02 that has a script
  python tools/cutscene_dump.py s02d02_010 --script HE     only the directors whose name contains this text
  python tools/cutscene_dump.py s02d02_010 --all           also flags, object switches and other bookkeeping
  python tools/cutscene_dump.py s02d02_010 --lang g        captions in another language (e b f g i s)
  python tools/cutscene_dump.py --list                     every scene, one line each
  python tools/cutscene_dump.py --count                    how many scenes are found / read fully, and what is missing

Game files: BREAKDOWN_GAME_FILES, or --game <folder holding romdata>. Times are at 60 frames a second. They are worked
out from the scripts, not measured: a step that waits for something outside the script (a trigger box, another
character, a fight) has no fixed length and prints as WAITS.
"""
import collections
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if '--game' in sys.argv:
    os.environ['BREAKDOWN_GAME_FILES'] = sys.argv[sys.argv.index('--game') + 1]
import aas2_dis as A  # noqa: E402
import bdpk  # noqa: E402
import caption_dump  # noqa: E402  (also teaches bdpk about captions, kind 5)
import evd_dump  # noqa: E402
import story_flags as S  # noqa: E402

FPS = 60.0
C_STATE_CHANGE, C_SUB_CALL, C_SETMOT, C_SETMOT_NOW = 19, 24, 456, 1003
C_PLAYSET, C_PLAYSET_B, C_PLAYSET_EX, C_PLAYSET_C = 878, 879, 950, 951
C_FACEHANDS, C_CAPTION_STOP = 209, 1128
C_TIME, C_TIME_PASSED, C_IDLE, C_CAM_MODE, C_SCRIPT_END = 23, 755, 454, 1038, 455
NORMAL_MOVES = ('bhb_mo_hero', 'bhb_mo_navi')        # the shared play scripts a character goes back to

# what each command does to the scene: command -> (tag, text with {0}, {1}... = arguments)
SHOW = {
    668: ('CONTROL', None), 727: ('CONTROL', None), 1719: ('CONTROL', 'life lock {1} on {0}'),
    925: ('SCREEN', 'fade in over {0} frames'), 926: ('SCREEN', 'fade out over {0} frames to colour {1} {2} {3}'),
    1517: ('SCREEN', 'fade out (mode 1) over {0} frames'),
    1518: ('SCREEN', 'fade out over {0} frames to colour {1} {2} {3}'),
    1254: ('SCREEN', 'play movie file {0}.xmv'), 746: ('SCREEN', 'game state: next scene {0}'),
    584: ('CAMERA', None), 78: ('CAMERA', None), 918: ('CAMERA', 'set Derrick\'s look limits ({0} {1} {2} {3} ...)'),
    624: ('OBJECT', None), 464: ('OBJECT', None), 648: ('OBJECT', None), 850: ('OBJECT', None),
    936: ('SOUND', 'stream {0} at this character'), 932: ('SOUND', 'stream {0}'), 628: ('SOUND', 'stream {0}'),
    631: ('SOUND', 'stream {0} at this character'), 940: ('SOUND', 'stream {3} at a point'),
    18: ('SOUND', 'sound effect bank {0} tone {1}'), 630: ('SOUND', 'sound effect bank {0} tone {1} at this character'),
    1511: ('SOUND', 'fade sound {0} over {1} frames'), 1770: ('SOUND', 'master volume down over {0} frames'),
    1771: ('SOUND', 'master volume up over {0} frames'),
    532: ('LINE', None), 543: ('LINE', 'choice captions {0} / {1}'),
    949: ('PAD', 'rumble pattern {0}'), 1209: ('PAD', 'rumble {0} on Derrick\'s pad'),
    678: ('SCRIPT', 'this character goes on with {0}'), 747: ('SCRIPT', '{0} goes on with {1}'),
    866: ('PACK', 'load {0}'), 867: ('PACK', 'load {0} in the background'),
    749: ('MOVE', 'remove character {0}'), 987: ('HELP', 'show help message {0}'),
}
MORE = {769: ('FLAG', 'story flag {0} = {1}'), 759: ('FLAG', 'story number {0} = {1}'),
        32: ('VAR', 'character number {0} = {1}'), 26: ('VAR', 'script number {0} = {1}'),
        1029: ('PAD', 'stop rumble {0}'), 988: ('HELP', 'hide help message {0}')}
OBJ_MODES = {2: 'on', 3: 'off', 4: 'off'}
PEOPLE = {'HE': 'Derrick', 'NV': 'Alex', 'hero': 'Derrick', 'navi': 'Alex', 'burns': 'Burns', 'army': 'soldier',
          'researcher': 'researcher', 'reseacher': 'researcher', 'mclone': 'clone', 'BN': 'Burns'}


# ---------------------------------------------------------------- following a script

# The comparison built-ins as the handlers really do them (table 0x24D580: 7 = setg at 0xAA6F0, 8 = setge, 9 = setl,
# 10 = setle; 40-43 the same for floats at 0xAACD0..). aas2_dis.py has less / greater the other way round.
COMPARE = {7: 'gt', 8: 'ge', 9: 'lt', 10: 'le', 40: 'fgt', 41: 'fge', 42: 'flt', 43: 'fle'}

def const(v):
    return isinstance(v, (int, float))


def neg(c):
    for a, b in (('==', '!='), ('<=', '>'), ('>=', '<')):
        for x, y in ((a, b), (b, a)):
            if c.count(' %s ' % x) == 1 and '&&' not in c and '||' not in c:
                return c.replace(' %s ' % x, ' %s ' % y)
    return 'not %s' % c


def text(v):
    if v is None:
        return '?'
    if isinstance(v, tuple):
        return v[2] if v[0] == 'any' else v[1] if v[0] in ('x', 'str') else '&%s' % v[1]
    return '%g' % v if isinstance(v, float) else str(v)


def strip(s):
    """Drop one pair of brackets that encloses the whole text."""
    if not (s.startswith('(') and s.endswith(')')):
        return s
    depth = 0
    for k, c in enumerate(s):
        depth += (c == '(') - (c == ')')
        if depth == 0:
            return s[1:-1] if k == len(s) - 1 else s
    return s


def values(v):
    """Every value a variable can hold where two paths meet."""
    return v[1] if isinstance(v, tuple) and v[0] == 'any' else (v,)


def trace(aas2):
    """Follow one program along every path: [(command, [arguments], (conditions...))] in file order.
    Conditions are the tests that must hold to reach the call; branches on constants are decided here, so code the
    generated clip scripts can never reach is left out."""
    code = aas2.find('CODE') if aas2 else None
    if code is None:
        return []
    ftbl, ctbl = aas2.find('FTBL'), aas2.find('CTBL')
    fl = struct.unpack('<%df' % (len(ftbl.data) // 4), ftbl.data[:len(ftbl.data) // 4 * 4]) if ftbl else ()
    ins = A.decode(code.data)
    edges = {}                       # branch target -> [(conditions, variables, I0)]
    out, st = [], []
    here = ((), {}, None)            # None = not reachable
    i1 = None

    def join(pc, flow):
        ways = edges.pop(pc, [])
        if flow is not None:
            ways = ways + [flow]
        if not ways:
            return None
        g = ways[0][0]
        for w in ways[1:]:
            k = 0
            while k < min(len(g), len(w[0])) and g[k] == w[0][k]:
                k += 1
            g = g[:k]
        vs = {}
        for k in ways[0][1]:
            if all(k in w[1] for w in ways):
                seen = list(dict.fromkeys(x for w in ways for x in values(w[1][k])))
                vs[k] = seen[0] if len(seen) == 1 else ('any', tuple(seen), k) if all(map(const, seen)) else ('x', k)
        r = ways[-1][2]
        if len(ways) > 1 and not all(w[2] == r for w in ways) and not (
                isinstance(r, tuple) and ('||' in text(r) or '&&' in text(r))):
            r = None
        return g, vs, r

    for pc, name, arg, ln in ins:
        if pc in edges or here is None:
            here = join(pc, here)
            if here is None:
                continue
        g, vs, r = here
        v = None
        if name in ('PSHIN', 'PSHINC', 'PSHINS'):
            v = arg
        elif name in ('PSHIN0', 'PSHIN1'):
            v = int(name[-1])
        elif name in ('PSHFN', 'PSHFNC'):
            v = fl[arg] if 0 <= arg < len(fl) else None
        elif name in ('PSHFN0', 'PSHFNP1', 'PSHFNM1'):
            v = {'0': 0.0, 'P1': 1.0, 'M1': -1.0}[name[5:]]
        elif name in ('PSHS', 'PSHSC'):
            s = A.cstr(ctbl.data if ctbl else None, arg)
            v = ('str', s) if s is not None else None
        elif name in ('PSHID', 'PSHIDC'):
            v = ('var', arg)
        elif name in ('PSHI0', 'PSHF0'):
            v = r
        elif name in ('PSHI', 'PSHF') or re.match(r'PSH[IF][1-7]$', name):
            k = '%s%s' % (name[3], arg if arg is not None else name[4:])
            v = vs.get(k, ('x', k))
        if name.startswith('PSH') and name != 'PSHCIN':
            st.append(v)
            if name not in ('PSHID', 'PSHIDC', 'PSHS', 'PSHSC'):
                r = v
        elif name == 'POP':
            del st[len(st) - max(arg, 0):]
        elif name.startswith('POP'):
            del st[len(st) - int(name[3:]):]
        elif name == 'CAL' and arg >= A.NATIVE_BASE:
            n = arg - A.NATIVE_BASE
            k = len(A.ARGTYPES.get(n, '')) or len(A.arg_names(n))
            a = ([None] * (k - len(st)) + st[len(st) - k:]) if k else []
            out.append((n, a, g))
            r = ('x', '%s(%s)' % (A.short_name(n), ', '.join(text(x) for x in a)))
        elif name == 'CAL':
            op = COMPARE.get(arg) or A.CAL_OPS.get(arg, '')
            a, b = (st[-2] if len(st) > 1 else None), (st[-1] if st else None)
            if op in A.BINOPS:
                sym = A.BINOPS[op]
                r = None
                if const(a) and const(b):
                    try:
                        r = eval('a %s b' % {'&&': 'and', '||': 'or'}.get(sym, sym), {}, {'a': a, 'b': b})
                        r = int(r) if isinstance(r, bool) or isinstance(a, int) and isinstance(b, int) else r
                    except (ArithmeticError, TypeError, SyntaxError):
                        r = None
                if r is None:
                    r = ('x', '(%s %s %s)' % (text(a), sym, text(b)))
            elif op in ('neg', 'fneg'):
                r = -b if const(b) else ('x', '-%s' % text(b))
            elif op in ('itof', 'ftoi'):
                r = (float if op == 'itof' else int)(b) if const(b) else b
            elif op in ('set', 'fset'):
                r = b
                if isinstance(a, tuple) and a[0] == 'var':
                    vs = dict(vs, **{('F' if op == 'fset' else 'I') + str(a[1]): b})
            elif op in ('lnot', 'flnot'):
                r = int(not b) if const(b) else ('x', '(%s == 0)' % text(b))
            else:
                if isinstance(b, tuple) and b[0] == 'var':          # ++ and --: the value is no longer known
                    vs = {k: x for k, x in vs.items() if k[1:] != str(b[1])}
                r = None
        elif name == 'MV_I1_I0':
            i1 = r
        elif name.startswith('CMP_I1'):
            r = (i1 - arg) if const(i1) else ('x', '(%s != %s)' % (text(i1), arg))
        here = (g, vs, r)
        if name in A.REL_JUMPS or name in A.ABS_JUMPS:
            to = arg if name in A.ABS_JUMPS else pc + ln + arg
            if name in ('BRA', 'BRAC', 'JMP', 'JMPC', 'JMPS'):
                if to > pc:
                    edges.setdefault(to, []).append(here)
                here = None
                continue
            on_zero = name in ('BRZ', 'BRZC', 'JPZ', 'JPZC', 'JPZS')
            if const(r):
                if bool(r) != on_zero:
                    if to > pc:
                        edges.setdefault(to, []).append(here)
                    here = None
            else:
                c = strip(text(r))
                yes, no = g + (c,), g + (neg(c),)
                if to > pc:
                    edges.setdefault(to, []).append((no if on_zero else yes, vs, r))
                here = (yes if on_zero else no, vs, r)
        elif name == 'END':
            here = None
    return out


# ---------------------------------------------------------------- the game's data

class Game:
    def __init__(self, lang='e'):
        self.scripts, self.ids, self.packs, self.anims, self.caps = {}, {}, {}, {}, {}
        self.raw = {}
        for r, _, fs in sorted(os.walk(S.ROM)):
            for f in sorted(fs):
                if not f.endswith('.pak'):
                    continue
                p = os.path.join(r, f)
                with open(p, 'rb') as h:
                    for k, i, sz, off, name in bdpk.entries(p):
                        if k == 0 and i not in self.anims:
                            h.seek(off)
                            self.anims[i] = (name, struct.unpack('<H', h.read(6)[4:6])[0], p, off, sz)
                        elif k == 3:
                            self.packs.setdefault(i, []).append(os.path.relpath(p, S.ROM).replace('\\', '/'))
                            if i not in self.ids.values():
                                h.seek(off)
                                self.raw[i] = (name, h.read(sz))
                                self.ids.setdefault(name, i)
                        elif k == 5 and name.endswith('_' + lang) and name.startswith('cap_s'):
                            h.seek(off)
                            for cid, _, pages in caption_dump.read_cap(h.read(sz))[1]:
                                self.caps.setdefault(cid, {})[name.split('_')[1]] = pages
        self.names = {i: n for i, (n, _) in self.raw.items()}
        self.clips, self.events_, self.traced = {}, None, {}

    def script(self, i):
        if i not in self.scripts:
            self.scripts[i] = S.Script(*self.raw[i])
        return self.scripts[i]

    def calls(self, i, kind, n, part):
        """trace() of one block, remembered; kind = 'states' or 'subs'."""
        k = (i, kind, n, part)
        if k not in self.traced:
            lst = getattr(self.script(i), kind)
            a = lst[n][1].get(part) if 0 <= n < len(lst) else None
            self.traced[k] = trace(a)
        return self.traced[k]

    def caption(self, cid, chapter):
        by = self.caps.get(cid)
        return by.get(chapter) or next(iter(by.values())) if by else None

    def secs(self, anim):
        return self.anims[anim][1] / FPS if anim in self.anims else None

    def camera_start(self, anim):
        """First key of a camera clip: position, turn (degrees), view angle (degrees)."""
        import anim_dump
        name, _, p, off, sz = self.anims[anim]
        with open(p, 'rb') as h:
            h.seek(off)
            a = anim_dump.Anim(h.read(sz), name, anim)
        if len(a.tracks) != 3:
            return None
        pos, rot, fov = a.value(0, 0), a.value(0, 1), a.value(0, 2)
        return pos, [x * 180.0 / 32768 for x in rot], fov[0] * 57.29578

    def level(self):
        """Level events: {event name: fields} for streams and {AI script id: [(name, fields)]} for characters."""
        if self.events_ is None:
            ev, who = {}, {}
            for r, _, fs in sorted(os.walk(os.path.join(S.ROM, 'area'))):
                for f in sorted(fs):
                    if f.endswith('.evd'):
                        for e in evd_dump.read_evd(os.path.join(r, f)):
                            d = {n: v for n, _, v in e}
                            if d.get('TYPE') in ('EV_TYPE_STREAM', 'EV_TYPE_SOUND'):
                                ev.setdefault(d.get('NAME'), d)
                            elif d.get('TYPE') == 'EV_TYPE_CHAR_CREATE':
                                who.setdefault(d.get('AI_SCRIPT'), []).append(d)
            self.events_ = ev, who
        return self.events_


class Clip:
    """What one clip script starts: the arguments of its motion-set call(s)."""

    def __init__(self, game, i):
        self.name = game.names[i]
        self.sets, self.ends, self.problems, self.extra = [], False, [], []
        self.hit, older, stops = set(), [], False
        s = game.script(i)
        for n in range(len(s.states)):
            for part in ('start', 'run'):
                for cmd, a, g in game.calls(i, 'states', n, part):
                    if cmd in (C_PLAYSET, C_PLAYSET_B, C_PLAYSET_EX, C_PLAYSET_C):
                        look, cam = (a[0], a[1]) if cmd in (C_PLAYSET_EX, C_PLAYSET_C) else (-1, -1)
                        a = a[2:] if cmd in (C_PLAYSET_EX, C_PLAYSET_C) else a
                        d = dict(zip(('face', 'handL', 'handR', 'body', 'caption'), a), look=look, camera=cam)
                        if cmd in (C_PLAYSET, C_PLAYSET_EX):
                            d.update(voice=a[5][1] if isinstance(a[5], tuple) and a[5][0] == 'str' else a[5], sync=a[6])
                        else:
                            d.update(voice=None, bank=a[5], tone=a[6], sync=a[7])
                        if isinstance(d['body'], tuple) and d['body'][0] == 'any':
                            # a few fixed animations to pick from: in every clip script these are the hit and death ones
                            self.hit.update(x for x in d['body'][1] if x >= 0)
                            continue
                        if d not in self.sets:
                            self.sets.append(d)
                    elif cmd == C_FACEHANDS and part == 'start' and n == 0:      # older way: animations only
                        older.append(dict(zip(('face', 'handL', 'handR', 'body'), a), caption=-1, look=-1, camera=-1,
                                          voice=None, sync=0))
                    elif cmd == C_CAPTION_STOP:
                        stops = True
                    elif cmd == C_SCRIPT_END and part == 'run' and n == 0:
                        self.ends = True          # 455 stops this script; the director then sees AI_CharIdle() == 1
                    elif cmd in SHOW and SHOW[cmd][0] in ('SOUND', 'LINE', 'PAD', 'SCREEN') and \
                            not any('Hit_' in x for x in g) and n == 0:
                        self.extra.append((cmd, a, g))
        if not self.sets:
            self.sets = older
        for d in self.sets:
            for k in ('camera', 'face', 'handL', 'handR', 'body', 'caption', 'sync'):
                if not isinstance(d.get(k), int):
                    self.problems.append('%s chosen while playing' % k)
                elif d[k] >= 0 and k not in ('caption', 'sync') and d[k] not in game.anims:
                    self.problems.append('animation %d not in any pack' % d[k])
            if isinstance(d.get('caption'), int) and d['caption'] >= 0 and d['caption'] not in game.caps:
                self.problems.append('caption %d has no text' % d['caption'])
        if not self.sets and not stops:
            self.problems.append('no motion set in the clip script')

    def secs(self, game):
        """Length: the script waits for the body clip (layer 0), the camera clip and the face clip (0x60010)."""
        t = [game.secs(d[k]) for d in self.sets[:1] for k in ('camera', 'body', 'face')
             if isinstance(d.get(k), int) and d[k] >= 0]
        return max((x for x in t if x), default=None)


# ---------------------------------------------------------------- scenes

def scene_id(name):
    m = re.match(r'bhb_(?:mo|ai)_(s\d\d[a-z]\d\d)_?(\d\d\d)?', name)
    return m and m[1] + ('_' + m[2] if m[2] else '')


def scenes(game):
    """{scene: {'ai': [ids], 'mo': [ids]}}"""
    out = {}
    for i, n in sorted(game.names.items()):
        s = scene_id(n)
        if s:
            out.setdefault(s, {'ai': [], 'mo': []})['mo' if n.startswith('bhb_mo') else 'ai'].append(i)
    return out


def block(game, i, kind, n, part, depth=0):
    """Calls of a block with its subroutine calls unfolded."""
    for cmd, a, g in game.calls(i, kind, n, part):
        if cmd == C_SUB_CALL and a and isinstance(a[0], int) and depth < 4:
            for c2, a2, g2 in block(game, i, 'subs', a[0], 'sub', depth + 1):
                yield c2, a2, g + g2
        else:
            yield cmd, a, g


def starts(game, i):
    """[(state number, clip script id or None when chosen while playing)] for one director."""
    out = []
    for n in range(len(game.script(i).states)):
        for part in ('start', 'run', 'stop'):
            for cmd, a, _ in block(game, i, 'states', n, part):
                if cmd in (C_SETMOT, C_SETMOT_NOW):
                    v = a[0]
                    if not isinstance(v, int) and text(v).startswith('Data_Get'):
                        ids = table_ids(game, i)
                        out += [(n, x) for x in ids] or [(n, None)]
                    elif isinstance(v, int):
                        out.append((n, v))
                    elif not re.match(r'AI_(MotScriptOf|CharMotScript)', text(v)):
                        out.append((n, None))
    return out


def table_ids(game, i):
    """Clip scripts named in a director's own data tables."""
    out = []
    for c in game.script(i).root.kids:
        if c.tag == 'DATA':
            r = A.data_values(c.find('PROG'))
            if r and r[0] == 0:
                out += [x for x in r[2] if game.names.get(x, '').startswith('bhb_mo_s') and scene_id(game.names[x])]
    return sorted(set(out))


def clip(game, i):
    if i not in game.clips:
        game.clips[i] = Clip(game, i)
    return game.clips[i]


def director_ids(game, sc, all_scenes, users):
    """A scene's own directors, or, for a step that has only clips, the directors elsewhere that start them."""
    own = all_scenes[sc]['ai']
    other = sorted({u for m in all_scenes[sc]['mo'] for u in users.get(m, ()) if u not in own})
    return own, other


def clip_users(game, all_scenes, only=None):
    """{clip script: {directors that start it}}"""
    users = {}
    for i, n in game.names.items():
        if n.startswith('bhb_ai_s') and (only is None or n[7:10] in only):
            for _, m in starts(game, i):
                if m is not None:
                    users.setdefault(m, set()).add(i)
    for i, evs in game.level()[1].items():         # characters the level already spawns on a clip
        for e in evs:
            users.setdefault(e.get('MOT_SCRIPT'), set()).add(i)
    return users


# ---------------------------------------------------------------- printing

def who(name):
    tail = name.rsplit('_', 1)[-1]
    return PEOPLE.get(tail, PEOPLE.get(re.sub(r'\d+$', '', tail), ''))


def mmss(t):
    return '%6.2fs' % t


PLAIN = [(r'AI_CharIdle\(\) (?:!= 0|== 1)', 'the clip has ended'), (r'AI_CharIdle\(\) == 0', 'the clip is running'),
         (r'Event_GetMode\((\w*areahit\w*)\) == 2', r'Derrick is in box \1'),
         (r'Event_GetMode\((\w*areahit\w*)\) != 2', r'Derrick is not in box \1'),
         (r'Global_IsOn\((\d+)\) (?:== 1|!= 0)', r'flag \1 is on'),
         (r'Global_IsOn\((\d+)\) (?:== 0|!= 1)', r'flag \1 is off'),
         (r'Global_Get\((\d+)\)', r'number \1'), (r'Char_FindByName\(([^()]*)\)', r'\1')]


def conds(g):
    s = ' and '.join(strip(x) for x in g)
    for a, b in PLAIN:
        s = re.sub(a, b, s)
    s = re.sub(r'State_Time\(\) (>=?|<=?) ([\d.]+)', lambda m: '%s %.2fs into the step' % (
        'past' if m[1][0] == '>' else 'up to', float(m[2]) / FPS), s)
    return re.sub(r'State_TimePassed\(([\d.]+)\)(?: != 0| == 1)?', lambda m: '%.2fs into the step' % (float(m[1]) / FPS), s)


def caption_lines(game, cid, chapter):
    pages = game.caption(cid, chapter)
    if not pages:
        return ['LINE     caption %d: no text in the caption files' % cid]
    out, t = [], 0.0
    for txt, secs, delay in pages:
        t += delay
        out.append('LINE     caption %d at +%.2fs for %.2fs: "%s"' % (cid, t, secs, txt.replace('\n', ' / ')))
        t += secs
    return out


def clip_lines(game, i, chapter):
    """What a clip script starts, as text lines."""
    c = clip(game, i)
    out = []
    for k, d in enumerate(c.sets):
        if len(c.sets) > 1:
            out.append('--       choice %d of %d in this clip script' % (k + 1, len(c.sets)))
        if isinstance(d['camera'], int) and d['camera'] >= 0 and d['camera'] in game.anims:
            s = game.camera_start(d['camera'])
            out.append('CAMERA   %s, %.2fs (look mode %s)%s' % (
                game.anims[d['camera']][0], game.secs(d['camera']), text(d['look']),
                '; starts at (%.0f, %.0f, %.0f), view %.0f deg' % (*s[0], s[2]) if s else ''))
        for k2, nm in (('body', 'body'), ('handL', 'left hand'), ('handR', 'right hand'), ('face', 'face')):
            v = d[k2]
            if isinstance(v, int) and v >= 0:
                a = game.anims.get(v)
                out.append('MOVE     %s: %s' % (nm, '%s, %.2fs' % (a[0], a[1] / FPS) if a else 'animation %d missing' % v))
            elif not isinstance(v, int):
                out.append('MOVE     %s: chosen while playing (%s)' % (nm, text(v)))
        if d.get('voice'):
            out.append('VOICE    stream %s' % text(d['voice']))
        elif isinstance(d.get('bank'), int) and d['bank'] >= 0:
            out.append('VOICE    sound bank %s tone %s' % (d['bank'], text(d['tone'])))
        if isinstance(d['caption'], int) and d['caption'] >= 0:
            out += caption_lines(game, d['caption'], chapter)
        if d.get('sync') not in (0, None):
            out.append('SYNC     starts together with every character in group %s' % text(d['sync']))
    if c.hit:
        out.append('NOTE     if hit meanwhile: a hit or death animation instead (%d to pick from)' % len(c.hit))
    for cmd, a, g in c.extra:
        x = show(game, cmd, a, chapter, False)
        out += [y + (('   [when %s]' % conds(g)) if g else '') for y in x]
    return out


def show(game, cmd, a, chapter, more):
    """Text lines for one command, [] when it is bookkeeping."""
    if cmd == 668:
        return ['CONTROL  pad TAKEN from Derrick' if a[0] else 'CONTROL  pad GIVEN BACK to Derrick']
    if cmd == 727:
        return ['CONTROL  life lock %s' % {0: 'off', 1: 'on (cannot be hurt)', 2: 'partly on'}.get(a[0], text(a[0]))]
    if cmd in (584, 78):
        nm = game.anims.get(a[0], (None,))[0] if isinstance(a[0], int) else text(a[0])
        return ['CAMERA   ' + (nm if nm else 'clip off')]
    if cmd == 532:
        return caption_lines(game, a[0], chapter) if isinstance(a[0], int) else ['LINE     caption %s' % text(a[0])]
    if cmd in (624, 464, 648, 850):
        name = text(a[0])
        e = game.level()[0].get(name)
        if e is None and not more:
            return []
        on = OBJ_MODES.get(a[1], 'mode %s' % text(a[1]))
        if e is None:
            return ['OBJECT   %s -> mode %s' % (name, text(a[1]))]
        out = ['SOUND    level sound %s %s' % (name, on)]
        cid = e.get('SOUND_CAPTION', -1)
        if on == 'on' and isinstance(cid, int) and 0 <= cid < 0x8000:
            out += caption_lines(game, cid, chapter)
        return out
    tag, fmt = SHOW.get(cmd) or (MORE.get(cmd) if more else None) or (None, None)
    if not fmt:
        return []
    v = [text(x) for x in a]
    for k in range(len(a)):
        if cmd in (678, 747) and k == (0 if cmd == 678 else 1) and isinstance(a[k], int):
            v[k] = game.names.get(a[k], v[k])
    return ['%-8s %s' % (tag, fmt.format(*v))]


def order(game, i):
    """State numbers in the order a run-through reaches them (first exit first), then the rest."""
    s = game.script(i)
    nxt = {n: [a[0] for part in ('start', 'run') for cmd, a, _ in block(game, i, 'states', n, part)
               if cmd == C_STATE_CHANGE and isinstance(a[0], int) and a[0] != n] for n in range(len(s.states))}
    seen, todo = [], [0]
    while todo:
        n = todo.pop(0)
        if n in seen or not 0 <= n < len(s.states):
            continue
        seen.append(n)
        todo = nxt[n] + todo
    return seen, [n for n in range(len(s.states)) if n not in seen]


def limit(c):
    """Seconds named by a 'State_Time() > N' test, else None."""
    m = re.search(r'State_Time\(\) >=? ([\d.]+)|State_TimePassed\(([\d.]+)\)', c)
    return float(next(x for x in m.groups() if x)) / FPS if m else None


def timeline(game, i, chapter, more, out, only=None):
    """One director's steps. only = clip scripts of the scene: for a director shared by many scenes, print just the
    steps that start one of these, and the step after each."""
    s = game.script(i)
    name = s.name
    spawn = game.level()[1].get(i, [])
    out.append('')
    out.append('== %s %s' % (name, '(%s)' % who(name) if who(name) else ''))
    for e in spawn[:3]:
        out.append('   spawned by the level as %s at (%.0f, %.0f, %.0f)' % (
            e.get('NAME_ID'), e.get('POSITION_X', 0), e.get('POSITION_Y', 0), e.get('POSITION_Z', 0)))
    for v in dict.fromkeys(e.get('MOT_SCRIPT') for e in spawn):
        if scene_id(game.names.get(v, '')) and (only is None or v in only):
            out.append('   spawned already on the clip %s' % game.names[v])
            out += ['               ' + x for x in clip_lines(game, v, chapter)]
    t, exact = 0.0, True
    hero = name.endswith('_HE')
    first, rest = order(game, i)
    keep = None
    if only is not None:
        out.append('   (shared by several scenes: only the steps of this one; their times count from the last WAITS)')
        keep = set()
        for n in first + rest:
            b = [(cmd, a) for part in ('start', 'run') for cmd, a, _ in block(game, i, 'states', n, part)]
            if any(cmd in (C_SETMOT, C_SETMOT_NOW) and isinstance(a[0], int) and a[0] in only for cmd, a in b):
                keep |= {n} | {a[0] for cmd, a in b if cmd == C_STATE_CHANGE and isinstance(a[0], int)}
        first, rest = [n for n in first + rest if n in keep], []
    table = set()
    for n in first + rest:
        if rest and n == rest[0]:
            out.append('   -- steps the first-exit reading does not reach (other branches, or jumps chosen while playing):')
        if n in rest:
            t, exact = 0.0, False
        longest, body, exits = None, [], []
        for part in ('start', 'run', 'stop'):
            for cmd, a, g in block(game, i, 'states', n, part):
                when = '   [when %s]' % conds(g) if g and part != 'start' or g else ''
                if cmd == C_STATE_CHANGE:
                    to = s.states[a[0]][0] if isinstance(a[0], int) and 0 <= a[0] < len(s.states) else text(a[0])
                    exits.append((to, g))
                elif cmd in (C_SETMOT, C_SETMOT_NOW):
                    v = a[0]
                    if not isinstance(v, int):
                        ids = table_ids(game, i) if text(v).startswith('Data_Get') else []
                        body.append('CLIP     %s%s' % ("one of the clips in this director's table (end of this list)"
                                                       if ids else 'chosen while playing: ' + text(v), when))
                        table.update(ids)
                        continue
                    nm = game.names.get(v, 'script %d' % v)
                    if nm in NORMAL_MOVES or not scene_id(nm):
                        body.append('%s%s' % (('CONTROL  Derrick back on his normal moves (%s)' if hero else
                                               'MOVE     back to the shared moves (%s)') % nm, when))
                        continue
                    c = clip(game, v)
                    sec = c.secs(game)
                    body.append('CLIP     %s%s%s%s' % (
                        nm, ', %.2fs' % sec if sec else '', '' if c.ends else ', holds or loops until replaced', when))
                    if hero:
                        body.append('CONTROL  Derrick is on a clip: no moves')
                    body += ['  ' + x for x in clip_lines(game, v, chapter)]
                    if sec and c.ends:
                        longest = max(longest or 0, sec)
                else:
                    body += [x + when for x in show(game, cmd, a, chapter, more)]
        step = None
        if exits:
            g = exits[0][1]
            lim = limit(g[0]) if len(g) == 1 and '||' not in g[0] and '&&' not in g[0] else None
            if not g:
                step = 0.0
            elif len(g) == 1 and re.match(r'\(?AI_CharIdle\(\) (!= 0|== 1)\)?$', g[0]) and longest:
                step = longest
            elif lim is not None:
                step = lim
        if body or more:
            out.append('%s%s  %s' % (' ' if exact else '+', mmss(t), s.states[n][0]))
            last = None
            for x in body:
                if x != last:
                    out.append('             ' + x)
                last = x
            for to, g in exits[:1 if not more else None]:
                out.append('             -> %s%s' % (to, ' when ' + conds(g) if g else ''))
        if step is None:
            if exits:
                if body or more:
                    out.append('             WAITS    (%s)' % conds(exits[0][1]))
            t, exact = 0.0, False
        else:
            t += step
    if table:
        out.append('   -- clips in the table:')
        for v in sorted(table):
            if only is None or v in only:
                sec = clip(game, v).secs(game)
                out.append('             CLIP     %s%s' % (game.names[v], ', %.2fs' % sec if sec else ''))
                out += ['               ' + x for x in clip_lines(game, v, chapter)]


def status(game, sc, all_scenes, users):
    """What keeps a scene from being read fully: a list of reasons, [] = read fully."""
    own, other = director_ids(game, sc, all_scenes, users)
    bad = collections.Counter()
    started = set()
    for i in own + other:
        for _, m in starts(game, i):
            if m is None:
                if i in own:
                    bad['clip chosen while playing'] += 1
            else:
                started.add(m)
    unused = 0
    for m in all_scenes[sc]['mo']:
        if m not in started and m not in users:
            unused += 1
            continue
        for p in set(clip(game, m).problems):
            bad[re.sub(r'\d+', 'N', p)] += 1
    return bad, unused, len(all_scenes[sc]['mo'])


def main():
    argv = [a for k, a in enumerate(sys.argv[1:], 1) if sys.argv[k - 1] not in ('--lang', '--script', '--game')]
    opt = {a for a in argv if a.startswith('--')}
    args = [a for a in argv if not a.startswith('--')]

    def val(n, d=None):
        return sys.argv[sys.argv.index(n) + 1] if n in sys.argv else d
    if not args and not opt & {'--count', '--list'}:
        print(__doc__)
        return 1
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    game = Game(val('--lang', 'e'))
    al = scenes(game)
    if opt & {'--count', '--list'}:
        users = clip_users(game, al)
        full = staged = steps = clips = unused_all = 0
        why = collections.Counter()
        for sc in sorted(al):
            bad, unused, n = status(game, sc, al, users)
            clips += n
            unused_all += unused
            live = n - unused
            kind = 'gameplay only' if not n else 'clips never started' if not live else \
                'full' if not bad else 'partly: ' + ', '.join('%s x%d' % x for x in bad.most_common())
            if live:
                staged += 1
                full += not bad
                for k in bad:
                    why[k] += 1
            else:
                steps += not n
            if '--list' in opt:
                print('%-11s directors %2d  clips %2d (%d never started)  %s' % (sc, len(al[sc]['ai']), n, unused, kind))
        print('scene ids %d: with clips that play %d, gameplay scripts only %d, clips never started %d' % (
            len(al), staged, steps, len(al) - staged - steps))
        print('clip scripts %d, never started by any director or level event %d' % (clips, unused_all))
        print('read fully %d of %d' % (full, staged))
        for k, n in why.most_common():
            print('  missing in %3d: %s' % (n, k))
        return 0
    want = args[0].lower()
    hit = [s for s in sorted(al) if s == want or '_' not in want and s.startswith(want)]
    if not hit:
        print('no scene %s; try --list' % want)
        return 1
    users = clip_users(game, al, {h[:3] for h in hit})
    for sc in hit:
        own, other = director_ids(game, sc, al, users)
        if not own and len(hit) > 1:
            continue
        print('SCENE %s   chapter %d' % (sc, int(sc[1:3])))
        packs = sorted({p for i in own + al[sc]['mo'] for p in game.packs.get(i, [])})
        print('packs: %s' % ', '.join(packs))
        cams = [n for n, *_ in game.anims.values() if '_CM_' in n and n.startswith('gym_' + sc)]
        print('directors %d, clip scripts %d, camera clips of its own %d' % (len(own), len(al[sc]['mo']), len(cams)))
        out = []
        pick = val('--script')
        for i in own + other:
            if not pick or pick in game.names[i]:
                timeline(game, i, sc[:3], '--all' in opt, out, set(al[sc]['mo']) if own and i in other else None)
        print('\n'.join(out))
        dead = [game.names[m] for m in al[sc]['mo'] if m not in users]
        if dead:
            print('\nclip scripts nothing starts: ' + ', '.join(dead))
    return 0


if __name__ == '__main__':
    sys.exit(main())
