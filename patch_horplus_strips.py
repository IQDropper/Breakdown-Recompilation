"""patch_horplus_strips.py - idempotent. Hor+: a quad that reads a render target is a full-screen pass only if it covers
the frame's width (load-end wipe and "NOW LOADING" glitches with the wide view, Foster 2026-11-27).

Hor+ puts the unsqueezed mapping back for a depth-test-off draw of at most 8 indices that samples a render target,
taking it for a full-screen pass over the frame. Breakdown's load-end wipe draws many narrow vertical strips cut from
a picture of the new room, and the loading text effect draws letter-sized quads the same way. Unsqueezed, each strip
landed at the wrong place: slices of the corridor piled up from the edges, "NOW LOADING" overlapped itself (seen
running 2026-12-29 with RECOMP_HORPLUS=16:9 only; 60 FPS not needed; clean with the wide view off). Now the game's
vertex program runs on the CPU for the draw's corners (at most 8, the interpreter in nv2a_vsh_cpu.c), and only a quad at least 90% of the frame wide counts as full-screen;
narrower ones stay squeezed and cut at the 4:3 box like other 2D. RECOMP_HP_LOG=1 logs each new width seen.
The loading screen also redraws the previous frame as a whole-width quad WITH depth test on (Foster 2026-12-30: letters
drifting inward as trails); it was squeezed every frame because the rule only looked at depth-test-off quads. Now
whole width is enough, depth test on or off; narrow depth-tested quads (shadow decals) stay squeezed.
Needs patch_d3d11_horplus.py."""
import io
import os
import pathlib

ROOT = pathlib.Path(os.environ.get("BREAKDOWN_ROOT") or pathlib.Path(__file__).resolve().parent)
P = ROOT / "external" / "xboxrecomp" / "src" / "d3d" / "nv2a_pb_d3d11.c"
MARK = "[horplus-strips]"
s = io.open(P, encoding="utf-8", newline="").read()
if MARK in s:
    print("already patched")
    raise SystemExit
if "[d3d11-horplus]" not in s:
    raise SystemExit("run patch_d3d11_horplus.py first")
nl = "\r\n" if "\r\n" in s else "\n"


def sub(old, new, what):
    global s
    if s.count(old) != 1 and s.count(old.replace("\n", nl)) == 1:
        old, new = old.replace("\n", nl), new.replace("\n", nl)
    assert s.count(old) == 1, what
    s = s.replace(old, new, 1)


HELPER = '''
/* ''' + MARK + ''' 1 when the draw's corners, run through its own vertex program on the CPU, span at least 90% of the
 * target's width in surface pixels (a full-screen pass). Positions as input are often -1..1 and say nothing. */
static int hp_covers_frame(const struct nv2a_pb_draw *d, UINT w)
{
    static int lg = -1;
    static int seen[64], nseen;
    const struct nv2a_pb_vsh *v = nv2a_pb_vsh_state();
    float lo = 1e30f, hi = -1e30f;
    uint32_t k;
    int got = 0, q, b;
    for (k = 0; k < d->idx_count && k < 8; k++) {
        float in[NV2A_VSH_INPUTS][4];
        Nv2aVshOut o;
        int i;
        memset(in, 0, sizeof in);
        for (i = 0; i < NV2A_VSH_INPUTS && i < NV2A_VS_MAX_INPUTS; i++)
            if (!(d->attr[i].size && d->attr[i].stride) || !fetch(d, &d->attr[i], d->idx[k], in[i]))
                memcpy(in[i], v->inl[i], 16);
        nv2a_vsh_run((const uint32_t (*)[4])v->prog, v->start, (float (*)[4])v->c, 0,
                     (const float (*)[4])in, &o);
        if (o.o[0][0] < lo) lo = o.o[0][0];
        if (o.o[0][0] > hi) hi = o.o[0][0];
        got = 1;
    }
    if (!got)
        return 1;
    if (lg < 0)
        lg = getenv("RECOMP_HP_LOG") != NULL;
    b = (int)(hi - lo);
    if (lg && nseen < 64) {
        for (q = 0; q < nseen && seen[q] != b; q++)
            ;
        if (q == nseen) {
            seen[nseen++] = b;
            fprintf(stderr, LOGP "hor+ RT quad: x %.1f..%.1f of %u -> %s\\n", (double)lo, (double)hi, (unsigned)w,
                    hi - lo >= 0.9f * (float)w ? "full-screen" : "strip, kept squeezed");
        }
    }
    return hi - lo >= 0.9f * (float)w;
}
'''

# helper after fetch(): insert before the first function that follows fetch's closing brace
i = s.index("static int fetch(const struct nv2a_pb_draw *d, const VertexAttr *a,")
import re
j = re.compile(r"\n\}\r?\n").search(s, i).end()
s = s[:j] + HELPER.replace("\n", nl) + s[j:]

sub("            if (s_hp_sq && !v->depth_enable && d->idx_count <= 8\n"
    "                    && (s_stage_rt[0] || s_stage_rt[1] || s_stage_rt[2] || s_stage_rt[3])) {\n",
    "            if (s_hp_sq && d->idx_count <= 8   /* " + MARK + " depth test on or off */\n"
    "                    && (s_stage_rt[0] || s_stage_rt[1] || s_stage_rt[2] || s_stage_rt[3])\n"
    "                    && hp_covers_frame(d, rt->w)) {   /* " + MARK + " */\n",
    "unsqueeze")
io.open(P, "w", encoding="utf-8", newline="").write(s)
print("patched")
