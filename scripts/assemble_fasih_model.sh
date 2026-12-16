#!/bin/sh
# Reassemble the Fasih ONNX model from its 8 MB chunks and verify
# the SHA256 of the APK's exact model file. Used by the Dockerfile
# at build time and by developers locally. Exits non-zero on any
# mismatch — a bad model must fail the build, never ship silent.
set -e
DIR="$(dirname "$0")/../app/voice_models/fasih"
EXPECTED="07c397de680fcd8140269ce8519cc62c158b2f44979a9415065bb261b6fdff35"
cat "$DIR"/ur_PK-fasih-medium.onnx.part-* > "$DIR/ur_PK-fasih-medium.onnx"
echo "$EXPECTED  $DIR/ur_PK-fasih-medium.onnx" | sha256sum -c -
echo "Fasih model assembled + verified: $DIR/ur_PK-fasih-medium.onnx"
