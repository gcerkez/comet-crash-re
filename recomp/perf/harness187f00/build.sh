#!/bin/bash
# Run inside the build box (iloader). Builds the harness against the workspace lift
# (recomp) and the fork (third_party/ps3recomp), runs it in both call modes, then benches.
set -e
D=$(dirname "$(readlink -f "$0")")
R=$(realpath "$D/../..")
SDK="$R/../third_party/ps3recomp"
H=/tmp/harness187f; rm -rf $H; mkdir -p $H/spu/spu_job_00187F00
ln -sfn $SDK/runtime $H/runtime
LIFT="$R/spu"
[ -d "$LIFT/spu_job_00187F00" ] || LIFT="$HOME/dev/comet-crash-archive/Research/cc-recomp/spu"
cp "$LIFT"/spu_job_00187F00/{spu_recomp.c,spu_recomp.h} $H/spu/spu_job_00187F00/
gcc -O2 -g -I $SDK/runtime/spu -I $SDK/include \
  $H/spu/spu_job_00187F00/spu_recomp.c $SDK/runtime/spu/spu_job187f00.c \
  -x c++ $R/job187f00_glue.cpp -x c $D/harness.c -o $H/harness -lm -lpthread -lstdc++
$H/harness
HARNESS_DIRECT=1 $H/harness
echo "--- bench (trampoline)"; $H/harness bench
echo "--- bench (direct)"; HARNESS_DIRECT=1 $H/harness bench
