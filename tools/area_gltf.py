"""area_gltf.py - export an area (or one section) to glTF with its objects and characters standing in place.

  python tools/area_gltf.py <romdata> hon_under_A out.gltf          one section: scenery + what stands in it
  python tools/area_gltf.py <romdata> hon_hon out.gltf              the whole area, every section
  python tools/area_gltf.py <romdata> hon_hon --check               measure the placements (needs numpy), no export
  python tools/area_gltf.py <romdata> --check-rotation              the rotation test over every area (about 30 s)
      --no-scenery   only objects and characters       --list   print every record and what happened to it

The scenery comes from the section paks (tools/model_gltf.py); the placements from the area's event files
(<area>.evd, <area>_<X>.evd, <area>_<X>_out.evd): EV_TYPE_OBJ, EV_TYPE_MVOBJ and EV_TYPE_CHAR_CREATE records.
What the fields mean, and what is proven or guessed: docs/formats/level_objects.md.

In the file: top nodes 'scenery', 'objects', 'moving objects', 'characters', each of the last three also with a
'(off at start)' twin, so everything that waits for a trigger can be hidden in one click. Under them one node per
record, named like the record, at the record's place and rotation; its extras hold the raw fields. Characters are
in the models' rest pose (no skeleton, no animation). A model used many times is stored once.

<romdata> is game_files/romdata; default.xbe (for the character part lists) is read from the folder above it.
Output is game art: keep it out of git.
"""
import collections
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evd_dump  # noqa: E402
import model_gltf as M  # noqa: E402
import nud  # noqa: E402

KINDS = {'EV_TYPE_OBJ': 'objects', 'EV_TYPE_MVOBJ': 'moving objects', 'EV_TYPE_CHAR_CREATE': 'characters'}
DEG = 65536 / 360.0              # degrees -> the game's 16-bit angles (0x2B130 multiplies by 182.044 and truncates)
ROSTER, ROSTER_N, ROSTER_SIZE = 0x248FE0, 68, 0x34          # character table, docs/decomp/characters.md part 4
ALEX = (8, 78, 64, 65)           # roster ids of class 1, the only one whose outfit depends on the area
SLACK, WRONG_FLOOR = 40.0, 3     # section guess, same weights as story_flags.section_at


# ---- characters: default.xbe roster ----------------------------------------------------------------------------
class Roster:
    def __init__(self, romdata):
        with open(os.path.join(romdata, '..', 'default.xbe'), 'rb') as f:
            self.d = d = f.read()
        base = struct.unpack_from('<I', d, 0x104)[0]
        n, sh = struct.unpack_from('<II', d, 0x11C)
        self.secs = [struct.unpack_from('<5I', d, sh - base + i * 56) for i in range(n)]
        self.rows = {self.u(ROSTER + i * ROSTER_SIZE, 'h')[0]: ROSTER + i * ROSTER_SIZE for i in range(ROSTER_N)}

    def u(self, va, fmt='I'):
        for _, v, _, raw, size in self.secs:
            if v <= va < v + size:
                return struct.unpack_from('<' + fmt, self.d, va - v + raw)
        raise ValueError('address %#x is not in default.xbe' % va)

    def parts(self, rid, area_id):
        """(scale, outfit tag, variants, [model id]) of a roster id as it spawns, None if it is not in the table.
        The first variant is used: how the game picks between several is not known."""
        if rid not in self.rows:
            return None
        row = self.rows[rid]
        scale, _, count = self.u(row + 8, 'f2I')
        sets = [self.u(row + 0x14 + 4 * i)[0] for i in range(count)]
        pick = sets[0]
        if rid in ALEX:                                      # Outfit_PickAlex 0x4CB20
            want = 6 if area_id in (0xE, 0x10, 0x11, 0x12, 0x13, 0x16) else 5 if area_id in (0x14, 0x15) else 0
            pick = next((s for s in sets if self.u(s, 'h')[0] == want), pick)
        tag, variants = self.u(pick, '2h')
        ids = []
        for lst in self.u(pick + 4 + 8, '4I'):               # body, extra (head), left hand, right hand
            if lst:
                ids += self.u(lst + 12, '%dI' % self.u(lst + 8)[0])
        return scale, tag, variants, ids


def area_number(romdata, area):
    os.environ.setdefault('BREAKDOWN_GAME_FILES', os.path.abspath(os.path.join(romdata, '..')))
    import save_checkpoint
    return save_checkpoint.area_ids().get(area)


# ---- models ----------------------------------------------------------------------------------------------------
class Models:
    """Object and character models by id. The same id can sit in several paks; the area's own copy wins."""
    def __init__(self, romdata, area):
        self.by_id, self.by_name = {}, {}
        here = os.sep + area + os.sep
        for p in sorted(nud.all_paks(romdata), key=lambda p: here not in p):        # stable: area, base, the rest
            for e in nud.model_entries(p):
                if not e['scenery']:
                    self.by_id.setdefault(e['id'], e)
                    self.by_name.setdefault(e['name'], e)

    @staticmethod
    def data(e):
        with open(e['pak'], 'rb') as f:
            f.seek(e['off'])
            return f.read(e['end'] - e['off'])


# ---- records ---------------------------------------------------------------------------------------------------
class Record:
    def __init__(self, fields, src):
        self.f = {}
        for n, _, v in fields:
            self.f.setdefault(n, v)                          # the game takes the first of a doubled field
        self.src, self.kind, self.name = src, KINDS[self.f['TYPE']], self.f.get('NAME', '?')
        self.pos = tuple(float(self.f.get('POSITION_' + a, 0.0)) for a in 'XYZ')
        self.rot = tuple(float(self.f.get('ROTATION_' + a, 0.0)) for a in 'XYZ')
        self.mode = self.f.get('MODE', 0)
        self.section, self.section_from, self.near = None, 'file', None
        self.models, self.scale, self.info, self.skip = [], 1.0, {}, None

    def quat(self):
        return M.quat_euler([int(a * DEG) for a in self.rot])

    def start(self):
        """(off at the start, why)"""
        if self.kind == 'objects':                           # 0x343D0
            if self.mode in (0, 1, 2):
                return False, 'drawn from the start'
            return True, 'hidden until a rule sets mode 1 or 2' if self.mode in (3, 4) else 'mode not used by the game'
        if self.kind == 'characters':                        # 0x411D0
            if self.mode in (2, 5):
                return False, 'created at the start'
            if 6 <= self.mode <= 10:
                return True, 'created when its own condition is met'
            return True, 'waits for a rule to set mode 2 or 5'
        return False, 'mode is a state number of this kind of moving object (per LEOBJ, not decoded)'


def event_files(romdata, area):
    """[(section or None for the area's own file, path)]"""
    folder = os.path.join(romdata, 'area', area)
    out = []
    for f in sorted(os.listdir(folder)):
        m = re.fullmatch(re.escape(area) + r'(?:_([A-Z]+))?(?:_out)?\.evd', f)
        if m:
            out.append((m.group(1) and '%s_%s' % (area, m.group(1)), os.path.join(folder, f)))
    return out


def read_records(romdata, area):
    """Every placement record of an area, each with the section it belongs to. Records in a section's file belong to
    it; those in the area's file go to the section whose own events lie closest, for characters among the letters of
    their BLOCK field (a guess)."""
    recs, spans = [], collections.defaultdict(list)
    for sec, path in event_files(romdata, area):
        for fields in evd_dump.read_evd(path):
            t = evd_dump.get(fields, 'TYPE')
            if t in KINDS:
                recs.append(Record(fields, os.path.basename(path)))
                recs[-1].section = sec
            if sec and not path.endswith('_out.evd') and t in ('EV_TYPE_CELL', 'EV_TYPE_PORTAL', 'EV_TYPE_OBJ'):
                p = [evd_dump.get(fields, 'POSITION_' + a) for a in 'XYZ']
                if isinstance(p[0], float) and isinstance(p[2], float):
                    spans[sec].append([v if isinstance(v, float) else 0.0 for v in p])
    boxes = {s: [(min(c), max(c)) for c in zip(*pts)] for s, pts in spans.items()}

    def far(box, p):
        dx, dy, dz = (max(lo - v - s, 0, v - hi - s) for (lo, hi), v, s in zip(box, p, (0, SLACK, 0)))
        return math.hypot(dx, dz, WRONG_FLOOR * dy), (box[0][1] - box[0][0]) * (box[2][1] - box[2][0])
    for r in recs:
        if r.section is None:
            r.section_from = 'nearest'
            r.near = r.section = min(boxes, key=lambda s: far(boxes[s], r.pos)) if boxes else area + '_A'
            letters = [s for s in boxes if s.rsplit('_', 1)[1] in str(r.f.get('BLOCK', ''))]
            if r.kind == 'characters' and letters:
                r.section_from = 'nearest of the sections in BLOCK'
                r.section = min(letters, key=lambda s: far(boxes[s], r.pos))
    return recs


def resolve(recs, models, roster, area_id):
    """record -> models. Sets r.models, or r.skip = the reason."""
    first = {}
    for r in recs:
        twin = first.setdefault((r.name, r.pos, r.rot, r.mode), r)
        if twin.src != r.src:                                # neighbour sections both list what stands between them
            r.skip = "same record in two sections' files, placed once"
            continue
        mid = r.f.get('OBJ_ID', r.f.get('obj_id'))           # OBJ_ID wins when both are there (0x2B350)
        if r.kind == 'characters':
            rid = r.f.get('LECHAR', 7)
            got = roster.parts(rid, area_id)
            if got:
                r.scale, tag, variants, ids = got
                r.info.update(character=rid, outfit=tag, outfit_variants=variants, model_from='character table')
                r.models = [models.by_id[i] for i in ids if i in models.by_id]
                lost = [i for i in ids if i not in models.by_id]
                if lost:
                    r.info['missing_parts'] = lost
            elif mid in models.by_id:                        # insects and cats: one model
                r.info.update(character=rid, model_from='obj_id')
                r.models = [models.by_id[mid]]
            if not r.models:
                r.skip = 'character has no model'
            continue
        if mid is not None:
            r.info['model_from'] = 'obj_id'
            if mid in models.by_id:
                r.models = [models.by_id[mid]]
            else:
                r.skip = 'obj_id is not a model in any pak'
            continue
        e = models.by_name.get(re.sub(r'(_L)?_LE(_\d+)+$|_\d{3}$', '', r.name))
        if e:
            r.info['model_from'] = 'name (no obj_id; the game itself gets no model here)'
            r.models = [e]
        else:
            r.skip = 'no obj_id and no model of that name'


# ---- export ----------------------------------------------------------------------------------------------------
def add_node(gl, parent, **node):
    gl.g['nodes'].append(node)
    i = len(gl.g['nodes']) - 1
    (gl.g['scenes'][0]['nodes'] if parent is None else gl.g['nodes'][parent].setdefault('children', [])).append(i)
    return i


def mesh_of(gl, tex, e, data, cache):
    """mesh number of a model, added once. None = nothing to draw in LOD 0."""
    key = (e['pak'], e['off'])
    if key not in cache:
        cache[key] = None
        if M.add_model(gl, tex, e, data):
            gl.g['scenes'][0]['nodes'].pop()                 # add_model puts a node in the scene; only the mesh is kept
            cache[key] = gl.g['nodes'].pop()['mesh']
    return cache[key]


def export(romdata, area, sections, recs, out, scenery=True):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    gl, tex, cache, groups = M.Gltf(out), nud.TexIndex(romdata), {}, {}

    def group(name):
        if name not in groups:
            groups[name] = add_node(gl, None, name=name)
        return groups[name]
    for sec in sections if scenery else []:
        pak = os.path.join(romdata, 'area', area, sec + '.pak')
        if not os.path.exists(pak):
            continue
        with open(pak, 'rb') as f:
            d = f.read()
        top = add_node(gl, group('scenery'), name=sec)
        for e in nud.model_entries(pak):
            if e['scenery'] and e['lods'][0] >= 0:
                m = mesh_of(gl, tex, e, d[e['off']:e['end']], cache)
                if m is not None:
                    add_node(gl, top, name=e['name'], mesh=m, extras=dict(model_id=e['id'], pak=sec + '.pak'))
    for r in recs:
        if r.skip:
            continue
        meshes = [(e, mesh_of(gl, tex, e, Models.data(e), cache)) for e in r.models]
        meshes = [(e, m) for e, m in meshes if m is not None]
        if not meshes:
            r.skip = 'model has nothing to draw (no LOD 0)'
            continue
        off, why = r.start()
        q = M.cquat(r.quat())
        node = dict(name=r.name, translation=list(M.cpos(r.pos)), rotation=list(q), extras=dict(
            off_at_start=off, start=why, mode=r.mode, event_file=r.src, section=r.section,
            section_from=r.section_from, models=[e['name'] for e, _ in meshes], **r.info,
            fields={k: v for k, v in r.f.items() if k not in ('NAME', 'TYPE')}))
        if r.scale != 1.0:
            node['scale'] = [r.scale] * 3
        if len(meshes) == 1:
            node['mesh'] = meshes[0][1]
        i = add_node(gl, group(r.kind + (' (off at start)' if off else '')), **node)
        if len(meshes) > 1:
            for e, m in meshes:
                add_node(gl, i, name=e['name'], mesh=m, extras=dict(model_id=e['id']))
    gl.write()
    return gl


def report(recs):
    print('%-16s %6s %7s %8s %13s' % ('', 'found', 'placed', 'skipped', 'off at start'))
    for k in KINDS.values():
        rs = [r for r in recs if r.kind == k]
        ok = [r for r in rs if not r.skip]
        print('%-16s %6d %7d %8d %13d' % (k, len(rs), len(ok), len(rs) - len(ok), sum(r.start()[0] for r in ok)))
    for (k, why), n in sorted(collections.Counter((r.kind, r.skip) for r in recs if r.skip).items()):
        print('  skipped %3d %s: %s' % (n, k, why))
    for r in recs:
        if r.info.get('missing_parts'):
            print('  %s: body parts not in any pak: %s' % (r.name, r.info['missing_parts']))


# ---- measured check --------------------------------------------------------------------------------------------
def share(label, vals, limits=(0.5, 2.0, 5.0)):
    import numpy as np
    v = np.array(vals)
    if len(v):
        print('  %-46s n=%-4d median %6.2f   %s' % (label, len(v), np.median(v), '  '.join(
            '<=%g: %d (%.0f%%)' % (x, (v <= x).sum(), 100 * (v <= x).mean()) for x in limits)))


def matrix(rot):
    import numpy as np
    x, y, z, w = M.quat_euler([int(a * DEG) for a in rot])
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def print_rotation(flats):
    import numpy as np
    print('\nC. rotation: angle between the face of a flat model and the collision surface nearest to its middle (degrees)')
    print('   (models thinner than a third of their width, within 50 cm of a surface, angles not all multiples of 90)')

    def turn(*seq):
        """matrix of single turns multiplied in the given order"""
        m = np.eye(3)
        for axis, deg in seq:
            m = m @ matrix([deg if i == axis else 0.0 for i in range(3)])
        return m
    readings = (('as the game reads it: Rz * Ry * Rx', lambda x, y, z: turn((2, z), (1, y), (0, x))),
                ('other order: Rx * Ry * Rz', lambda x, y, z: turn((0, x), (1, y), (2, z))),
                ('other order: Ry * Rx * Rz', lambda x, y, z: turn((1, y), (0, x), (2, z))),
                ('all turns the other way', lambda x, y, z: turn((2, -z), (1, -y), (0, -x))),
                ('no rotation', lambda x, y, z: np.eye(3)))
    upright = [f for f in flats if f[1] != 1 and not (f[0].rot[0] or f[0].rot[2])]
    tilted = [f for f in flats if sum(abs((x + 90) % 180 - 90) > 1 for x in f[0].rot) > 1]
    for title, some in (('standing upright, turned around Y only', upright), ('turned around two or three axes', tilted)):
        print('  %s:' % title)
        for name, fn in readings:
            share(name, [math.degrees(math.acos(min(1.0, abs(float(fn(*r.rot)[:, ax] @ wall))))) for r, ax, wall in some],
                  (2.0, 10.0))


def check(romdata, area, sections, recs, only_rotation=False):
    """Compare the placements with the collision mesh, which comes from other files than the event records.
    only_rotation: print nothing, return the flat models for check C."""
    import numpy as np
    tris = []
    for sec in sections:
        if not os.path.exists(os.path.join(romdata, 'area', area, sec + '.pak')):
            continue
        for _, hits in nud.section_collision(romdata, sec):
            tris += [(h.points[a], h.points[b], h.points[c]) for h in hits for a, b, c, w in h.tris
                     if nud.surface(w)[0] != 15]
    if not tris:
        if not only_rotation:
            print('no collision found for', area)
        return []
    t = np.unique(np.array(tris, float), axis=0)
    lo, hi = t.min(1), t.max(1)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(n, axis=1)
    flat = (ln > 1e-6) & (abs(n[:, 1]) > 0.7 * ln)

    def floors(x, z):
        """heights of all floors over / under a point"""
        k = flat & (lo[:, 0] <= x) & (hi[:, 0] >= x) & (lo[:, 2] <= z) & (hi[:, 2] >= z)
        a, b, c = t[k, 0], t[k, 1], t[k, 2]
        side = [(q[:, 0] - p[:, 0]) * (z - p[:, 2]) - (q[:, 2] - p[:, 2]) * (x - p[:, 0])
                for p, q in ((a, b), (b, c), (c, a))]
        s = np.array(side)
        inside = (s >= -1e-3).all(0) | (s <= 1e-3).all(0)
        a, m = a[inside], n[k][inside]
        return a[:, 1] - (m[:, 0] * (x - a[:, 0]) + m[:, 2] * (z - a[:, 2])) / m[:, 1]

    def surface_gap(pts, reach=10.0):
        """(smallest distance from any of the points to the collision, number of that triangle), capped at reach"""
        k = ((lo <= pts.max(0) + reach) & (hi >= pts.min(0) - reach)).all(1)
        if not k.any():
            return reach, None
        a, b, c = (t[k, i][None] for i in range(3))
        p = pts[:, None]
        best = np.full((len(pts), k.sum()), np.inf)
        for u, v in ((a, b), (b, c), (c, a)):
            e = v - u
            s = np.clip(((p - u) * e).sum(-1) / np.maximum((e * e).sum(-1), 1e-9), 0, 1)
            best = np.minimum(best, np.linalg.norm(p - (u + s[..., None] * e), axis=-1))
        m = n[k][None]
        over = np.ones(best.shape, bool)
        for u, v in ((a, b), (b, c), (c, a)):
            over &= (np.cross(v - u, p - u) * m).sum(-1) >= 0
        plane = abs(((p - a) * m).sum(-1)) / np.maximum(ln[k], 1e-9)
        gap = np.where(over & (ln[k] > 1e-6), plane, best).min(0)
        i = int(gap.argmin())
        return (float(gap[i]), int(np.flatnonzero(k)[i])) if gap[i] < reach else (reach, None)

    shapes = {}

    def verts(e):
        key = (e['pak'], e['off'])
        if key not in shapes:
            model = nud.Model(e, Models.data(e))
            lod = model.lod(0) if model.lod_offsets[0] >= 0 else None
            p = np.array([v for part in lod.parts if part.tris for v in part.vertices()['pos']] if lod else [], float)
            if len(p) > 400:                                 # the extreme points always stay
                keep = [f(p @ np.array(ax, float)) for ax in np.eye(3) for f in (np.argmin, np.argmax)]
                p = np.concatenate([p[keep], p[::len(p) // 390]])
            shapes[key] = p
        return shapes[key]

    solid = [(r, verts(r.models[0])) for r in recs if r.kind != 'characters' and not r.skip and any(r.pos)]
    solid = [(r, v) for r, v in solid if len(v)]
    flats = []
    for r, v in solid:
        size = np.ptp(v, axis=0)
        thin = int(size.argmin())
        if size[thin] * 3 < np.sort(size)[1] and any(abs((x + 45) % 90 - 45) > 5 for x in r.rot):
            mid = (v.min(0) + v.max(0)) / 2
            gap, tri = surface_gap((matrix(r.rot) @ mid + np.array(r.pos))[None], 5.0)
            if tri is not None and ln[tri] > 1e-6:
                flats.append((r, thin, n[tri] / ln[tri]))

    if only_rotation:
        return flats
    print('collision: %d triangles, %d of them flat enough to stand on' % (len(t), flat.sum()))

    print('\nA. characters: height of the record against the nearest floor below or above it (units, 10 = 1 m)')
    for shift in (0.0, 60.0):
        gaps, none = [], 0
        for r in recs:
            if r.kind == 'characters' and not r.skip:
                f = floors(r.pos[0] + shift, r.pos[2] + shift)
                if len(f):
                    gaps.append(abs(f - r.pos[1]).min())
                else:
                    none += 1
        share('as placed' if not shift else 'control: moved 6 m in X and Z', gaps)
        print('  %46s no floor at all over or under the spot: %d' % ('', none))
        if not shift:
            misses = [r.name for r in recs if r.kind == 'characters' and not r.skip and not (
                abs(floors(r.pos[0], r.pos[2]) - r.pos[1]) <= 5.0).any()]
            print('  %46s misses: %s' % ('', ', '.join(misses[:12]) or 'none'))

    for k in ('objects', 'moving objects'):
        rs = [(r, v @ matrix(r.rot).T + np.array(r.pos)) for r, v in solid if r.kind == k]
        print('\nB. %s: closest the model comes to the collision mesh (floor, wall or ceiling; 10 = further)' % k)
        share('as placed', [surface_gap(p)[0] for _, p in rs])
        share('control: moved 6 m in X and Z', [surface_gap(p + np.array([60.0, 0, 60.0]))[0] for _, p in rs])
        bottom = []
        for _, p in rs:
            f = floors((p[:, 0].min() + p[:, 0].max()) / 2, (p[:, 2].min() + p[:, 2].max()) / 2)
            bottom.append(abs(f - p[:, 1].min()).min() if len(f) else 999.0)
        share('underside against the nearest floor', bottom)

    print_rotation(flats)
    blocks = [r for r in recs if r.kind == 'characters' and re.fullmatch('[A-Z]+', str(r.f.get('BLOCK', ''))) and r.near]
    print('\nD. nearest section (BLOCK not used) for characters against the letters in their BLOCK field: %d of %d agree' % (
        sum(r.near.rsplit('_', 1)[1] in r.f['BLOCK'] for r in blocks), len(blocks)))
    return flats


def main(a):
    flags = [x for x in a if x.startswith('--')]
    a = [x for x in a if not x.startswith('--')]
    if len(a) == 1 and '--check-rotation' in flags:
        roster, flats = Roster(a[0]), []
        for area in sorted(os.listdir(os.path.join(a[0], 'area'))):
            if os.path.exists(os.path.join(a[0], 'area', area, area + '.evd')):
                recs = read_records(a[0], area)
                resolve(recs, Models(a[0], area), roster, area_number(a[0], area))
                flats += check(a[0], area, sorted({s for s, _ in event_files(a[0], area) if s}), recs, True)
        print_rotation(flats)
        return 0
    if len(a) < 2 or (len(a) < 3 and not {'--check', '--list'} & set(flags)):
        print(__doc__)
        return 1
    romdata, what = a[0], a[1]
    area, one = what, None
    if not os.path.isdir(os.path.join(romdata, 'area', what)):
        area, one = what.rsplit('_', 1)[0], what
    recs = read_records(romdata, area)
    sections = [one] if one else sorted({s for s, _ in event_files(romdata, area) if s})
    if one and not os.path.exists(os.path.join(romdata, 'area', area, one + '.evd')):
        print('no section %s in area %s' % (one, area))
        return 1
    recs = [r for r in recs if r.section in sections]
    resolve(recs, Models(romdata, area), Roster(romdata), area_number(romdata, area))
    if len(a) > 2:
        gl = export(romdata, area, sections, recs, a[2], '--no-scenery' not in flags)
        print('%s: %d nodes, %d meshes, %d textures, %.1f MB' % (
            a[2], len(gl.g['nodes']), len(gl.g.get('meshes', [])), len(gl.tex_by_name), len(gl.blob) / 1e6))
        for n in sorted(set(gl.notes)):
            print('note:', n)
    report(recs)
    if '--list' in flags:
        for r in recs:
            print('%-14s %-52s mode %-4s (%.0f, %.0f, %.0f) %-12s %s' % (
                r.kind, r.name, r.mode, *r.pos, r.section, r.skip or ' + '.join(e['name'] for e in r.models)))
    if '--check' in flags:
        check(romdata, area, sections, recs)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
