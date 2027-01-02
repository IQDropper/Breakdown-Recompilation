"""patch_flag_spots.py - toolkit fix (P3.4a): two branches that use flags set inside the function they just called.

The translator forgets the CPU flags at a call, which is right for normal code. Two hand-written C library routines
(pow and arc cosine) break that rule: a small helper checks a number for infinity / not-a-number, returns with the
answer in the flags, and the caller branches on it. The translator then used a flag that is never set (0x1B0A42), or
an older compare from before the call (0x1B01A7). See docs/research/flag_sites.md.

Both helpers leave eax so that the lost flag can be worked out from it, on every exit:
  0x1B2DD0 / 0x1B2D8D: eax = high word & 0x7FF00000, compared with 0x7FF00000. Different: return with that eax
  (branch not taken). Equal: eax = the full high word, equal flag still set (branch taken). Nothing between the
  helper's return and the branch changes eax.
So "equal" is exactly (eax & 0x7FF00000) == 0x7FF00000 at both branches.

Idempotent. Run from the game root after `breakdown setup`; then `breakdown recomp`, `breakdown build`."""
import os
import pathlib
import sys

ROOT = pathlib.Path(os.environ.get('BREAKDOWN_ROOT') or pathlib.Path(__file__).resolve().parent)
P = ROOT / 'external' / 'xboxrecomp' / 'tools' / 'recomp' / 'lifter.py'

EDITS = [
    ('def lift_basic_block(lifter, bb, flag_state=None):\n',
     '''# patch_flag_spots.py: je branches whose flags come out of the helper just called, as an expression on eax.
FLAG_SPOTS = {
    0x001B01A7: "((eax & 0x7FF00000u) == 0x7FF00000u)",  # pow, after 0x1B2D8D
    0x001B0A42: "((eax & 0x7FF00000u) == 0x7FF00000u)",  # arc cosine, after 0x1B2DD0
}


def lift_basic_block(lifter, bb, flag_state=None):
'''),
    ('''        # Check if this instruction uses flags (jcc, setcc, cmovcc)
        if curr.is_cond_jump and last_flag_setter:
''',
     '''        if curr.address in FLAG_SPOTS and curr.mnemonic == "je":  # patch_flag_spots.py
            stmts.append(_emit_cond_goto(FLAG_SPOTS[curr.address], "je", "flags from the helper call",
                                         curr.jump_target, lifter))
            i += 1
            continue

        # Check if this instruction uses flags (jcc, setcc, cmovcc)
        if curr.is_cond_jump and last_flag_setter:
'''),
]

s = P.read_text(encoding='utf-8')
todo = [(old, new) for old, new in EDITS if new not in s]
if not todo:
    print('lifter.py: already patched')
    sys.exit(0)
for old, new in todo:
    if s.count(old) != 1:
        sys.exit('lifter.py: toolkit changed, patch by hand (anchor not found once): %r' % old[:60])
    s = s.replace(old, new)
P.write_text(s, encoding='utf-8')
print('lifter.py: patched (%d of %d edits)' % (len(todo), len(EDITS)))
