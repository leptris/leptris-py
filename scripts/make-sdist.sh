#!/usr/bin/env bash
# Builds the source distribution (docs/runtime-native-release.md §3.1):
# exactly ONE dist/*.tar.gz that compiles the engine at install from
# the vendored engine source (vendor/libleptris, extracted at the
# pinned engine tag). Run by the shared python-wheel-release workflow's
# sdist job on ubuntu-latest at the SSOT floor interpreter.
#
# Never ships binaries: leptris/_vendor is pruned, and MANIFEST.in
# prunes it again at packaging time.
set -euo pipefail
cd "$(dirname "$0")/.."

# pinned engine source into vendor/libleptris (ENGINE_REPO /
# ENGINE_VERSION from the shared workflow plan, else leptris-runtime.toml)
bash scripts/prepare_sdist_vendor.sh
rm -rf leptris/_vendor

python -m pip install --quiet --upgrade build
rm -rf dist
mkdir -p dist
python -m build --sdist --outdir dist

tarballs=(dist/*.tar.gz)
[ "${#tarballs[@]}" -eq 1 ] || {
    echo "make-sdist: expected exactly one dist/*.tar.gz, found ${#tarballs[@]}" >&2
    exit 1
}
ls -la dist/
