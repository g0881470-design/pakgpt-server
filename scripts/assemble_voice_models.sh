#!/bin/sh
# Reassemble ALL voice ONNX models from their 8 MB chunks and verify
# the SHA256 of each. Used by the Dockerfile at build time and by
# developers locally. Exits non-zero on any mismatch — a bad model
# must fail the build, never ship silent.
#
# Models (owner order 2026-12-16 ~10:48 PKT — the voice-switch bug:
# the server must serve every built voice, not just Fasih):
#   fasih       ur_PK-fasih-medium (Urdu male, our own model)
#   priyamvada  hi_IN-priyamvada-medium (Ayesha/Zainab/Marvi/Heer/
#               Gul/Mahnoor — one female speaker, many languages)
#   pratham     hi_IN-pratham-medium (Latif, Sindhi male)
#   rohan       hi_IN-rohan-medium (Ali, Gen Z fast)
# The Fasih-only script (assemble_fasih_model.sh) still exists for
# backwards compatibility; this script is the one the Dockerfile
# runs.
set -e
BASE="$(dirname "$0")/../app/voice_models"

assemble_one() {
    DIR="$BASE/$1"
    FILE="$2"
    EXPECTED="$3"
    if [ -f "$DIR/$FILE" ]; then
        echo "$FILE already assembled, verifying"
    else
        cat "$DIR/$FILE.part-"* > "$DIR/$FILE"
    fi
    echo "$EXPECTED  $DIR/$FILE" | sha256sum -c -
    echo "assembled + verified: $DIR/$FILE"
}

assemble_one fasih ur_PK-fasih-medium.onnx \
    07c397de680fcd8140269ce8519cc62c158b2f44979a9415065bb261b6fdff35
assemble_one priyamvada hi_IN-priyamvada-medium.onnx \
    aa63bcf2cd493b55a450f280e23cf77f03afc9af7015e6e5acd43b652f166c88
assemble_one pratham hi_IN-pratham-medium.onnx \
    169964b0871667f6793416d4b35e97357a68ba1ad01df8580c28048989ee7693
assemble_one rohan hi_IN-rohan-medium.onnx \
    e82106e40596a508ee0fabea75cdcd0386cb2a7df87a26e81aef9b08d79eb592

echo "All voice models assembled + verified."
