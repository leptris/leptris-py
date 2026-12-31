#!/usr/bin/env bash
# Per-cell cibuildwheel recipe hook (docs/runtime-native-release.md
# §3.1; leptris/.github issue #2). Runs in the caller checkout before
# cibuildwheel and prints CIBW_*=value lines for THIS cell.
#
# The workflow owns CIBW_BUILD, CIBW_ARCHS_LINUX/MACOS/WINDOWS,
# CIBW_CONTAINER_ENGINE and the CIBW_MANYLINUX_*_IMAGE /
# CIBW_MUSLLINUX_*_IMAGE pins (derived from leptris-runtime.toml) —
# emitting any of those fails the cell, so this hook only carries the
# repo's build recipe.
set -euo pipefail
cd "$(dirname "$0")/.."

platform="${CELL_PLATFORM:?CELL_PLATFORM is required}"
repo="${ENGINE_REPO:-leptris/leptris}"
version="${ENGINE_VERSION:-$(bash scripts/engine_version.sh)}"

env_parts=("ENGINE_REPO=${repo}" "ENGINE_VERSION=${version}")
case "$platform" in
    manylinux2014_i686)
        # keep the manylinux2014 auditwheel policy explicit for the
        # 32-bit glibc cell (the engine only binds pre-2.17 symbols)
        env_parts+=("AUDITWHEEL_PLAT=manylinux2014_i686")
        ;;
    manylinux2014_armv7l)
        # pypa publishes no manylinux2014_armv7l image: the shared plan
        # rides the manylinux_2_31_armv7l image under the manylinux2014
        # policy (the plan's CIBW_ENVIRONMENT fragment carries
        # AUDITWHEEL_PLAT too; the hook's value wins on merge), and
        # LEPTRIS_GLIBC217_MATH=1 re-links pow/log/exp to the pre-2.29
        # GLIBC_2.4 symbols a glibc 2.17 toolchain binds
        # (scripts/compat_glibc217_math.c).
        env_parts+=("LEPTRIS_GLIBC217_MATH=1" "AUDITWHEEL_PLAT=manylinux2014_armv7l")
        ;;
esac

echo "CIBW_BEFORE_ALL=bash scripts/vendor_libleptris.sh"
echo "CIBW_ENVIRONMENT=${env_parts[*]}"
# The FULL suite runs on every wheel platform, exactly as the previous
# release.yml did. cibuildwheel v4 runs the test command from an
# isolated cwd, so {project} names the checkout.
echo "CIBW_TEST_REQUIRES=pytest"
echo "CIBW_TEST_COMMAND=pytest {project}/tests/ -q"
