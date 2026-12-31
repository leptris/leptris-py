"""Runtime smoke for the INSTALLED leptris package
(docs/runtime-native-release.md §3.1; leptris/.github issue #2).

Imports the package by name (never the checkout — the shared sdist
self-test and published-wheel smoke copy this file to a scratch
directory with the installed distribution) and round-trips a parse.
Exits non-zero on any failure.
"""
import leptris

DOC = "<root><item n='2'>hi</item><item n='3'>there</item></root>"

doc = leptris.Document.parse(DOC)
root = doc.getroot()
assert root.tag == "root", root.tag
assert root.xpath("count(//item)") == 2.0
assert root.xpath("string(//item[@n='2'])") == "hi"
assert root.xpath("string(//item[@n='3'])") == "there"
assert "<item" in leptris.tostring(root, encoding="unicode")

engine = leptris.libleptris_version()
assert isinstance(engine, str) and engine, f"libleptris_version() returned {engine!r}"
print(f"runtime smoke OK: leptris {leptris.__version__} + libleptris {engine}")
