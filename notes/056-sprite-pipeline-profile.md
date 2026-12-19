# 056 — Sprite pipeline: where the time goes, the combat scan loop, perf tips

## Ranking (kids' heaviest fight, 12 fps, mission 54 campaign)

Outermost-function attribution of the saved profile (`perf-018`, the binary
that session ran):

| share | what |
|---|---|
| ~15% | job 187280 transform (`j_xform_chunk`) — now two-phase (notes/055) |
| ~22% | job 00188300 (combat), ~13% in one block: `func_00006AA0` |
| ~11% | libc: ~6% lock wait/wake, ~3.7% memmove |
| ~9%  | pool spin (`j_worker`) — now 4 workers |
| ~6%  | 187F00 depth sort (native) |
| ~3%  | the RSX engine itself (vertex remap/fetch, texture hashing) |

The renderer is not the cost; the sprite pipeline is the SPU jobs.

## Job 00188300's target scan — native loop (default on)

Blocks 0x6B88 (unpack next candidate, test the cursor) + 0x6AA0 (distance
from the current point: squared length, frsqest + fi + one Newton step;
keep the nearest passing a bitmask). Each candidate was two block hops and
~78 ops through ctx->gpr. `recomp/scripts/patch_job188300_scan.py`
GENERATES the loop from the lift into the workspace (`job188300_scan.c`):
the lift's helper calls in the lift's order on locals — exact by
construction, nothing game-derived in this repo. Run by setup.py.

`CC_JOB188300_VERIFY=1` (native on a register copy, all 128 registers and
the exit compared at 0x69A0 / 0x6BF8): 3.8M scans, 0 mismatches.
`CC_JOB188300_SCAN=0` restores the lift.

Speed: not measurable in the scripted battle — that scene never runs the
scan (job 188300 is ~3% there, the scan 0%). The kids' fights do; a
monitored session is the test.

## Exact dirty pages from job 187280 (ps3recomp master)

The override claimed the whole LS dirty after every call. It now reports
the pages its workers write (two-phase path). SPURS_JOB_VERIFY: 46.5M jobs,
0 bad pages. No measurable gain: the restage copies (memmove/memset ~5%)
come mostly from other jobs reloading binaries at ~230k jobs/s.

## Scripted-battle profile (95 fps, ~107 draws, ~156k verts per frame)

memmove ~12% (of which ~3.6% SPU DMA in job 001B4300 `C310`, ~2.5% LS
restage), 187F00 ~11%, job 001C9680 ~14% (a two-block loop at 0x200/0x29C:
4x4 transform of 32-byte records into 48-byte outputs — a candidate for the
same generated-loop treatment), SPU channel read/write ~7.7%, memset ~3.5%,
texture change hashing ~3.6% (already sampled + staggered; further cuts
trade detection latency).

## perf in this setup (perf_event_paranoid=2, iloader box)

- Event must be `-e cpu-clock:u` (the default includes the kernel: refused).
- Call graphs need `--user-callchains`: `perf record -e cpu-clock:u -F 149
  --call-graph dwarf,8192 --user-callchains -p PID -- sleep 6`.
- Attach mid-run with `-p` for a few seconds; recording from launch with
  dwarf call graphs is killed before it finishes writing.

## Next

1. A monitored heavy session (combat scan + two-phase transform in play).
2. Job 001C9680's 0x200/0x29C loop: generated native loop, same method.
3. Lock contention (~6% in heavy fights): call-graph attribution in a
   real session.

## December 2026 follow-up — queue contention and capped sprite ordering

With the desktop game still running, a separate quiet, headless Vulkan
campaign run on RADV Navi31 sampled 8.6% in job 187F00 and 6.8% in
j_worker. The two 001C9680 transform blocks together took 9.6%. The
desktop launcher also enabled per-job logging through redirected stderr.
run.sh now defaults PS3_VERBOSE to 0. Set it to 1 for detailed traces.

- 187280 workers claim chunks while holding the queue mutex and skip
  jobs whose remaining chunks are already running. A claimed chunk
  keeps the job alive until it reports completion. Four workers remain
  the default. J187280_VERIFY=1 reported 20,000 comparisons, no mismatch.
- 187F00 replaces runs of adjacent swaps with stable binary insertion.
  Only the suffix reachable within the remaining guest comparison budget
  can move. From recomp, run bash perf/harness187f00/build.sh in a build
  environment with the generated lift. All 111 cases passed in both modes.
  The direct-call random case went from 49.4 to 25.6 microseconds.

For a gameplay comparison, run the same campaign opening with
PS3RECOMP_VK_WINDOW=0 SDL_AUDIODRIVER=dummy PS3_VERBOSE=0
RSX_PRIM_STATS=1 J187280_STATS=1 and check the selected Vulkan device.
In the roughly 169–176 triangle draws and 172k–177k triangle vertices
per frame range, median reported FPS rose from 83.4 (21 samples) to
88.4 (18). The earlier growing crowd phase was roughly flat overall
(66.8 vs 66.2 with different ending counts). These are short uncapped
runs with different sample counts. They do not predict a minimum FPS
in a late campaign fight. Recheck 001C9680 in a dense fight before
changing the CPU/GPU split.

## Job 1C9680 transform loop

The two lifted blocks at 0x200 and 0x29C transform pairs of vectors
and pack per-record attributes. The generated loop keeps the SPU math,
loads the matrix once per batch and publishes three final 16-byte stores
per record. Known shuffle masks become lane broadcasts and inserts.
Unsigned bytes convert exactly to single precision. Unaligned buffers,
out-of-range or overlapping writes, unexpected control masks and active
local-store diagnostics fall back to the original blocks.

Fresh setup applies `recomp/scripts/patch_job1c9680.py` automatically.
Existing builds with an unmodified 1C9680 lift can run the following
from `recomp/` after updating the pinned runtime. If updating a previously
patched lift, rerun setup with the original dump to regenerate it first.
The script skips files already carrying its marker.

```bash
python3 scripts/patch_job1c9680.py
cmake --build build --parallel
CC_JOB1C9680_VERIFY=1 ./run.sh /path/to/EBOOT.ELF >build/transform.log 2>&1
grep -F '[1C9680]' build/transform.log
```

Enter gameplay and quit normally. Check for a nonzero comparison count
with no mismatches. Verification computes the fast result in a private
context and keeps the original execution for gameplay. It compares all
128 registers, 256 KiB of local store and the page dirty mask.

For timing, unset verification. Run each command separately with the
same graphics settings and input. Leave the title scene running until
the point count stabilizes for a crowd comparison. For the campaign,
take the same path through the menus and compare similar vertex counts.

```bash
CC_JOB1C9680_TRANSFORM=0 RSX_PRIM_STATS=1 ./run.sh /path/to/EBOOT.ELF >build/reference.log 2>&1
CC_JOB1C9680_TRANSFORM=1 RSX_PRIM_STATS=1 ./run.sh /path/to/EBOOT.ELF >build/optimized.log 2>&1
```

The `verts: points` field is a workload indicator, not a count of units.
The offscreen test used the Radeon RX 7900 XTX with the Vulkan window
disabled and dummy SDL audio. It measures throughput without desktop
presentation or VSync. In the original crowded title scene the two
1C9680 blocks accounted for about 4% of CPU samples, versus about 10%
in early gameplay. The larger cost in the crowd was 187280 geometry
(`j_xform_elem_fast` at about 19% and `j_worker` at about 17%, including
time spent spinning). More worker threads could add contention there.

The final loop passed 410,000 live comparisons with zero mismatches.
In the early campaign sample above, the transform's share of CPU
samples fell from 9.75% to about 7.2% including the cold path. Median
throughput was 113.8 FPS before and 115.5 after (13 and 20 samples).
In the title scene at 1,300–1,499 point vertices, the transform's share
fell from about 4.1% to 2.7%, but throughput was essentially unchanged
at 50.8 and 50.4 FPS (10 and 13 samples). Each pair is a single short
comparison, not evidence of a sustained FPS gain. Both baselines already
include the queue and depth-sort changes. Compare only within each pair
since other machine load differed from the earlier tests.
