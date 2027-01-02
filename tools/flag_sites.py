"""flag_sites.py - find every place where the translated code guesses the CPU flags, and prove or disprove it.

    python tools/flag_sites.py [--root MAIN_CHECKOUT] [--out DIR] [--show VA ...] [--check]

Read-only. --root is the checkout that holds game_files/, analysis/ and src/recomp/gen/ (ignored folders, so a
worktree does not have them). --out writes flag_sites.json and flag_sites.csv there. --show prints the evidence for
single addresses. --check exits 1 if the totals or any class differ from EXPECT below.

A guess looks like `if (_flags /* je */) goto ...` in the generated C. Nothing ever assigns `_flags` there, so it is
always 0: THE BRANCH IS NEVER TAKEN. A site is therefore right only if the original can never take the branch there,
or can never get there. The rules are in docs/research/flag_sites.md.
"""
import argparse, bisect, csv, glob, json, os, re, struct, sys
from collections import Counter, defaultdict, deque

from capstone import CS_ARCH_X86, CS_MODE_32, Cs
from capstone import x86 as X86

MAIN = r"D:\Emulation\Breakdown_Recomp"
CODE = (".text", "D3D", "D3DX", "XGRPH", "DSOUND", "XMV", "XPP")
FLAGS = ("CF", "PF", "AF", "ZF", "SF", "OF")
NEEDS = {"o": "OF", "b": "CF", "ae": "CF", "e": "ZF", "be": "CF ZF", "a": "CF ZF", "s": "SF", "p": "PF",
         "l": "SF OF", "ge": "SF OF", "le": "ZF SF OF", "g": "ZF SF OF"}
NEEDS.update({"no": "OF", "ne": "ZF", "ns": "SF", "np": "PF"})

ALL = "CF PF AF ZF SF OF"
READS = {"adc": "CF", "sbb": "CF", "rcl": "CF", "rcr": "CF", "cmc": "CF", "pushfd": ALL, "lahf": "CF PF AF ZF SF",
         "loope": "ZF", "loopne": "ZF", "salc": "CF", "into": "OF", "daa": "CF AF", "das": "CF AF", "aaa": "AF", "aas": "AF"}
WRITES = {m: (ALL, "") for m in "add sub cmp neg adc sbb xadd cmpxchg cmpsb cmpsw cmpsd scasb scasw scasd popfd iretd "
          "comiss ucomiss comisd ucomisd fcomi fcomip fucomi fucomip".split()}
WRITES.update({m: ("CF PF ZF SF OF", "AF") for m in ("and", "or", "xor", "test")})
WRITES.update({m: ("PF AF ZF SF OF", "") for m in ("inc", "dec")})
WRITES.update({m: ("CF PF ZF SF", "OF AF") for m in ("shl", "sal", "shr", "sar", "shld", "shrd")})
WRITES.update({m: ("CF", "OF") for m in ("rol", "ror", "rcl", "rcr")})
WRITES.update({m: ("CF OF", "PF AF ZF SF") for m in ("mul", "imul")})
WRITES.update({m: ("", ALL) for m in ("div", "idiv")})
WRITES.update({m: ("CF", "PF AF SF OF") for m in ("bt", "bts", "btr", "btc")})
WRITES.update({m: ("ZF", "CF PF AF SF OF") for m in ("bsf", "bsr")})
WRITES.update({"sahf": ("CF PF AF ZF SF", ""), "stc": ("CF", ""), "clc": ("CF", ""), "cmc": ("CF", "")})

# Data that was translated as code and is not in config/data_spots.json yet. Checked, not trusted: no reached
# instruction, and no branch or call of one, may land inside, and each listed reader must be reached code that decodes
# to exactly this text.
DATA = [(0x1E4568, 0x203D1C, "XMV video codec tables (the whole end of the XMV section)", {
    0x1E2AFA: "mov ecx, dword ptr [esi + 0x203b1c]",       # code table records {bits, pointer to pointers}
    0x1E2B00: "mov eax, dword ptr [ecx + eax*4]",          # one of 0x203900.. = 0x1EE5B0, 0x2030D8, ...
    0x1E05EF: "movzx ecx, word ptr [esi]",                 # the bit reader loads 16-bit values through it
    0x1E3AFB: "mov eax, dword ptr [edi + 0x203ba8]",       # second table: 0x1E45DC, 0x1E4870, ...
    0x1E3B01: "movzx eax, byte ptr [eax + esi]"})]         # read as bytes

# Stored values no rule below can name, each read by hand (first byte, end, what it is).
HAND = [
    (0x24A3E0, 0x24A98C, "character sound tables, seven of 17 x 3 entries passed to 0x74C40/0x74CB0 from 0x75039 on, "
                         "which load each entry as two 16-bit numbers (0x74C6E, 0x74C71)"),
    (0x2265B0, 0x2269B4, "the C library's character type tables (pointed to by 0x28F870 and 0x28F874), 16-bit flags"),
    (0x21FEF4, 0x21FEF8, "version word after the 4-letter tag 'KCLT' in a file header template, floats follow"),
    (0x19587D, 0x195881, "push 0x30001 is a lookup key: 0x199760 only divides and compares it"),
    (0x1D11A2, 0x1D11A6, "or ecx, 0x30001 sets bits of a resource header word"),
    (0x215C1C, 0x215C3A, "a Japanese debug string ending in ' : %f', printed from 0x10B2F5"),
    (0x2709AA, 0x2709AE, "the join of a name pointer (0x219DC4 'save_cp02a_02') and its length 12"),
    (0x2709BA, 0x2709BE, "the join of a name pointer (0x219DB4 'save_cp02a_03') and its length 12"),
]

EXPECT = {"not proven / look-alike pointer": 2, "right / data": 516, "right / never entered": 29, "right / switch table": 3}
# Flags set inside a helper and read after its return. patch_flag_spots.py gives both branches their real condition and
# leaves this note on the line; --check wants the note once for each.
EXPECT_HIDDEN = [0x1B01A7, 0x1B0A42]
FIXED_NOTE = "/* je: flags from the helper call */"


# ---------------------------------------------------------------------------------------------- image
class Image:
    def __init__(self, path):
        self.b = b = open(path, "rb").read()
        self.base = base = struct.unpack_from("<I", b, 0x104)[0]
        n, sh = struct.unpack_from("<II", b, 0x11C)
        self.secs = []
        for i in range(n):
            _, va, vs, raw, rs, nm = struct.unpack_from("<6I", b, sh - base + i * 56)
            o = nm - base
            self.secs.append((b[o:b.index(b"\0", o)].decode(), va, vs, raw, rs))
        ep = struct.unpack_from("<I", b, 0x128)[0]
        self.entry = next(e for e in (ep ^ 0xA8FC57AB, ep ^ 0x94859D4B) if self.sec(e))

    def sec(self, va):
        for s in self.secs:
            if s[1] <= va < s[1] + s[2]:
                return s

    def code(self, va):
        s = self.sec(va)
        return bool(s) and s[0] in CODE

    def raw(self, va, n):
        s = self.sec(va)
        if not s or va - s[1] >= s[4]:
            return b""
        o = va - s[1]
        return self.b[s[3] + o: s[3] + min(o + n, s[4])]

    def u32(self, va):
        r = self.raw(va, 4)
        return struct.unpack("<I", r)[0] if len(r) == 4 else None

    def dwords(self, value):
        """Every place in the loaded image, at any alignment, that holds this 32-bit value."""
        pat, p, out = struct.pack("<I", value), -1, []
        while (p := self.b.find(pat, p + 1)) >= 0:
            for s in self.secs:
                if s[3] <= p < s[3] + s[4]:
                    out.append((s[1] + p - s[3], s[0]))
        return out


# ---------------------------------------------------------------------------------------------- reached code
class Code:
    """Instructions reached from real roots by following the original's own control flow."""

    def __init__(self, img, data_ranges):
        self.img, self.data = img, data_ranges
        self.md = Cs(CS_ARCH_X86, CS_MODE_32)
        self.mdd = Cs(CS_ARCH_X86, CS_MODE_32)
        self.mdd.detail = True
        self.ins = {}                     # va -> (size, mnemonic, op_str)
        self.pred = defaultdict(list)     # va -> [(from va, kind)]; kind: fall, jump, table
        self.calls = defaultdict(list)    # callee -> [call va]
        self.tables = {}                  # jump table va -> (jmp va, first byte, end)
        self.roots = {}
        self._eff = {}
        self.into_data = []               # flow or roots that ran into a proven data range: must stay empty
        self.odd = Counter()              # flag writers taken from capstone's table, not ours
        self.inside = bytearray(0x500000)  # 1 = a byte of a reached instruction, other than its first

    def in_data(self, va):
        return any(a <= va < b for a, b in self.data)

    def decode(self, va):
        return next(self.md.disasm_lite(self.img.raw(va, 16), va, 1), None)

    def walk(self, start, why):
        if start in self.ins or not self.img.code(start) or self.in_data(start):
            if self.in_data(start):
                self.into_data.append((why, start))
            return
        self.roots.setdefault(start, why)
        todo = deque([start])
        while todo:
            va = todo.popleft()
            while va not in self.ins:
                if not self.img.code(va) or self.in_data(va):
                    if self.in_data(va):
                        self.into_data.append(("flow", va))
                    break
                d = self.decode(va)
                if d is None:
                    break
                _, size, m, ops = d
                self.ins[va] = (size, m, ops)
                nxt = va + size
                self.inside[va + 1:nxt] = b"\1" * (size - 1)
                tgt = int(ops, 16) if re.fullmatch(r"0x[0-9a-f]+", ops) else None
                if m == "call" or m == "lcall":
                    if tgt:
                        self.calls[tgt].append(va)
                        self.roots.setdefault(tgt, f"call {va:#x}")
                        todo.append(tgt)
                elif m == "jmp":
                    if tgt:
                        self.pred[tgt].append((va, "jump"))
                        todo.append(tgt)
                    else:
                        t = re.search(r"\*4 \+ (0x[0-9a-f]+)\]", ops)
                        if t:
                            todo.extend(self.table(int(t[1], 16), va))
                    break
                elif m[0] == "j" or m.startswith("loop"):
                    if tgt:
                        self.pred[tgt].append((va, "jump"))
                        todo.append(tgt)
                elif m in ("ret", "retf", "iretd", "int3", "hlt", "ud2"):
                    break
                self.pred[nxt].append((va, "fall"))
                va = nxt

    def table(self, t, jmp):
        """Entries of `jmp [reg*4 + t]`: dwords from t on that point near the jmp. Reading too many only adds
        targets; the overlap count in the report shows whether that ever went wrong."""
        out, lo, hi = [], t, t
        for step in (4, -4):
            a = t if step > 0 else t - 4
            while len(out) < 1024:
                v = self.img.u32(a)
                if v is None or not self.img.code(v) or abs(v - jmp) > 0x8000 or a in self.ins:
                    break
                self.pred[v].append((jmp, "table"))
                out.append(v)
                lo, hi = min(lo, a), max(hi, a + 4)
                a += step
        self.tables[t] = (jmp, lo, hi)
        return out

    def table_at(self, va):
        return next(((t, x[0]) for t, x in self.tables.items() if x[1] <= va < x[2]), None)

    def index(self):
        self.order = sorted(self.ins)
        self.overlaps = [(a, b) for a, b in zip(self.order, self.order[1:]) if a + self.ins[a][0] > b]

    def covering(self, va):
        """The reached instruction whose bytes hold va, or None."""
        i = bisect.bisect_right(self.order, va) - 1
        for a in self.order[max(0, i - 3):i + 1][::-1]:
            if a <= va < a + self.ins[a][0]:
                return a

    def effect(self, va):
        """(flags read, written, left undefined, may keep the old ones) by the instruction at va. From the Intel
        manual for everything the game really uses; anything else falls back to capstone's own table."""
        if va not in self._eff:
            i = next(self.mdd.disasm(self.img.raw(va, 16), va, 1))
            m = i.mnemonic.split()[-1]
            rd = set(NEEDS[cond_of(m)].split()) if cond_of(m) else set(READS.get(m, "").split())
            if m in WRITES:
                wr, un = (set(x.split()) for x in WRITES[m])
            elif m[0] in "jf" or m.startswith(("set", "cmov", "mov")) or m in ("call", "ret", "push", "pop", "lea", "wait"):
                wr, un = set(), set()
            else:
                wr, un = set(), set()
                for f in FLAGS:
                    if any(i.eflags & getattr(X86, f"X86_EFLAGS_{w}_{f}", 0) for w in ("MODIFY", "RESET", "SET")):
                        wr.add(f)
                    elif i.eflags & getattr(X86, f"X86_EFLAGS_UNDEFINED_{f}", 0):
                        un.add(f)
                if wr or un:
                    self.odd[m] += 1
            self._eff[va] = (rd, wr, un, self.may_keep(i))
        return self._eff[va]

    @staticmethod
    def may_keep(i):
        if i.mnemonic.startswith("rep"):
            return True
        return i.mnemonic in ("shl", "sal", "shr", "sar", "shld", "shrd", "rol", "ror", "rcl", "rcr") \
            and i.op_str.endswith("cl")

    def rets(self, start):
        """The ret instructions of a callee; None if it can leave in a way this tool does not follow."""
        seen, todo, out = set(), [start], []
        while todo:
            va = todo.pop()
            if va in seen:
                continue
            seen.add(va)
            if va not in self.ins or len(seen) > 20000:
                return None
            size, m, ops = self.ins[va]
            direct = re.fullmatch(r"0x[0-9a-f]+", ops)
            if m == "ret":
                out.append(va)
                continue
            if m == "jmp":
                if not direct:
                    return None
                todo.append(int(ops, 16))
                continue
            if (m[0] == "j" or m.startswith("loop")) and direct:
                todo.append(int(ops, 16))
            if m in ("int3", "hlt", "ud2"):
                continue
            todo.append(va + size)
        return out

    def setters(self, va, flags):
        """Walk BACK from just before va over every path. Returns {(setter va or reason, flag)}."""
        out, seen, todo = set(), set(), [(va, f) for f in flags]
        while todo:
            at = todo.pop()
            if at in seen:
                continue
            seen.add(at)
            va, f = at
            into = list(self.pred.get(va, ()))
            if va in self.calls:
                into += [(c, "called") for c in self.calls[va]]
            if not into or (self.roots.get(va, "call").split()[0] != "call"):
                out.add(("unknown: entered through a pointer" if va in self.roots else "unknown: no way in", f))
            for p, kind in into:
                if kind != "called" and self.ins[p][1] == "call":
                    ops = self.ins[p][2]
                    if not re.fullmatch(r"0x[0-9a-f]+", ops):
                        out.add((f"unknown: left by indirect call {p:#x}", f))
                        continue
                    r = self.rets(int(ops, 16))
                    if r is None:
                        out.add((f"unknown: callee {ops} not followed", f))
                        continue
                    todo += [(x, f) for x in r]
                    continue
                if kind == "called":
                    todo.append((p, f))
                    continue
                _, wr, un, keep = self.effect(p)
                if f in wr:
                    out.add((p, f))
                elif f in un:
                    out.add((f"undefined after {p:#x}", f))
                if (f not in wr and f not in un) or keep:
                    todo.append((p, f))
        return out

    def first_reader(self, va, limit=4000):
        """Instructions that can read, from va on, a flag nobody has written since va. {va: flags}"""
        out, seen, todo = defaultdict(set), {}, [(va, frozenset(FLAGS))]
        while todo and limit:
            limit -= 1
            va, live = todo.pop()
            if va not in self.ins or live <= seen.get(va, frozenset()):
                continue
            seen[va] = live | seen.get(va, frozenset())
            size, m, ops = self.ins[va]
            rd, wr, un, keep = self.effect(va)
            if rd & live:
                out[va] |= rd & live
            if not keep:
                live = live - wr - un
            direct = re.fullmatch(r"0x[0-9a-f]+", ops)
            if not live or m in ("call", "ret", "int3", "lcall", "iretd"):
                continue
            if (m[0] == "j" or m.startswith("loop")) and direct:
                todo.append((int(ops, 16), live))
            if m != "jmp":
                todo.append((va + size, live))
        return out


def cond_of(m):
    for p in ("j", "set", "cmov"):
        if m.startswith(p) and m[len(p):] in NEEDS:
            return m[len(p):]
    return None


# ---------------------------------------------------------------------------------------------- generated C
SITE = re.compile(r"\b_flags /\* (\w+)")
FUNC = re.compile(r"^void (sub_[0-9A-F]{8})\(void\)\s*$")
CALL = re.compile(r"\b(sub_[0-9A-F]{8})\b")


def read_gen(root):
    """Sites in emission order per function, direct C calls, and loopne/loope lines that use bare `_flags`."""
    sites, callers, loops, where = defaultdict(list), defaultdict(set), [], {}
    for g in sorted(glob.glob(os.path.join(root, "src", "recomp", "gen", "recomp_0*.c"))):
        fn = None
        with open(g, encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                m = FUNC.match(line)
                if m:
                    fn = m[1]
                    where[fn] = f"{os.path.basename(g)}:{n}"
                    continue
                if fn is None or line.startswith((" *", "/*")):
                    continue
                if "_flags" in line and "_flags = (" not in line:
                    m = SITE.search(line)
                    if m and "int _flags" not in line:
                        sites[fn].append((m[1], f"{os.path.basename(g)}:{n}"))
                    elif "(_flags))" in line:
                        loops.append((fn, f"{os.path.basename(g)}:{n}"))
                for m in CALL.finditer(line):
                    callers[m[1]].add(fn)
    return sites, callers, loops, where


# ---------------------------------------------------------------------------------------------- classify
def classify(a):
    img = Image(os.path.join(a.root, "game_files", "default.xbe"))
    cfg = json.load(open(os.path.join(a.root, "config", "data_spots.json"), encoding="utf-8"))
    spots = [(int(s["data"], 16), int(s["end"], 16)) for s in cfg if "data" in s]
    funcs = json.load(open(os.path.join(a.root, "analysis", "disasm", "functions.json"), encoding="utf-8"))
    method = {int(f["start"], 16): f["detection_method"] for f in funcs}
    ends = {int(f["start"], 16): int(f["end"], 16) for f in funcs}
    listed = json.load(open(os.path.join(a.root, "analysis", "recomp", "flag_fallbacks.json"), encoding="utf-8"))
    gen, callers, loops, where = read_gen(a.root)
    emitted = sum(map(len, gen.values()))

    # Reached code: the entry point and its direct flow, then stored pointers that can only be function starts.
    code = Code(img, spots + [(d[0], d[1]) for d in DATA])
    code.walk(img.entry, "entry")
    ptr_roots(img, code)
    code.index()
    return img, code, spots, method, ends, listed, gen, callers, loops, where, emitted


def ptr_roots(img, code):
    """Roots that are only stored as addresses: immediates in reached code, and aligned dwords in .rdata/.data,
    whose value is code right after a ret, jmp, int3 or nop, and not inside a reached instruction. Data dwords must
    also be 16-byte aligned in .text (the game's own functions all are). Repeats until nothing new turns up."""
    def startlike(v, data):
        s = img.sec(v)
        if not s or s[0] not in CODE or code.inside[v] or (data and v % 16 and s[0] == ".text"):
            return False
        return (img.raw(v - 1, 1) in (b"\xcc", b"\x90", b"\xc3") or img.raw(v - 3, 1) in (b"\xc2", b"\xca")
                or img.raw(v - 5, 1) == b"\xe9" or img.raw(v - 2, 1) == b"\xeb")
    done = set()

    def immediates():
        while True:
            new = sorted(va for va in code.ins if va not in done)
            if not new:
                return
            for va in new:
                done.add(va)
                size, m, ops = code.ins[va]
                if m in ("push", "mov") and size >= 5:
                    t = re.search(r"(?:^|, )(0x[0-9a-f]{5,6})$", ops)
                    if t and startlike(int(t[1], 16), False):
                        code.walk(int(t[1], 16), f"address taken {va:#x}")
    immediates()
    for s in img.secs:
        if s[0] in (".rdata", ".data"):
            b = img.b[s[3]:s[3] + s[4] // 4 * 4]
            for i, (v,) in enumerate(struct.iter_unpack("<I", b)):
                if startlike(v, True):
                    code.walk(v, f"pointer {s[1] + 4 * i:#x}")
    immediates()


def text_at(img, at):
    """True if the dword at `at` is the tail of a readable C string."""
    ok = lambda c: 32 <= c < 127 or c in (9, 10, 13)
    b = img.raw(at - 4, 9)
    w = b[4:].split(b"\0")[0]
    return len(b) == 9 and 0 in b[4:] and len(w) >= 2 and all(map(ok, b[:4] + w))


def explain(img, code, at, sec, va):
    """(strength, what it is) for one place in the image that holds the 32-bit value va. strength: firm = the bytes
    are shown to be something else; likely = only the look of the data says so; open = may be a real pointer."""
    if sec == "DOLBY":
        return "firm", "word of the sound chip's own program"
    if sec not in CODE + (".rdata", ".data"):
        return "firm", f"in {sec}: a picture or the library version list"
    hand = next((t for lo, hi, t in HAND if lo <= at < hi), None)
    if hand:
        return "firm", "by hand: " + hand
    if sec in CODE:
        if code.in_data(at) or code.table_at(at):
            return "firm", "inside a proven data table"
        i = code.covering(at)
        if i is None:
            return "open", f"in {sec}, in bytes not reached"
        m = f"{code.ins[i][1]} {code.ins[i][2]}"
        if re.search(rf"(?<![0-9a-fx]){va:#x}(?![0-9a-f])", m):
            return "open", f"operand of {i:#x} {m}"
        return "firm", f"bytes across {i:#x} {m}"
    if text_at(img, at):
        return "firm", "letters of a text string"
    w = [img.u32(at + 4 * k) or 0 for k in range(-4, 5)]
    if va & 0xFFFF == 0x2078 and w[5] == 0 and not any(img.u32(at + 4 + 16 * k) for k in range(va >> 16)):
        return "firm", f"vertex shader header: {va >> 16} instructions follow"
    near = w[2:4] + w[5:7]
    if w[3] == va - 1 and w[5] == va + 1:
        return "firm", "one of a run of counted numbers"
    if sum(bool(img.code(v) and code.inside[v]) for v in near) >= 2:
        return "likely", "in a table whose neighbours are not code addresses"
    if at % 4:
        return "likely", f"unaligned in {sec}; the compiler aligns stored pointers"
    return "open", f"aligned in {sec}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=MAIN)
    ap.add_argument("--out")
    ap.add_argument("--show", nargs="*", default=[])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    img, code, spots, method, ends, listed, gen, callers, loops, where, emitted = classify(a)
    fails = []
    show = {int(x, 16) for x in a.show}

    # The tool's own footing.
    if emitted != listed["emitted"]:
        fails.append(f"{emitted} guesses in the C, {listed['emitted']} in flag_fallbacks.json: not the same build")
    if {(s["function"], s["cond"]) for s in listed["sites"]} - {(f, c) for f, v in gen.items() for c, _ in v}:
        fails.append("a listed site is not in the generated C")
    if code.into_data:
        fails.append(f"reached code runs into a data range: {code.into_data[:3]}")
    for lo, hi, what, readers in DATA:
        for va, text in readers.items():
            if " ".join(code.ins.get(va, (0, "", ""))[1:]) != text:
                fails.append(f"reader {va:#x} is not `{text}` in reached code")

    va_of = lambda fn: int(fn[4:], 16)
    table_targets = {t for t, k in code.pred.items() if any(x[1] == "table" for x in k)}
    ours = set()                       # translated functions our own C files call by name
    for g in glob.glob(os.path.join(a.root, "src", "*.c")):
        ours |= set(CALL.findall(open(g, encoding="utf-8", errors="replace").read()))
    starts = {fn for fn in where if va_of(fn) in code.roots or va_of(fn) in table_targets or fn in ours}
    rows = []
    for s in listed["sites"]:
        va, fn, cond = int(s["address"], 16), s["function"], s["cond"]
        row = {"address": f"0x{va:06X}", "cond": cond, "function": fn, "copies": s["bodies"]}
        rows.append(row)
        ins = code.decode(va)
        t = code.table_at(va)
        data = next((d for d in DATA if d[0] <= va < d[1]), None)
        if any(p <= va < q for p, q in spots):
            row.update(cls="gone", rule="spot", why="inside a range of config/data_spots.json: no longer translated")
            continue
        if data:
            row.update(cls="right", rule="data", why=data[2])
            continue
        if t:
            row.update(cls="right", rule="switch table", why=f"bytes of the jump table {t[0]:#x} read by {t[1]:#x}")
            continue
        if ins and re.fullmatch(r"0x[0-9a-f]+", ins[3]) and int(ins[3], 16) == va + ins[1]:
            row.update(cls="right", rule="no effect", why="the branch goes to the next instruction")
            continue
        # Who can enter this translated copy? Walk its callers in the generated C back to real starts.
        via, todo = {fn: None}, deque([fn])
        while todo:
            f = todo.popleft()
            for c in sorted(callers.get(f, ())):
                if c not in via:
                    via[c] = f
                    todo.append(c)
        live = next((f for f in via if f in starts), None)
        need = NEEDS[cond_of(cond)].split()
        sets = code.setters(va, need) if va in code.ins else {("unknown: not in reached code", "")}
        row["set_by"] = sorted({f"{x:#x} {code.ins[x][1]} {code.ins[x][2]}" if isinstance(x, int) else x for x, _ in sets})
        copies = [(f, at, *explain(img, code, at, sec, va_of(f))) for f in via for at, sec in img.dwords(va_of(f))]
        row["copies_of_address"] = [f"{f} at {at:#x}: {k}: {w}" for f, at, k, w in copies]
        if live:
            path = [live]
            while via[path[-1]]:
                path.append(via[path[-1]])
            known = not any(x.startswith("unknown") or x.startswith("undef") for x in row["set_by"])
            row.update(cls="wrong" if known else "not proven", rule="entered with live flags", why=" > ".join(path))
        elif all(k == "firm" for _, _, k, _ in copies):
            row.update(cls="right", rule="never entered",
                       why=f"no start leads to this copy; {len(copies)} stored look-alikes are all something else")
        else:
            row.update(cls="not proven", rule="look-alike pointer",
                       why="; ".join(f"{at:#x} {w}" for _, at, k, w in copies if k != "firm"))

    # Places the 552 do not show: flags read right after a call, or at the start of a translated piece.
    known = {int(r["address"], 16) for r in rows}
    hidden = {}
    points = {va + code.ins[va][0] for va in code.ins if code.ins[va][1] == "call"} | set(code.calls)
    for p in points | {va_of(f) for f in where}:
        for r in code.first_reader(p):
            if r not in known:
                hidden[r] = p
    for r in hidden:
        m = code.ins[r][1]
        sets = code.setters(r, NEEDS[cond_of(m)].split() if cond_of(m) else READS[m].split())
        hidden[r] = (m, sorted({f"{x:#x} {code.ins[x][1]}" if isinstance(x, int) else x for x, _ in sets}))

    n = Counter(r["cls"] for r in rows)
    rules = Counter((r["cls"], r["rule"]) for r in rows)
    print(f"reached original code: {len(code.ins)} instructions from {len(code.roots)} starts, "
          f"{len(code.overlaps)} overlaps; flags taken from capstone: {dict(code.odd)}")
    print(f"guesses in the generated C: {emitted}, at {len(rows)} places; {n['gone']} are already removed data, "
          f"{len(rows) - n['gone']} left")
    for (c, r), k in sorted(rules.items()):
        print(f"  {c:11} {k:4}  {r}")
    for r in rows:
        if r["cls"] in ("wrong", "not proven") or int(r["address"], 16) in show:
            print(f"\n{r['address']} {r['cond']} {r['function']}: {r['cls']} ({r['rule']})\n  {r['why']}")
            for x in r.get("set_by", ()):
                print("  flags set by:", x)
            if int(r["address"], 16) in show:
                for x in r.get("copies_of_address", ()):
                    print("  ", x)
    print(f"\nnot in the list: {len(hidden)} reached places read flags across a call or a split")
    for r, (m, sets) in sorted(hidden.items()):
        print(f"  {r:#x} {m}: set by {sets}")
    print(f"not in the list: {len(loops)} loopne guesses, in {sorted({f for f, _ in loops})}, "
          f"{'all in proven data' if all(code.in_data(va_of(f)) for f, _ in loops) else 'NOT all in data'}")
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        json.dump({"rows": rows, "hidden": {f"{k:#x}": v for k, v in hidden.items()}},
                  open(os.path.join(a.out, "flag_sites.json"), "w"), indent=1)
        with open(os.path.join(a.out, "flag_sites.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["address", "cond", "function", "class", "rule", "why"])
            w.writerows([r["address"], r["cond"], r["function"], r["cls"], r["rule"], r["why"]] for r in rows)
    got = {f"{c} / {r}": k for (c, r), k in sorted(rules.items())}
    if a.check and (got != EXPECT or sorted(hidden) != EXPECT_HIDDEN):
        fails.append(f"totals changed: {got}, hidden {[hex(x) for x in sorted(hidden)]}")
    fixed = sum(open(g, encoding="utf-8").read().count(FIXED_NOTE)
                for g in glob.glob(os.path.join(a.root, "src", "recomp", "gen", "recomp_*.c")))
    print(f"of those, {fixed} have their real condition from patch_flag_spots.py")
    if a.check and fixed != len(EXPECT_HIDDEN):
        fails.append(f"{fixed} branches carry the patch_flag_spots.py condition, not {len(EXPECT_HIDDEN)}")
    for f in fails:
        print("FAIL:", f)
    sys.exit(bool(fails))


if __name__ == "__main__":
    main()
