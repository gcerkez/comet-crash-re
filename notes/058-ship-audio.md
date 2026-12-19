# 058 — Ship engine static and loop dropout

The [listening test](../recomp/README.md#ship-audio-regression-test)
uses NPUB30061 v1.10 with the host MP3 codec. No asset edits, firmware
plugins or special audio settings are required.

## Reproduce the difference

Use clean, separate recursive clones for a historical comparison. In
each clone, select the parent commit below before running Quick Start,
then run `git submodule update --init --recursive`. Use identical game
files, audio settings and sustained movement in the same level.

| Game commit | ps3recomp | Expected result |
| --- | --- | --- |
| `afc306f` | `48405de3` | Per-voice decoding works, but stereo music can corrupt the engine. |
| `08d9ae8` | `a6c2f831` | Separate channel writes and continuous engine loops. |

## What to inspect in runtime/spu/spu_mp3_codec.c

1. **Rapid static.** The SPU copies each channel separately. For 1,152
   signed 16-bit samples, each transfer must span 2,304 bytes. Reporting
   the combined stereo size of 4,608 bytes let a music write cross the
   ring boundary into the next voice. The observed bursts lasted about
   26 ms every 157 ms. Check the reported length and both channel planes
   even when the raw decoder output matches the reference.
2. **Periodic gap.** After fixing the transfers, the engine still had
   about 25 ms of near-silence every 4.91 seconds. The codec recognizes
   the 44.1 kHz mono asset by compressed frame fingerprints. It caches
   frame 100 per voice, tapering 24 samples at each end. Only a primed
   frame 0 immediately after frame 187 with a ready cache uses this
   replacement. This preserves the sample count and initial attack.
   Different encodings may bypass the match.

## Verification and deployment

The fixed build logged five joins in a test run. In a six-second
movement comparison, 133 of 600 windows crossed the noise threshold
before the fix and zero did afterward. To repeat the measurement with
a local capture, align by gameplay, average the two normalized 48 kHz
float channels, split into 480-sample windows and count windows where
the RMS of the second difference exceeds 0.012. Avoid unrelated effects.
This is a comparison for that scene, not a general audio quality limit.
Check the loop separately for near-silence. The listener also confirmed
the fix on the installed build.

For the local Linux layout, the desktop launcher uses
`~/Games/CometCrash/Runtime/CometCrashRecomp`. Rebuilding the checkout
does not update that copy. After testing, close the game and run this
from the repository root if that installation already exists.

```bash
(
  set -e
  target="$HOME/Games/CometCrash/Runtime/CometCrashRecomp"
  test -x "$target"
  backup=$(mktemp "$target.backup.XXXXXX")
  cp -p "$target" "$backup"
  echo "Previous executable saved at $backup"
  staged=$(mktemp "$target.new.XXXXXX")
  install -m 755 recomp/build/CometCrashRecomp "$staged"
  mv -T "$staged" "$target"
  cmp recomp/build/CometCrashRecomp "$target"
)
```

Relaunch with `~/Games/CometCrash/Play` and repeat the listening test.
To roll back, close the game and copy the printed backup over the
runtime executable with `cp -p`. Leave the VFS, launcher and saves intact.
