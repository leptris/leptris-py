"""Small-document binding fixed cost (serialbench "small" rows).

libleptris parses a ~280-byte document in ~0.4us (the C probe on the
canonical shape). The Python orchestration around that engine call
must not dwarf it: ``Document.parse`` used to spend ~4.3us in Python
per small document (str encode, bytearray copy, head slice, an
``encoding=`` regex on every declared document, cffi ``from_buffer``
+ ``cast``, a wrapper classmethod and three in-function imports on
the teardown side) — 0.80x lxml for a parse the engine wins outright.

Two falsifiable gates:

* the one-dispatch lane never touches the cffi buffer/cast seam —
  deterministic: the cold path's ``ffi.from_buffer`` / ``ffi.cast``
  raise here, so a regression back to the cold path fails loudly;
* CPU-time ratio — ``Document.parse`` / ``tostring`` cost at most K
  times the raw accelerator call on the same input. Both sides scale
  with the host (throttled or not), so the ratio is machine-
  independent; samples interleave and min-of-N wins.

Pre-fix ratios on the development box: parse 7.3x, tostring 2.7x.
"""
import time

import pytest

import leptris
from leptris.document import Document
from leptris.element import _accel

# A declared-encoding small document with the canonical shape's
# depth (two levels, leaf text) — the encoding declaration is what
# used to trigger the per-parse regex.
SMALL = (
    "<?xml version='1.0' encoding='UTF-8'?>\n"
    "<config>\n"
    "  <database>\n"
    "    <host>localhost</host>\n"
    "    <port>5432</port>\n"
    "    <name>myapp</name>\n"
    "    <user>admin</user>\n"
    "    <password>secret</password>\n"
    "  </database>\n"
    "  <cache>\n"
    "    <enabled>true</enabled>\n"
    "    <ttl>3600</ttl>\n"
    "  </cache>\n"
    "</config>\n"
)
SMALL_BYTES = SMALL.encode("utf-8")

PARSE_RATIO_BOUND = 4.0
TOSTRING_RATIO_BOUND = 2.0


def _sample(fn, iterations):
    start = time.process_time_ns()
    for _ in range(iterations):
        fn()
    return (time.process_time_ns() - start) / iterations


def _interleaved_best(fns, samples=120, iterations=40):
    """min-of-N CPU time per op for each fn; samples interleave so
    scheduler pressure and clock state hit every fn equally."""
    best = [float("inf")] * len(fns)
    for fn in fns:
        _sample(fn, iterations * 3)
    for _ in range(samples):
        for index, fn in enumerate(fns):
            spent = _sample(fn, iterations)
            if spent < best[index]:
                best[index] = spent
    return best


def _raw_parse_and_close():
    """The engine call with its C marshaling and the paired release —
    the floor every binding lane pays."""
    address, registry, status = _accel.parse(SMALL_BYTES, False)
    assert address is not None, status
    _accel.invalidate(registry)
    _accel.close_document(address)


class TestFastLaneStaysOffTheCffiSeam:
    def test_parse_never_touches_the_cffi_buffer_seam(self, monkeypatch):
        import leptris.document as document_module

        real = document_module._ffi.ffi

        class Guard:
            def __getattr__(self, name):
                if name in ("from_buffer", "cast"):
                    raise AssertionError(
                        f"cffi.{name} on the small-document fast lane — "
                        "the cold path is running again"
                    )
                return getattr(real, name)

        monkeypatch.setattr(document_module._ffi, "ffi", Guard())
        for _ in range(3):
            document = Document.parse(SMALL)
            assert document.root.tag == "config"
            assert len(document.root) == 2

    def test_parse_mints_a_real_document(self):
        document = Document.parse(SMALL)
        assert isinstance(document, Document)
        assert not document.closed
        assert document.root.tag == "config"
        assert leptris.tostring(document.root).startswith(b"<config>")


class TestBindingOverheadRatio:
    def test_parse_costs_at_most_k_times_the_engine_call(self):
        parse_best, raw_best = _interleaved_best(
            [lambda: Document.parse(SMALL), _raw_parse_and_close]
        )
        assert parse_best / raw_best < PARSE_RATIO_BOUND, (
            f"Document.parse {parse_best:.0f} ns vs raw accelerator "
            f"{raw_best:.0f} ns — binding overhead {parse_best / raw_best:.2f}x "
            f"exceeds {PARSE_RATIO_BOUND}x"
        )

    def test_tostring_costs_at_most_k_times_the_engine_call(self):
        element = Document.parse(SMALL).root
        tostring_best, raw_best = _interleaved_best(
            [lambda: leptris.tostring(element), lambda: _accel.serialize_elem(element._raw, 0, 0)]
        )
        assert tostring_best / raw_best < TOSTRING_RATIO_BOUND, (
            f"tostring {tostring_best:.0f} ns vs raw accelerator "
            f"{raw_best:.0f} ns — binding overhead "
            f"{tostring_best / raw_best:.2f}x exceeds {TOSTRING_RATIO_BOUND}x"
        )
