#!/usr/bin/env bash
# Prints the engine version the build pins — ONE source: the
# engine_version in leptris-runtime.toml (the runtime SSOT,
# leptris/.github issue #2). ENGINE_VERSION from the shared workflow's
# plan wins when set; libleptris-version.txt is the last-resort alias
# for checkouts that predate the SSOT file (tests/test_runtime_ssot.py
# pins it equal to the SSOT).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -n "${ENGINE_VERSION:-}" ]; then
    printf '%s\n' "$ENGINE_VERSION"
elif [ -f leptris-runtime.toml ]; then
    v=$(awk -F'"' '/^engine_version[[:space:]]*=/{print $2; exit}' leptris-runtime.toml)
    [ -n "$v" ] || { echo "engine_version missing from leptris-runtime.toml" >&2; exit 1; }
    printf '%s\n' "$v"
else
    cat libleptris-version.txt
fi
