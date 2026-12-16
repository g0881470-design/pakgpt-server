# Fasih voice model — why it is split into parts

The file `ur_PK-fasih-medium.onnx` is the EXACT model inside the
PakGPT APK (SHA256 `07c397de680fcd8140269ce8519cc62c158b2f44979a9415065bb261b6fdff35`,
63,532,169 bytes) — the same Piper voice (`ur_PK-fasih-medium`,
MIT-licensed Piper community voice, trained on the UAT Urdu
dataset) the app speaks with. The server speaks with the same
file, byte for byte.

It is stored here split into 8 MB chunks (`*.part-00` … `*.part-07`)
because the GitHub API refuses a single 63 MB blob (HTTP 422
"input was too large"). The chunks are reassembled at Docker
build time and the SHA256 is verified — see `Dockerfile` and
`scripts/assemble_fasih_model.sh`. NEVER commit the reassembled
`.onnx` into the repo: the next push would fail the same way.

Local development: run `scripts/assemble_fasih_model.sh` (it
reassembles into this directory and verifies the hash), run the
tests, then delete the reassembled `.onnx` again before pushing
— or point `TTS_MODEL_DIR` at a directory outside the repo
that holds the model + config.
