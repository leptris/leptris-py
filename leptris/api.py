"""Module-level helpers mirroring lxml.etree's free functions."""

from __future__ import annotations

from typing import List, Optional, Union

from . import _ffi
from . import document as _docmod
from .document import Document, serialize_options
from .element import Element, _accel
from .error import LeptrisError, ParseError

# Bound accelerator entry points: module attribute lookups off the
# per-document fast paths (leptris-py#469).
_SERIALIZE_ELEM = _accel.serialize_elem
_SERIALIZE_ELEM_OBJ = _accel.serialize_elem_obj
_SERIALIZE_DOC = _accel.serialize_doc
_DOCUMENT_ROOT = _accel.document_root


def libleptris_version() -> str:
    """Runtime version string of the loaded libleptris."""
    value = _ffi.lib.leptris_version()
    if value == _ffi.ffi.NULL:
        return ""
    return _ffi.ffi.string(value).decode("utf-8")


def fromstring(xml: "str | bytes") -> Element:
    """Parse XML from a str or bytes; returns the root Element."""
    if type(xml) is str or isinstance(xml, (bytes, bytearray)):
        # One-hop default-options lane: the accelerator parse directly
        # (no Document.parse classmethod frame), then the root wrap.
        parse_document = _docmod._PARSE_DOCUMENT
        if parse_document is None:
            if not _docmod._ACCEL_RESOLVED:
                _docmod._resolve_accel()
            parse_document = _docmod._PARSE_DOCUMENT
        doc = (parse_document(xml, False, 0, Document)
               if parse_document is not None else None)
        if doc is None:
            doc = Document.parse(xml)
    else:
        doc = Document.parse(xml)
    if type(doc) is Document and not doc._freed:
        return _DOCUMENT_ROOT(doc._raw_addr, doc)
    return doc.getroot()


XML = fromstring


def parse(source) -> Document:
    """Parse XML from a file path or a file-like object.

    Unlike lxml (which supports HTTP/FTP URLs), only the local
    filesystem and file objects are accepted.
    """
    if hasattr(source, "read"):
        data = source.read()
        if isinstance(data, str):
            data = data.encode("utf-8")
        return Document.parse(data)
    return Document.parse_file(source)


def tostring(
    element_or_document,
    *,
    encoding: Optional[str] = None,
    pretty_print: bool = False,
    xml_declaration: Optional[bool] = None,
    method: Optional[str] = None,
    indent_html: bool = False,
) -> Union[bytes, str]:
    """Serialize an Element subtree or a whole Document.

    Returns bytes; pass encoding="unicode" for str (lxml convention).
    An explicit encoding implies an XML declaration unless
    xml_declaration=False.

    method="html" (libleptris 1.9.225+) forces the HTML output
    method — void-element shapes, block layout. HTML-parsed and
    :func:`leptris.html.create` documents serialize as HTML by
    default.

    .. versionchanged:: 1.9.226.0
        added ``method``.
    """
    # Default-arguments fast path (the serialization every caller
    # gets with tostring(x)): exact Element/Document types, every
    # option at its default — one accelerator call, no option
    # plumbing, no per-call import. The general path below is
    # unchanged for every other combination.
    if (
        encoding is None
        and not pretty_print
        and xml_declaration is None
        and method is None
        and not indent_html
    ):
        if type(element_or_document) is Element:
            data = _SERIALIZE_ELEM_OBJ(element_or_document, 0, 0)
            if data is not None:
                return data
        elif type(element_or_document) is Document:
            if not element_or_document._freed:
                data = _SERIALIZE_DOC(element_or_document._raw_addr)
                if data is not None:
                    return data
    if (
        method == "html"
        and encoding in (None, "unicode")
        and (xml_declaration is None or xml_declaration is False)
        and _accel is not None
    ):
        # #2604: one accelerator call for the HTML output method
        # (serialbench html generation rows). None falls through to
        # the cffi path below (closed documents raise there).
        if type(element_or_document) is Element:
            data = _accel.serialize_elem_html_obj(
                element_or_document,
                2 if pretty_print else 0,
                1 if indent_html else 0,
            )
            if data is not None:
                return data.decode("utf-8") if encoding == "unicode" else data
        elif type(element_or_document) is Document:
            if not element_or_document._freed:
                data = _accel.serialize_doc_html(
                    element_or_document._raw_addr,
                    2 if pretty_print else 0,
                    1 if indent_html else 0,
                )
                if data is not None:
                    return (
                        data.decode("utf-8") if encoding == "unicode" else data
                    )
    ffi = _ffi.ffi
    if isinstance(element_or_document, Document):
        doc, elem = element_or_document, None
    elif isinstance(element_or_document, Element):
        doc, elem = element_or_document.document, element_or_document
    else:
        raise TypeError("expected an Element or Document")
    if doc.closed:
        raise LeptrisError("operation on a closed document")
    if method not in (None, "html"):
        raise ValueError(f"unknown method {method!r}; expected None or 'html'")
    c_encoding = None if encoding in (None, "unicode") else encoding
    if method == "html":
        # #1309: force the §16.2 HTML method. Documents take the
        # one-call entry; elements ride the size-aware ext entry
        # (html_method = 1). indent_html (#1635, 1.9.340+) nests
        # the layout — everything then rides the ext entry.
        options, _keepalive = serialize_options(
            c_encoding, pretty_print, xml_declaration
        )
        if elem is None and not indent_html:
            ptr = _ffi.lib.leptris_document_serialize_html(
                doc._cd(), options
            )
        else:
            ext = ffi.new("LeptrisSerializeExtOptions*")
            ext.html_method = 1
            ext.indent_html = 1 if indent_html else 0
            if elem is None:
                ptr = _ffi.lib.leptris_document_serialize_ext_sized(
                    doc._cd(), options, ext,
                    ffi.sizeof("LeptrisSerializeExtOptions"),
                )
            else:
                ptr = _ffi.lib.leptris_element_serialize_ext_sized(
                    elem._cd(), options, ext, ffi.sizeof("LeptrisSerializeExtOptions")
                )
        if ptr == ffi.NULL:
            raise LeptrisError("serialization failed")
        data = ffi.string(ptr)
        _ffi.lib.leptris_free_string(ptr)
        if encoding == "unicode":
            return data.decode("utf-8")
        return data
    if (
        elem is None
        and c_encoding is None
        and not pretty_print
        and xml_declaration in (None, False)
    ):
        data = _accel.serialize_doc(doc._raw_addr)
        if data is None:
            raise LeptrisError("serialization failed")
        return data.decode("utf-8") if encoding == "unicode" else data
    if elem is not None:
        raw = elem._raw
        if (
            _accel is not None
            and c_encoding is None
            and xml_declaration in (None, False)
        ):
            data = _accel.serialize_elem(
                raw, 2 if pretty_print else 0, 0
            )
            if data is None:
                raise LeptrisError("serialization failed")
            if encoding == "unicode":
                return data.decode("utf-8")
            return data
    # Options-bearing serialization: one C call (options struct
    # built in C), cffi as the fallback only.
    declaration = xml_declaration
    if declaration is None:
        declaration = c_encoding is not None
    if _accel is not None:
        data = (
            _accel.serialize_elem_opts(
                elem._raw,
                2 if pretty_print else 0,
                1 if declaration else 0,
                c_encoding,
            )
            if elem is not None
            else _accel.serialize_doc_opts(
                doc._raw_addr,
                2 if pretty_print else 0,
                1 if declaration else 0,
                c_encoding,
            )
        )
        if data is not None:
            return data.decode("utf-8") if encoding == "unicode" else data
    options, _keepalive = serialize_options(c_encoding, pretty_print, xml_declaration)
    if elem is not None:
        ptr = _ffi.lib.leptris_element_serialize(elem._cd(), options)
    else:
        ptr = _ffi.lib.leptris_document_serialize(doc._cd(), options)
    if ptr == ffi.NULL:
        raise LeptrisError("serialization failed")
    data = ffi.string(ptr)
    _ffi.lib.leptris_free_string(ptr)
    if encoding == "unicode":
        return data.decode("utf-8")
    return data


def _prefix_array(prefixes: Optional[List[str]]):
    if not prefixes:
        return _ffi.ffi.NULL, []
    array = _ffi.ffi.new("const char*[]", len(prefixes) + 1)
    keepalive = [_ffi.ffi.new("char[]", p.encode("utf-8")) for p in prefixes]
    for index, buffer in enumerate(keepalive):
        array[index] = buffer
    array[len(prefixes)] = _ffi.ffi.NULL
    return array, keepalive


def c14n(
    target,
    *,
    exclusive: bool = False,
    with_comments: bool = False,
    inclusive_ns_prefixes: Optional[List[str]] = None,
    version: str = "1.0",
) -> bytes:
    """Canonical XML (C14N 1.0 or 1.1, inclusive or exclusive mode)."""
    versions = {"1.0": _ffi.C14N_1_0, "1.1": _ffi.C14N_1_1}
    if version not in versions:
        raise ValueError("version must be '1.0' or '1.1'")
    mode = _ffi.C14N_EXCLUSIVE if exclusive else _ffi.C14N_CANONICAL
    prefixes, _keepalive = _prefix_array(inclusive_ns_prefixes)
    if isinstance(target, Document):
        if target.closed:
            raise LeptrisError("operation on a closed document")
        ptr = _ffi.lib.leptris_c14n_canonicalize_ex(
            target._cd(), versions[version], mode, prefixes, int(with_comments)
        )
    elif isinstance(target, Element):
        if target.document.closed:
            raise LeptrisError("operation on a closed document")
        ptr = _ffi.lib.leptris_c14n_canonicalize_subtree_ex(
            target._cd(), versions[version], mode, prefixes, int(with_comments)
        )
    else:
        raise TypeError("expected an Element or Document")
    if ptr == _ffi.ffi.NULL:
        raise LeptrisError("canonicalization failed")
    data = _ffi.ffi.string(ptr)
    _ffi.lib.leptris_free_string(ptr)
    return data

class _BorrowedDocument:
    """Sentinel owner for borrowed iterparse elements: the iterator,
    not a Document, owns their memory."""

    closed = False
    _raw_addr = None

    def close(self):
        pass


def iterparse(source, events=("end",), *, full_document: bool = False,
              skip_dup_detection: bool = False,
              skip_source_positions: bool = False):
    """Incrementally parse XML with bounded memory (lxml parity).

    Yields ("end", element) pairs as elements complete; each element
    (and its subtree) stays valid only until the next yield — the
    engine releases it then, keeping memory bounded by the largest
    subtree, not the document.

    By default only the root's top-level children are yielded; with
    full_document=True every element is (in completion order —
    children before parents).

    Accepts a file path or a file-like object (``io.StringIO`` /
    ``io.BytesIO``). Only "end" events are
    supported. Names are the QNames as written. Malformed or
    truncated input raises ParseError when iteration ends
    (libleptris 1.9.4+).

    The perf opt-outs ``skip_dup_detection`` /
    ``skip_source_positions`` (libleptris 1.9.284+) skip the
    duplicate-attribute scan and per-byte position accounting —
    diagnostics-free workloads get ~13% back. Duplicate attributes
    are then admitted silently (first value wins) instead of failing
    the walk.
    """
    requested = tuple(events) if not isinstance(events, str) else (events,)
    if requested != ("end",):
        raise ValueError("only 'end' events are supported")
    mode = 1 if full_document else 0
    flags = ((8 if skip_dup_detection else 0)
             | (16 if skip_source_positions else 0))
    if hasattr(source, "read"):
        data = source.read()
        if isinstance(data, str):
            data = data.encode("utf-8")
        if _docmod._ACCEL is None and not _docmod._ACCEL_RESOLVED:
            _docmod._resolve_accel()
        # start + address in one C call (no cffi call, no pointer
        # cast); free rides the same accelerator entry.
        iterator_addr = _docmod._ACCEL.iterparse_new(data, mode, flags)
        if iterator_addr is None:
            raise ParseError("iterparse could not start")
        keepalive = data
    else:
        from . import _ffi as _binding

        import os

        path = os.fspath(source)
        if isinstance(path, str):
            path = path.encode("utf-8")
        iterator = _binding.lib.leptris_iterparse_new_file_ex_flags(
            path, mode, flags)
        if iterator == _binding.ffi.NULL:
            raise ParseError("iterparse could not start")
        iterator_addr = int(_binding.ffi.cast("uintptr_t", iterator))
        keepalive = None

    sentinel = _BorrowedDocument()
    accel = _docmod._ACCEL

    # leptris_iterparse_new_ex retains the buffer and reads it lazily
    # in bounded slices; a bytes object dropped at call return is
    # freed memory the iterator still reads — the generator holds it
    # for the iterator's lifetime (flaky mis-parses, SIGSEGV).

    def generate():
        _ = keepalive  # capture: keeps the input buffer alive
        try:
            while True:
                # next + wrap in one C call; the element is borrowed
                # until the following call (the iterator's contract)
                element = accel.iterparse_next(iterator_addr, sentinel)
                if element is None:
                    from . import _ffi as _binding

                    error = _binding.lib.leptris_iterparse_error(
                        _binding.ffi.cast("LeptrisIterparse", iterator_addr))
                    if error != _binding.ffi.NULL:
                        message = _binding.ffi.string(error).decode(
                            "utf-8", "replace"
                        )
                        if message:
                            raise ParseError(message)
                    return
                yield ("end", element)
        finally:
            accel.iterparse_free(iterator_addr)

    return generate()

