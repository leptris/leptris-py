#!/usr/bin/env bash
# Build the pinned libleptris release and vendor the shared library
# into leptris/_vendor/ so wheels bundle our compiled engine. Runs
# per wheel target inside cibuildwheel (CIBW_BEFORE_ALL) on every
# platform; also usable locally: bash scripts/vendor_libleptris.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# The engine pin is the runtime SSOT (leptris-runtime.toml engine_version,
# else ENGINE_VERSION from the shared workflow plan, else the
# libleptris-version.txt alias) — never a second literal here.
VERSION=$(bash scripts/engine_version.sh)
REPO="${ENGINE_REPO:-leptris/leptris}"
SRC=tmp/vendor-libleptris
VENDOR=leptris/_vendor

rm -rf "$SRC" "$VENDOR"
mkdir -p "$SRC" "$VENDOR"
curl -fsSL "https://codeload.github.com/${REPO}/tar.gz/refs/tags/v${VERSION}" |
    tar xz --strip-components=1 -C "$SRC"

CMAKE_FLAGS=(-DCMAKE_BUILD_TYPE=Release
    -DLEPTRIS_BUILD_SHARED=ON -DLEPTRIS_BUILD_STATIC=OFF
    -DBUILD_TESTING=OFF -DLEPTRIS_BUILD_CLI=OFF
    -DLEPTRIS_BUILD_BENCHMARKS=OFF
    -DLEPTRIS_ENABLE_UTF8PROC=OFF -DLEPTRIS_ENABLE_ICONV=OFF)

# The wheel bundles the engine SOURCE beside the binary (packaging
# doctrine: compiled packages carry the lib AND its source so the
# vendored build can be reproduced locally). Build inputs only —
# tests/benchmarks/CLI corpora stay out (size).
vendor_engine_source() {
    local dest="$VENDOR/engine"
    rm -rf "$dest"
    mkdir -p "$dest"
    cp "$SRC/CMakeLists.txt" "$dest/"
    cp "$SRC/vcpkg.json" "$dest/" 2>/dev/null || true
    cp "$SRC/LICENSE" "$dest/" 2>/dev/null || true
    cp "$SRC/LICENSE.md" "$dest/" 2>/dev/null || true
    cp -R "$SRC/cmake" "$dest/cmake"
    cp -R "$SRC/src" "$dest/src"
    find "$dest/src" -name build -type d -exec rm -rf {} + 2>/dev/null || true
    cat > "$VENDOR/README.md" << VEOF
libleptris v${VERSION} is vendored here.

- libleptris.{so,dylib,dll} — the engine this package runs on
- engine/ — the exact source it was built from; rebuild with:

      cmake -B build -S engine \
        -DCMAKE_BUILD_TYPE=Release \
        -DLEPTRIS_BUILD_SHARED=ON -DLEPTRIS_BUILD_STATIC=OFF \
        -DBUILD_TESTING=OFF -DLEPTRIS_BUILD_CLI=OFF \
        -DLEPTRIS_BUILD_BENCHMARKS=OFF \
        -DLEPTRIS_ENABLE_UTF8PROC=OFF -DLEPTRIS_ENABLE_ICONV=OFF
      cmake --build build

Source installs (the sdist) compile this tree automatically via
setup.py; LEPTRIS_LIB_PATH overrides the vendored library.
VEOF
    echo "vendored engine source: $dest (libleptris v${VERSION})"
}

find_lib() {
    find "$1" -type f \
        \( -name 'libleptris.1*.dylib' -o -name 'libleptris.so.1*' -o \
           -name 'libleptris.so' -o -name '*leptris.dll' \) | sort | tail -1
}

if [ "$(uname -s)" = "Darwin" ]; then
    # macOS needs ONE universal2 dylib: cibuildwheel tests the
    # x86_64 wheel under Rosetta on an arm64 runner. The engine's
    # SIMD dispatch keys on the HOST processor, so each slice gets
    # its own cmake run — the x86_64 run must preset the platform
    # triple to select the AVX2 path (NEON TUs do not compile for
    # x86_64).
    for arch in arm64 x86_64; do
        flags=("${CMAKE_FLAGS[@]}" "-DCMAKE_OSX_ARCHITECTURES=$arch")
        if [ "$arch" = "x86_64" ]; then
            flags+=(-DCMAKE_SYSTEM_NAME=Darwin -DCMAKE_SYSTEM_PROCESSOR=x86_64)
        fi
        cmake -S "$SRC" -B "$SRC/build-$arch" "${flags[@]}"
        cmake --build "$SRC/build-$arch" --config Release
    done
    lipo -create \
        "$(find_lib "$SRC/build-arm64")" \
        "$(find_lib "$SRC/build-x86_64")" \
        -output "$VENDOR/libleptris.dylib"
    vendor_engine_source
    echo "vendored: $VENDOR/libleptris.dylib (universal2, libleptris v${VERSION})"
    exit 0
fi

# armv7l manylinux2014 compat: pypa publishes no manylinux2014 armv7l
# image (manylinux_2_31 is the oldest), and glibc 2.29 re-versioned
# pow/log/exp to GLIBC_2.29 — the auditwheel manylinux2014 (glibc
# 2.17) policy then rejects the build. Re-link those three calls to
# the pre-2.29 GLIBC_2.4 symbols a glibc 2.17 toolchain binds.
if [ "${LEPTRIS_GLIBC217_MATH:-0}" = "1" ]; then
    compat_obj="$PWD/$SRC/compat_glibc217_math.o"
    cc_bin="${CC:-cc}"
    command -v "$cc_bin" >/dev/null 2>&1 || cc_bin=gcc
    "$cc_bin" -O2 -fPIC -c scripts/compat_glibc217_math.c -o "$compat_obj"
    CMAKE_FLAGS+=(
        "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,--wrap=pow -Wl,--wrap=log -Wl,--wrap=exp $compat_obj"
    )
fi

# MSVC defaults to the HOST arch: without an explicit -A the
# vendored DLL is x64 even in ARM64/x86 wheels (untestable cross
# legs stay green while the wheel cannot import). CIBW_ARCHS_WINDOWS
# carries the target (AMD64/ARM64/x86); a local run falls back to
# the host's PROCESSOR_ARCHITECTURE.
case "$(uname -s)" in
    MINGW*|MSYS*)
        # nested default: unset env must not trip set -u
        winarch="${CIBW_ARCHS_WINDOWS:-${PROCESSOR_ARCHITECTURE:-}}"
        case "$winarch" in
            ARM64) platform=(-A ARM64) ;;
            x86)   platform=(-A Win32) ;;
            *)     platform=(-A x64) ;;
        esac
        cmake -S "$SRC" -B "$SRC/build" "${CMAKE_FLAGS[@]}" "${platform[@]}"
        ;;
    *)
        cmake -S "$SRC" -B "$SRC/build" "${CMAKE_FLAGS[@]}"
        ;;
esac
cmake --build "$SRC/build" --config Release

lib=$(find_lib "$SRC/build")
if [ -z "$lib" ]; then
    echo "vendor_libleptris: shared library not found in build tree" >&2
    exit 1
fi

case "$lib" in
    *.dylib)  dest="$VENDOR/libleptris.dylib" ;;
    *.so*)    dest="$VENDOR/libleptris.so" ;;
    *.dll)    dest="$VENDOR/leptris.dll" ;;
esac
cp "$lib" "$dest"
vendor_engine_source
echo "vendored: $dest ($(basename "$lib"), libleptris v${VERSION})"
