"""The runtime SSOT pins (leptris/.github issue #2; docs/runtime-native-release.md).

leptris-runtime.toml is the ONE place the engine pin, the package
version and the release matrix live (the shared org release train's
plan job reads it). These tests keep the repo aliases in lockstep:
libleptris-version.txt (local builds / benchmarks), pyproject.toml
version + requires-python, leptris.__version__, and the
engine_version_getter accessor.
"""
from __future__ import annotations

import re
from pathlib import Path

import leptris

ROOT = Path(__file__).resolve().parent.parent


def _toml_strings(path):
    """Section-aware scalar reader for the plain string keys of
    leptris-runtime.toml. Python 3.9 (the floor interpreter) has no
    tomllib, and these tests must run on every wheel platform."""
    sections = {"": {}}
    current = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("["):
            current = line.strip("[]").strip()
            sections.setdefault(current, {})
            continue
        if line.endswith("["):
            # a multi-line list value (platforms / free_threaded_platforms)
            continue
        if "=" not in line:
            continue
        key, val = (part.strip() for part in line.split("=", 1))
        m = re.fullmatch(r'"([^"]*)"', val)
        if m:
            sections[current][key] = m.group(1)
    return sections


def _pyproject_field(name):
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^%s\s*=\s*"([^"]+)"' % re.escape(name), text, re.M)
    assert m, f"pyproject.toml has no {name}"
    return m.group(1)


def test_engine_pin_is_the_runtime_ssot():
    ssot = _toml_strings(ROOT / "leptris-runtime.toml")[""]
    assert ssot["runtime"] == "python"
    assert ssot["engine_repo"] == "leptris/leptris"
    alias = (ROOT / "libleptris-version.txt").read_text(encoding="utf-8").strip()
    assert alias == ssot["engine_version"], (
        "libleptris-version.txt drifted from leptris-runtime.toml engine_version")


def test_package_version_and_floor_lockstep():
    sections = _toml_strings(ROOT / "leptris-runtime.toml")
    ssot = sections[""]
    assert _pyproject_field("version") == ssot["package_version"]
    assert leptris.__version__ == ssot["package_version"]
    assert _pyproject_field("requires-python") == ">=" + sections["python"]["floor"]


def test_engine_version_getter_resolves():
    getter = _toml_strings(ROOT / "leptris-runtime.toml")["python"]["engine_version_getter"]
    obj = getattr(leptris, getter, None)
    assert obj is not None, f"leptris has no engine_version_getter {getter!r}"
    got = obj() if callable(obj) else obj
    assert isinstance(got, str) and got, f"{getter}() returned {got!r}"
