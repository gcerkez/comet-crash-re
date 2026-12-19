"""Fuse job 1C9680's two transform blocks in the local lift only."""
import re
import sys
from pathlib import Path

from patch_job188300_scan import body_of, is_noise, localize, regs

PREFIX = "spu_job_001C9680_spu_func_"
MARKER = "/* CC 1C9680 transform */"


def generate(src):
    first = body_of(src, PREFIX + "00000200")
    second = body_of(src, PREFIX + "0000029C")
    if (first[-1] != "{ SPU_DIRECT(ctx, 0x29C, " + PREFIX + "0000029C); }"
            or second[-2:] != ["if (ctx->gpr[4]._u16[0] == 0) { SPU_DIRECT(ctx, 0x200, "
                               + PREFIX + "00000200); }", "SPU_RET(ctx);"]):
        raise ValueError("Unexpected 1C9680 loop branches")
    lines = [s for s in first[:-1] + second[:-2] if not is_noise(s)]
    used, written = regs(lines)
    init = []
    finish = [f"    ctx->gpr[{i}] = r{i};" for i in sorted(written)]
    # The range guard makes matrix/input loads invariant across stores.
    # Keep all intermediate register results, but only publish final stores.
    loads, loop, stores = {}, [], {}
    # The aligned prologue builds lane broadcasts and insert masks.
    # Replace the general byte shuffle only for those exact selectors.
    splats = {"r24": 0, "r22": 1, "r21": 2, "r20": 3}
    inserts = {"r27": (32, 3)}
    bytes_only = set()
    for line in map(localize, lines):
        if line.startswith("spu_ls_write128("):
            stores[line.rsplit(", ", 1)[0]] = line
            continue
        if not re.fullmatch(r"r\d+ = spu_\w+\(.*\);", line):
            raise ValueError("Unexpected transform operation: " + line)
        reg, expr = line.split(" = ")
        if expr.startswith("spu_ls_read128("):
            if expr in loads:
                line = f"{reg} = {loads[expr]};"
            else:
                loads[expr] = reg
                if expr.startswith("spu_ls_read128(ctx, r18."):
                    init.append("    " + line)
                    continue
        if expr.startswith(("spu_cwd(r1,", "spu_chd(r1,")):
            init.append("    " + line)
            offset = int(expr.split(", ")[1].split(")")[0])
            inserts[reg] = (32, offset // 4) if "cwd" in expr else (16, (offset // 2) ^ 1)
        elif match := re.fullmatch(r"spu_shufb\((r\d+), (r\d+), (r\d+)\);", expr):
            a, b, mask = match.groups()
            if mask in splats and a == b:
                lane = splats[mask]
                loop.append(f"        for (int k=0; k<4; ++k) {reg}._u32[k] = {a}._u32[{lane}];")
            elif mask in inserts:
                width, lane = inserts[mask]
                loop.append(f"        {reg} = {b};")
                loop.append(f"        {reg}._u{width}[{lane}] = {a}._u{width}[0];")
            else:
                loop.append("        " + line)
        elif match := re.fullmatch(r"spu_cuflt\((r\d+), 155\);", expr):
            # A masked unsigned byte is exactly representable as float.
            a = match.group(1)
            if a not in bytes_only:
                raise ValueError("Expected a byte before unscaled conversion")
            loop.append(f"        for (int k=0; k<4; ++k) {reg}._f32[k] = (float){a}._u32[k];")
        else:
            if re.fullmatch(r"spu_andi\(r\d+, 255\);", expr):
                bytes_only.add(reg)
            loop.append("        " + line)
    if len(stores) != 3 or len(loads) != 7:
        raise ValueError("Unexpected transform memory layout")
    # All retained stores use the output cursor. Commit them just before
    # its increment, after reading the record and computing all fields.
    if loop[-1] != "        r16 = spu_ai(r16, 48);":
        raise ValueError("Unexpected output stride")
    loop[-1:-1] = ["        " + s for s in stores.values()]
    # Specializing shuffles removes some read-only mask registers.
    emitted = " ".join(init + loop)
    declarations = [f"    u128 r{i} = ctx->gpr[{i}];" for i in sorted(used)
                    if re.search(rf"\br{i}\b", emitted)]
    return "\n".join(declarations + init + ["    do {"] + loop +
                     ["    } while (!r4._u16[0]);"] + finish)


HELPERS = r"""
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static void cc_transform(spu_context *ctx)
{
@BODY@
}

static SPU_THREAD_LOCAL spu_context *cc_expected;
static SPU_THREAD_LOCAL int cc_pending;

static int cc_try_transform(spu_context *ctx)
{
    static SPU_THREAD_LOCAL int mode = -1;
    if (mode < 0) {
        const char *off = getenv("PS3_NO_JOB_OVERRIDE");
        const char *opt = getenv("CC_JOB1C9680_TRANSFORM");
        const char *check = getenv("CC_JOB1C9680_VERIFY");
        mode = (off && atoi(off)) || (opt && !atoi(opt)) ? 0 :
               (check && atoi(check) ? 2 : 1);
    }
    if (!mode || g_spu_ls_rdiag || g_spu_ls_wdiag) return 0;
    const uint32_t n = ctx->gpr[26]._u16[0];
    const uint32_t m = ctx->gpr[18]._u32[0];
    const uint32_t in = ctx->gpr[17]._u32[0];
    const uint32_t out = ctx->gpr[16]._u32[0];
    if (ctx->gpr[1]._u32[0] & 15) return 0;
    const u128 insert = spu_cwd_pos(12);
    if (memcmp(&insert, &ctx->gpr[27], sizeof(insert))) return 0;
    for (int i = 0; i < 4; ++i)
        if (ctx->gpr[24]._u32[i] != 0x00010203 || ctx->gpr[22]._u32[i] != 0x04050607 ||
            ctx->gpr[21]._u32[i] != 0x08090a0b || ctx->gpr[20]._u32[i] != 0x0c0d0e0f)
            return 0;
    if (!n || ctx->gpr[19]._u16[0] || ((m | in | out) & 15) ||
        m > SPU_LS_SIZE - 64 || in >= SPU_LS_SIZE || out >= SPU_LS_SIZE ||
        in + n*32 > SPU_LS_SIZE || out + n*48 > SPU_LS_SIZE ||
        (out < m + 64 && m < out + n*48) ||
        (out < in + n*32 && in < out + n*48)) return 0;
    if (mode == 1) {
        cc_transform(ctx);
        return 1;
    }
    /* Run the original blocks on the real context for verification. */
    if (!cc_expected) cc_expected = calloc(1, sizeof(*cc_expected));
    if (!cc_expected) return 0;
    cc_expected->ls = cc_expected->ls_store;
    memcpy(cc_expected->ls, ctx->ls, SPU_LS_SIZE);
    memcpy(cc_expected->gpr, ctx->gpr, sizeof(ctx->gpr));
    cc_expected->ls_dirty = ctx->ls_dirty;
    cc_transform(cc_expected);
    cc_pending = 1;
    return 0;
}

static void cc_check_transform(spu_context *ctx)
{
    if (!cc_pending) return;
    cc_pending = 0;
    static unsigned long long calls, bad;
    if (memcmp(ctx->gpr, cc_expected->gpr, sizeof(ctx->gpr)) ||
        memcmp(ctx->ls, cc_expected->ls, SPU_LS_SIZE) ||
        ctx->ls_dirty != cc_expected->ls_dirty) {
        if (__atomic_add_fetch(&bad, 1, __ATOMIC_RELAXED) <= 5)
            fprintf(stderr, "[1C9680] MISMATCH\n");
    }
    unsigned long long n = __atomic_add_fetch(&calls, 1, __ATOMIC_RELAXED);
    if (n == 1 || n % 10000 == 0)
        fprintf(stderr, "[1C9680] %llu checked, %llu mismatches\n",
                n, __atomic_load_n(&bad, __ATOMIC_RELAXED));
}
"""


def patch(path):
    src = path.read_text()
    if MARKER in src:
        return
    start = src.index("void " + PREFIX + "000001B8(")
    entry = src.index("        { SPU_DIRECT(ctx, 0x200,", start)
    end = src.index("        SPU_RET(ctx);", src.index("void " + PREFIX + "0000029C("))
    helpers = HELPERS.replace("@BODY@", generate(src))
    path.write_text(src[:start] + MARKER + helpers + src[start:entry] +
                    "        if (cc_try_transform(ctx)) { SPU_RET(ctx); }\n" +
                    src[entry:end] + "        cc_check_transform(ctx);\n" + src[end:])


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    patch(root / "spu/spu_job_001C9680/spu_recomp.c")
