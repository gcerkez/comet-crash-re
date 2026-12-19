# 059 — Geometry batches and worker cost

Job 187280 transforms repeated meshes before the CPU tests triangle
visibility. In the crowded title scene a typical job has about ten
groups of 82 vertices. Each group needs its own transformed positions,
but the guest reuses one scratch region for the cull pass.

## Implementation

The aligned two-phase path batches vertices in `j_transform_batch`.
On AVX2 builds with hardware FMA the calling thread temporarily uses
rounding toward zero and flushes denormals. The original SPU reciprocal
square root estimate and interpolation remain in place. Results store
positive zero and preserve the two non-coordinate words bit-for-bit.
Out-of-range rows, positions, normals, scales or inverse estimates
use the previous SPU helpers. The saved floating-point control state
is restored before fallback and on return.

Workers write disjoint output records. The owner marks the output page
ranges after joining the workers, avoiding repeated writes to a shared
bitmap. Culling and the final scratch writes still run in guest order.

## Worker selection and Vulkan

On a Ryzen 7 5800X, with the new transform and deferred page marking,
the median frame rates at 1,300–1,499 point vertices were 62.4 FPS with
no helper, 66.7 with one helper (5,000 spin iterations) and 67.4 with
two (4,000 iterations). The one-helper run spent about 5% of sampled
CPU time in the worker loop versus 10% for two. The difference in FPS
was small enough to favor one helper plus the caller. Without hardware
FMA the previous four-helper tuning remains available by default.

A separate Vulkan compute experiment on the RX 7900 XTX dispatched 820
synthetic vertices in 13 workgroups of 64. It used mapped coherent
storage, a pre-recorded command buffer, a host-read barrier and one
fence wait per batch. Two runs of 4,000 timed submissions after 200
warmups gave median round trips of 44.8 and 42.5 microseconds. This was
a simplified transform with resident inputs and a single result read,
without SPU precision emulation or culling. The CPU job including culling
took roughly 35–36 microseconds in the tuned runs. A GPU implementation
would have to amortize the waits across multiple jobs or move the
dependent cull and output consumers too. Rendering remains on Vulkan.

## Reproduce

From `recomp/` with the updated submodule and generated sources, rebuild
and verify in a separate pass. Leave the title scene running until the
crowd fills the screen, then quit normally.

```bash
cmake --build build --parallel
J187280_VERIFY=1 ./run.sh /path/to/EBOOT.ELF >build/geometry-check.log 2>&1
grep 'J187280 VERIFY' build/geometry-check.log
```

The verification pass compares all 256 KiB of local store to the serial
group implementation. Check for nonzero comparison counts and zero
mismatches. The [standalone AVX2 test](../third_party/ps3recomp/runtime/spu/tests/test_job187280_batch.c)
also checks 166,000 synthetic vertices, fallback cases, page coverage
and restoration of the floating-point environment. Compile instructions
are at the top of that file.

For timing leave verification off. Repeat the same scene with
`RSX_PRIM_STATS=1 J187280_STATS=1 PS3_VERBOSE=0`. Match samples by
`verts: points`, a workload proxy rather than a unit count. The timing
runs used `PS3RECOMP_VK_WINDOW=0 SDL_AUDIODRIVER=dummy` and hardware
RADV. Check the selected device in the log. The result measures
offscreen throughput, not display refresh or a late campaign battle.
Use `J187280_FMA=0` to isolate the reference math with the new page
handling. For the full previous build use parent revision `7e3d93b`
with its pinned runtime.

## Final comparison

For the 1,300–1,499 point range, the previous installed build measured
50.0 FPS median (16 samples) and the final default build measured 66.8
(20 samples). Seven-second user CPU profiles at 299 Hz put the aligned
vertex routine at 19.1% before and the batch plus fallback at 3.0%
after. Worker loop share went from 16.7% to 5.2%. These percentages
describe sampled CPU time, not elapsed frame time. A separate verification
run reported 80,000 comparisons with zero mismatches.
