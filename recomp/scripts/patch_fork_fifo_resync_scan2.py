#!/usr/bin/env python3
"""patch_fork_fifo_resync_scan2.py -- SAVESTATE FIFO RESYNC,
start the walker at the previous frame boundary (fork,
cellGcmSys.c).

Upgrade of the scan-back step from "the last flip marker" to
"the marker before it" -- the start of the frame the saved
session had in flight. Validation of the single-marker start
showed exactly one poisoned pipeline after an otherwise
clean resume: the first draw of the tail executed with the
pre-load session's program/texture registers (set before
the marker, in the part of the frame that was skipped) and
fetched float payload as a fragment program. Draining the
whole in-flight frame re-issues its state setup from the
saved stream in order, so every draw in it fetches what the
saved session itself set up. The extra flip execution is
absorbed by the walker's own not-past-queued guard (the
queued accounting in the resync registers one owed flip).
Falls back to the single marker, then to the restored
current, when the window holds fewer markers.

Applies on top of patch_fork_fifo_resync_scan.py and
patch_fork_fifo_resync_put.py. Anchors asserted; idempotent
via its own marker.
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "third_party/ps3recomp"
p = root / "libs/video/cellGcmSys.c"
t = p.read_text()
if "previous frame boundary" in t:
    print(f"{p}: already patched")
    sys.exit(0)

old = """    /* SAVESTATE FIFO RESYNC (scan back to the last flip marker):
     * if the saved session's last flip is still unreached, its
     * marker sits in the tail behind the restored current.
     * Start the walker AT the marker so the drain executes it
     * in order -- executing it is what notes the display
     * buffer, raises the flip-pending flag the present loop
     * waits on, and counts the reach. The scan is bounded by
     * GCM_FLIP_WRAP_BYTES (the fork's own bound for a frame's
     * command volume) and mirrors the walker's marker test;
     * with no marker in the window the restored current
     * stands. */
    if (s_gcm_ctx_out_ea) {
        const u32 ctx = vm_read32(s_gcm_ctx_out_ea);
        const u32 begin_ea = ctx ? vm_read32(ctx + 0x0) : 0;
        const u32 end_ea   = ctx ? vm_read32(ctx + 0x4) : 0;
        const u32 io_begin = begin_ea ? gcm_ea2io(begin_ea) : 0;
        const u32 io_end   = end_ea ? gcm_ea2io(end_ea) : 0;
        if (io_begin && io_end > io_begin) {
            const u32 ring = io_end - io_begin;
            u32 scan = GCM_FLIP_WRAP_BYTES;
            if (scan > ring) scan = ring;
            for (u32 back = 4; back <= scan; back += 4) {
                u32 off = target - back;
                if (off < io_begin) off += ring;
                const u32 ea = gcm_io2ea(off);
                if (!ea) continue;
                if ((vm_read32(ea) & 0xFFFFFF00u) == GCM_FLIP_MARKER) {
                    target = off;
                    break;
                }
            }
        }
    }"""
new = """    /* SAVESTATE FIFO RESYNC (scan back to the previous frame
     * boundary): if the saved session's last flip is still
     * unreached, its marker sits in the tail behind the
     * restored current. Start the walker at the marker BEFORE
     * it -- the start of the frame the saved session had in
     * flight -- so the drain re-issues that frame's state
     * setup and draws in order and executes its flip at the
     * end (executing it is what notes the display buffer,
     * raises the flip-pending flag the present loop waits on,
     * and counts the reach). Starting at the last marker
     * instead left the frame's first draw running on the
     * pre-load session's program registers, which fetched
     * payload data as a fragment program (one poisoned
     * pipeline in validation). The scan covers two frames'
     * command volume (2x GCM_FLIP_WRAP_BYTES) and mirrors the
     * walker's marker test; with fewer markers in the window
     * it falls back to the last marker, then to the restored
     * current. */
    if (s_gcm_ctx_out_ea) {
        const u32 ctx = vm_read32(s_gcm_ctx_out_ea);
        const u32 begin_ea = ctx ? vm_read32(ctx + 0x0) : 0;
        const u32 end_ea   = ctx ? vm_read32(ctx + 0x4) : 0;
        const u32 io_begin = begin_ea ? gcm_ea2io(begin_ea) : 0;
        const u32 io_end   = end_ea ? gcm_ea2io(end_ea) : 0;
        if (io_begin && io_end > io_begin) {
            const u32 ring = io_end - io_begin;
            u32 scan = 2 * GCM_FLIP_WRAP_BYTES;
            if (scan > ring) scan = ring;
            u32 found = 0;
            int markers = 0;
            for (u32 back = 4; back <= scan; back += 4) {
                u32 off = target - back;
                if (off < io_begin) off += ring;
                const u32 ea = gcm_io2ea(off);
                if (!ea) continue;
                if ((vm_read32(ea) & 0xFFFFFF00u) == GCM_FLIP_MARKER) {
                    found = off;
                    if (++markers == 2) break;
                }
            }
            if (markers) target = found;
        }
    }"""
assert t.count(old) == 1, "scan-back v1 block not unique/found"
t = t.replace(old, new, 1)
p.write_text(t)
print(f"{p}: previous-frame-boundary scan applied")
