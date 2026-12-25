"""patch_shadow_depth.py - idempotent. D3D11 backend: the game's cast shadows (shadow buffers) are drawn.

Breakdown renders its shadow casters depth-only into 512x512 buffers (zeta 0x01000000, 0x01080000, 0x01100000) and
then draws a wall/floor shadow pass (vertex program 0ab0920c) and an object shadow pass (fbec42bf) whose texture
stages read those depth buffers (texture format 0x2C, D16). On the console such a stage does not return the depth: it
returns 1 or 0, the result of comparing the stored depth with the pixel's own depth from the light
(SET_SHADOW_DEPTH_FUNC, method 0x1E6C). Three things were missing, so both passes changed 0 pixels:

1. a depth buffer could not be bound as a texture (only colour targets were looked up; the stage fell through to
   the texture decoder, which does not know format 0x2C and bound the 1x1 magenta "format not decoded" texel);
2. method 0x1E6C was dropped, so the compare function the game sets was never known;
3. the pixel shader had no depth compare.

Now: depth buffers are created typeless (D32_FLOAT_S8X24 for depth, R32_FLOAT_X8X24 to read), a stage with a depth
format whose address is a depth buffer's binds it, and the combiner shader compares as xemu does
(hw/xbox/nv2a/pgraph/glsl/psh.c, psh_append_shadowmap): `stored FUNC r/q` for PROJECT3D stages, `stored FUNC 0` for
PROJECT2D, NEVER reads 0 and ALWAYS reads 1, in all four channels. With a linear filter the four nearest compare
results are blended (what the GeForce3-class hardware does for shadow buffers); with a point filter, one.

RECOMP_SHADOW_DEPTH=0 turns the texture binding off again for A/B (the old magenta texel, no shadows);
RECOMP_SHADOW_DEPTH=blink switches it off and on every 120 presented frames, for before/after pictures of one view.
"[shadow-depth]" lines on stderr say, for the first draws and each new combination, which compare function was in
force at the draw itself."""
import io
import os
import pathlib

ROOT = pathlib.Path(os.environ.get("BREAKDOWN_ROOT") or pathlib.Path(__file__).resolve().parent)
SRC = ROOT / "external" / "xboxrecomp" / "src"
MARK = "[shadow-depth]"


def load(p):
    return io.open(p, encoding="utf-8", newline="").read()


def save(p, s):
    io.open(p, "w", encoding="utf-8", newline="").write(s)


def sub(s, old, new, what, nl):
    old = old.replace("\n", nl)
    new = new.replace("\n", nl)
    assert s.count(old) == 1, what + ": anchor found %d times" % s.count(old)
    return s.replace(old, new, 1)


files = {n: SRC / p for n, p in {
    "state": "kernel/nv2a_pb_state.h",
    "exec": "kernel/nv2a_pb_exec.c",
    "d3d": "d3d/nv2a_pb_d3d11.c",
    "hlsl": "d3d/d3d8_combiners_hlsl.c",
}.items()}
text = {n: load(p) for n, p in files.items()}
if all(MARK in t for t in text.values()):
    print("already patched")
    raise SystemExit
assert not any(MARK in t for t in text.values()), "half patched: restore the toolkit files first"
NL = {n: ("\r\n" if "\r\n" in t else "\n") for n, t in text.items()}

# ---- 1. the state: the compare function as the title last set it ---------------------------------------------
s = text["state"]
s = sub(s, "    uint32_t atest_func, atest_ref;\n",
        "    uint32_t atest_func, atest_ref;\n"
        "    uint32_t shadow_func;               /* " + MARK + " SET_SHADOW_DEPTH_FUNC: 0 NEVER .. 7 ALWAYS */\n"
        "    uint32_t shadow_func_raw, shadow_func_sets;   /* as written; how often */\n",
        "state", NL["state"])
text["state"] = s

# ---- 2. the method ------------------------------------------------------------------------------------------
s = text["exec"]
s = sub(s, "    case NV097_SET_ALPHA_FUNC_M:        s_vsh.atest_func = param;       return 1;\n",
        "    case NV097_SET_ALPHA_FUNC_M:        s_vsh.atest_func = param;       return 1;\n"
        "    case 0x1E6C: /* " + MARK + " NV097_SET_SHADOW_DEPTH_FUNC: 0..7, or D3D's 0x200..0x207 */\n"
        "        s_vsh.shadow_func_raw = param;\n"
        "        s_vsh.shadow_func = param & 7u;\n"
        "        s_vsh.shadow_func_sets++;\n"
        "        return 1;\n",
        "exec", NL["exec"])
text["exec"] = s

# ---- 3. the D3D11 backend -----------------------------------------------------------------------------------
s = text["d3d"]
nl = NL["d3d"]
s = sub(s, "    ID3D11DepthStencilView *dsv;\n    uint64_t                last_use;\n} DepthTarget;\n",
        "    ID3D11DepthStencilView *dsv;\n"
        "    ID3D11ShaderResourceView *srv;      /* " + MARK + " the depth half as a texture, made lazily */\n"
        "    uint64_t                last_use;\n} DepthTarget;\n", "DepthTarget", nl)
s = sub(s, "        ID3D11DepthStencilView_Release(e->dsv);\n        ID3D11Texture2D_Release(e->tex);\n",
        "        if (e->srv) ID3D11ShaderResourceView_Release(e->srv);   /* " + MARK + " */\n"
        "        ID3D11DepthStencilView_Release(e->dsv);\n        ID3D11Texture2D_Release(e->tex);\n",
        "evict", nl)
s = sub(s, "        ID3D11DepthStencilView_Release(d->dsv);\n        ID3D11Texture2D_Release(d->tex);\n",
        "        if (d->srv) ID3D11ShaderResourceView_Release(d->srv);   /* " + MARK + " */\n"
        "        ID3D11DepthStencilView_Release(d->dsv);\n        ID3D11Texture2D_Release(d->tex);\n",
        "scale_drop", nl)
s = sub(s, "    td.Format = DXGI_FORMAT_D32_FLOAT_S8X24_UINT;\n    td.SampleDesc.Count = 1;\n"
           "    td.Usage = D3D11_USAGE_DEFAULT;\n    td.BindFlags = D3D11_BIND_DEPTH_STENCIL;\n"
           "    if (FAILED(ID3D11Device_CreateTexture2D(s_dev, &td, NULL, &e->tex)))\n        return NULL;\n"
           "    if (FAILED(ID3D11Device_CreateDepthStencilView(s_dev, (ID3D11Resource *)e->tex,\n"
           "                                                   NULL, &e->dsv))) {\n",
        "    /* " + MARK + " typeless, so the depth half can also be read as a texture (shadow buffers). */\n"
        "    td.Format = DXGI_FORMAT_R32G8X24_TYPELESS;\n    td.SampleDesc.Count = 1;\n"
        "    td.Usage = D3D11_USAGE_DEFAULT;\n"
        "    td.BindFlags = D3D11_BIND_DEPTH_STENCIL | D3D11_BIND_SHADER_RESOURCE;\n"
        "    if (FAILED(ID3D11Device_CreateTexture2D(s_dev, &td, NULL, &e->tex)))\n        return NULL;\n"
        "    {\n"
        "        D3D11_DEPTH_STENCIL_VIEW_DESC dvd;\n"
        "        memset(&dvd, 0, sizeof dvd);\n"
        "        dvd.Format = DXGI_FORMAT_D32_FLOAT_S8X24_UINT;\n"
        "        dvd.ViewDimension = D3D11_DSV_DIMENSION_TEXTURE2D;\n"
        "        if (SUCCEEDED(ID3D11Device_CreateDepthStencilView(s_dev, (ID3D11Resource *)e->tex,\n"
        "                                                          &dvd, &e->dsv)))\n"
        "            goto shadow_depth_dsv_ok;\n"
        "    }\n"
        "    {\n",
        "depth_target create", nl)
s = sub(s, "    /* The CPU path starts its buffer at the far plane, stencil 0. */\n"
           "    ID3D11DeviceContext_ClearDepthStencilView(s_ctx, e->dsv,\n",
        "shadow_depth_dsv_ok:\n"
        "    /* The CPU path starts its buffer at the far plane, stencil 0. */\n"
        "    ID3D11DeviceContext_ClearDepthStencilView(s_ctx, e->dsv,\n", "dsv label", nl)

# The lookup, before rt_texture()'s helper block (rt_self_copy/rt_sub_copy sit above it; any place before
# setup_pixel and after s_dt works).
s = sub(s, "/* The combiner state of the batch being drawn (for the trace), and whether\n",
        "/* " + MARK + " A stage whose format is a depth format and whose address is a depth buffer's reads that\n"
        " * buffer: the stage then returns the result of the shadow compare, not a colour. Not the buffer being\n"
        " * drawn into (D3D11 cannot read and depth-test one buffer at once; the console read stale memory). */\n"
        "static int shadow_depth_format(uint32_t color)\n"
        "{\n"
        "    return color >= 0x2A && color <= 0x31;   /* D24S8, F24S8, D16, F16 and their linear twins */\n"
        "}\n"
        "\n"
        "static float shadow_depth_max(uint32_t color)\n"
        "{\n"
        "    return color == 0x2A || color == 0x2B || color == 0x2E || color == 0x2F ? 16777215.0f : 65535.0f;\n"
        "}\n"
        "\n"
        "static DepthTarget *shadow_depth_texture(const Stage *t)\n"
        "{\n"
        "    static int off = -1;\n"
        "    DepthTarget *best = NULL;\n"
        "    uint32_t cur = nv2a_pb_vsh_state()->zeta_offset;\n"
        "    int i;\n"
        "\n"
        "    if (off < 0) {   /* 0 on, 1 off, 2 blink: off and on by turns, 120 presented frames each */\n"
        "        const char *e = getenv(\"RECOMP_SHADOW_DEPTH\");\n"
        "        off = e && e[0] == '0' ? 1 : e && !strcmp(e, \"blink\") ? 2 : 0;\n"
        "        if (off)\n"
        "            fprintf(stderr, LOGP \"" + MARK + " RECOMP_SHADOW_DEPTH=%s: depth textures are %s\\n\", e,\n"
        "                    off == 1 ? \"not bound\" : \"bound in every other block of 120 frames\");\n"
        "    }\n"
        "    if (off == 2) {\n"
        "        static int was = -1;\n"
        "        int now = (int)((s_presents / 120u) & 1u);\n"
        "        if (now != was) {\n"
        "            was = now;\n"
        "            fprintf(stderr, LOGP \"" + MARK + " blink: shadows %s from frame %llu\\n\", now ? \"OFF\" : \"ON\",\n"
        "                    (unsigned long long)s_presents);\n"
        "        }\n"
        "        if (now)\n"
        "            return NULL;\n"
        "    }\n"
        "    if (off == 1 || !t->offset || !shadow_depth_format(t->color))\n"
        "        return NULL;\n"
        "    for (i = 0; i < DT_MAX; i++) {\n"
        "        DepthTarget *d = &s_dt[i];\n"
        "        /* Low 27 bits: the same memory through either window. */\n"
        "        if (!d->tex || ((d->zeta ^ t->offset) & 0x07FFFFFFu))\n"
        "            continue;\n"
        "        if (!((d->zeta ^ cur) & 0x07FFFFFFu) && s_om_known && s_om_dsv == d->dsv)\n"
        "            continue;\n"
        "        if (!best || d->last_use > best->last_use)\n"
        "            best = d;\n"
        "    }\n"
        "    if (best && !best->srv) {\n"
        "        D3D11_SHADER_RESOURCE_VIEW_DESC sd;\n"
        "        memset(&sd, 0, sizeof sd);\n"
        "        sd.Format = DXGI_FORMAT_R32_FLOAT_X8X24_TYPELESS;\n"
        "        sd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;\n"
        "        sd.Texture2D.MipLevels = 1;\n"
        "        if (FAILED(ID3D11Device_CreateShaderResourceView(s_dev, (ID3D11Resource *)best->tex, &sd,\n"
        "                                                         &best->srv)))\n"
        "            return NULL;\n"
        "    }\n"
        "    return best;\n"
        "}\n"
        "\n"
        "/* Said for the first draws and for each new combination: what was in force AT the draw. */\n"
        "static uint32_t s_shadow_prog;   /* the vertex program of the batch being set up */\n"
        "static void shadow_depth_say(int n, const Stage *t, const DepthTarget *d, int linear)\n"
        "{\n"
        "    static uint32_t seen[64];\n"
        "    static int nseen;\n"
        "    const struct nv2a_pb_vsh *v = nv2a_pb_vsh_state();\n"
        "    uint32_t key = (uint32_t)n | (uint32_t)t->mode << 2 | v->shadow_func << 7 | (t->color & 0xFF) << 10\n"
        "                 | (uint32_t)linear << 18 | (uint32_t)((d->zeta >> 16) & 0x1FFF) << 19;\n"
        "    int i;\n"
        "    for (i = 0; i < nseen; i++)\n"
        "        if (seen[i] == key)\n"
        "            return;\n"
        "    if (nseen < 64)\n"
        "        seen[nseen++] = key;\n"
        "    fprintf(stderr, LOGP \"" + MARK + " stage %d mode %d (program's %d) format 0x%02X at 0x%08X reads depth buffer\"\n"
        "            \" 0x%08X %ux%u; compare func %u (as written 0x%X, set %u times so far); filter %s; program %08X\\n\",\n"
        "            n, t->mode, t->raw_mode, t->color, t->offset, d->zeta, d->w, d->h, v->shadow_func,\n"
        "            v->shadow_func_raw, v->shadow_func_sets, linear ? \"linear (4 compares blended)\" : \"point\",\n"
        "            s_shadow_prog);\n"
        "}\n"
        "\n"
        "/* The combiner state of the batch being drawn (for the trace), and whether\n",
        "lookup", nl)

s = sub(s, "        RenderTarget *src = (t->mode && t->mode != 4) ? rt_texture(t) : NULL;\n"
           "        s_stage_rt[n] = src;\n"
           "        s_stage_src[n] = !t->mode ? \"none\" : t->mode == 4 ? \"passthru\" : \"cache\";\n"
           "        if (src) {\n",
        "        DepthTarget *sdt = (t->mode && t->mode != 4) ? shadow_depth_texture(t) : NULL;   /* " + MARK + " */\n"
        "        RenderTarget *src = (!sdt && t->mode && t->mode != 4) ? rt_texture(t) : NULL;\n"
        "        s_stage_rt[n] = src;\n"
        "        s_stage_src[n] = !t->mode ? \"none\" : t->mode == 4 ? \"passthru\" : \"cache\";\n"
        "        if (sdt) {\n"
        "            /* z: 1 + compare func, + 8 for a linear filter, + 16 / + 32 for a border address mode in\n"
        "             * u / v (outside the buffer reads the far plane); w: 1 / the format's largest depth.\n"
        "             * xy: the swizzled depth formats (0x2A..0x2D) take 0..1 coordinates, whatever the stage's\n"
        "             * stale IMAGE_RECT says (the toolkit's size table does not know them); the linear ones\n"
        "             * (0x2E..0x31) take texels of the buffer. */\n"
        "            int lin = filter_linear(t->filter, 1);\n"
        "            s_stage_src[n] = \"depth-buffer(shadow compare)\";\n"
        "            (void)scaled;\n"
        "            pc.tex_scale[n][0] = t->color >= 0x2E ? 1.0f / (float)sdt->w : 1.0f;\n"
        "            pc.tex_scale[n][1] = t->color >= 0x2E ? 1.0f / (float)sdt->h : 1.0f;\n"
        "            pc.tex_scale[n][2] = (float)(1u + (v->shadow_func & 7u) + (lin ? 8u : 0u)\n"
        "                                         + ((t->addr_u & 0xF) == 4 ? 16u : 0u)\n"
        "                                         + ((t->addr_v & 0xF) == 4 ? 32u : 0u));\n"
        "            pc.tex_scale[n][3] = 1.0f / shadow_depth_max(t->color);\n"
        "            srv[n] = sdt->srv;\n"
        "            shadow_depth_say(n, t, sdt, lin);\n"
        "            textured = 1;\n"
        "        } else if (src) {\n",
        "setup_pixel", nl)
s = sub(s, "            ps = setup_pixel();\n",
        "            s_shadow_prog = d->program ? vs->hash : 0u;   /* " + MARK + " */\n"
        "            ps = setup_pixel();\n", "on_draw", nl)
text["d3d"] = s

# ---- 4. the combiner shader ---------------------------------------------------------------------------------
s = text["hlsl"]
nl = NL["hlsl"]
s = sub(s, "    EMIT(\"%s\", s_rc_helpers);\n",
        "    EMIT(\"%s\", s_rc_helpers);\n"
        "    /* " + MARK + " A stage bound to a depth buffer (tex_scale.z != 0: 1 + func, + 8 linear; .w: 1 / max\n"
        "     * depth) returns the compare, as xemu's psh_append_shadowmap: stored FUNC r/q (PROJECT3D) or\n"
        "     * stored FUNC 0 (other modes); NEVER 0, ALWAYS 1. */\n"
        "    EMIT(\"float shadow_tap(Texture2D t, int2 p, int2 sz, float r, uint code) {\\n\"\n"
        "         \"    uint f = code & 7u;\\n\"\n"
        "         \"    bool edge = ((code & 16u) != 0u && (p.x < 0 || p.x >= sz.x))\\n\"\n"
        "         \"            || ((code & 32u) != 0u && (p.y < 0 || p.y >= sz.y));\\n\"\n"
        "         \"    float d = edge ? 1.0 : t.Load(int3(clamp(p, int2(0, 0), sz - 1), 0)).r;\\n\"\n"
        "         \"    bool b = f == 1u ? d < r : f == 2u ? d == r : f == 3u ? d <= r\\n\"\n"
        "         \"           : f == 4u ? d > r : f == 5u ? d != r : d >= r;\\n\"\n"
        "         \"    return b ? 1.0 : 0.0;\\n\"\n"
        "         \"}\\n\"\n"
        "         \"float4 shadow_cmp(Texture2D t, float4 tc, float4 sc, uint mode) {\\n\"\n"
        "         \"    uint code = (uint)(sc.z + 0.5) - 1u, f = code & 7u;\\n\"\n"
        "         \"    if (f == 0u) return 0.0;\\n\"\n"
        "         \"    if (f == 7u) return 1.0;\\n\"\n"
        "         \"    float q = tc.w != 0.0 ? tc.w : 1.0;\\n\"\n"
        "         \"    float r = mode == 2u ? saturate(tc.z / q * sc.w) : 0.0;\\n\"\n"
        "         \"    uint w, h; t.GetDimensions(w, h);\\n\"\n"
        "         \"    int2 sz = int2(w, h);\\n\"\n"
        "         \"    float2 st = tc.xy / q * sc.xy * float2(w, h);\\n\"\n"
        "         \"    if ((code & 8u) == 0u) return shadow_tap(t, int2(floor(st)), sz, r, code);\\n\"\n"
        "         \"    st -= 0.5;\\n\"\n"
        "         \"    float2 fl = floor(st), fr = st - fl;\\n\"\n"
        "         \"    int2 p = int2(fl);\\n\"\n"
        "         \"    float a = lerp(shadow_tap(t, p, sz, r, code), shadow_tap(t, p + int2(1, 0), sz, r, code), fr.x);\\n\"\n"
        "         \"    float b = lerp(shadow_tap(t, p + int2(0, 1), sz, r, code),\\n\"\n"
        "         \"                   shadow_tap(t, p + int2(1, 1), sz, r, code), fr.x);\\n\"\n"
        "         \"    return lerp(a, b, fr.y);\\n\"\n"
        "         \"}\\n\");\n",
        "hlsl helpers", nl)
s = sub(s, "            EMIT(\"        x%d = tex%d.Sample(samp%d, uv * tex_scale[%d].xy);\\n\",\n"
           "                 8 + i, i, i, i);\n",
        "            EMIT(\"        x%d = tex%d.Sample(samp%d, uv * tex_scale[%d].xy);\\n\",\n"
        "                 8 + i, i, i, i);\n"
        "            EMIT(\"        if (tex_scale[%d].z != 0.0)\"   /* " + MARK + " */\n"
        "                 \" x%d = shadow_cmp(tex%d, i.tc%d, tex_scale[%d], tex_mode[%d]);\\n\",\n"
        "                 i, 8 + i, i, i, i, i);\n",
        "hlsl stage", nl)
text["hlsl"] = s

for n, p in files.items():
    save(p, text[n])
print("patched: cast shadows (depth buffers as textures, SET_SHADOW_DEPTH_FUNC, shadow compare)")
