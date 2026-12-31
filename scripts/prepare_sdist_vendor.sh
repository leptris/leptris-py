#!/usr/bin/env bash
# Prepare the sdist's bundled engine source: extract the PINNED
# libleptris release into vendor/libleptris (grafted into the sdist
# by MANIFEST.in). Never committed; binaries are never included —
# the source installs compile it via setup.py when no prebuilt
# wheel/vendored library serves the platform.
set -euo pipefail
cd "$(dirname "$0")/.."

# The engine pin is the runtime SSOT (leptris-runtime.toml engine_version,
# else ENGINE_VERSION from the shared workflow plan, else the
# libleptris-version.txt alias) — never a second literal here.
VERSION=$(bash scripts/engine_version.sh)
REPO="${ENGINE_REPO:-leptris/leptris}"
DEST=vendor/libleptris

rm -rf "$DEST"
mkdir -p "$DEST"
curl -fsSL "https://codeload.github.com/${REPO}/tar.gz/refs/tags/v${VERSION}" |
    tar xz --strip-components=1 -C "$DEST"
echo "prepared ${DEST}: libleptris v${VERSION} source"
