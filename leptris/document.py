"""Document — the ElementTree analogue; owns the tree, its pool, and
(when parsed from a string) the buffer the engine parsed in place.

Release it with close() (or the context manager); __del__ is a
last-resort safety net for CPython refcounting, not a contract.
"""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

from . import _clark, _ffi

from collections import namedtuple

ParseDiagnostic = namedtuple("ParseDiagnostic", ["kind", "message"])
ParseDiagnostic.__doc__ = (
    "One recover-class parse event: the diagnostic kind name"
    " (e.g. 'RECOVER') and the engine's message."
)
_DIAG_KIND_NAMES = {
    0: "INVALID",
    1: "NOT_ALLOWED_ANYWHERE",
    2: "NOT_ALLOWED_HERE",
    3: "NOT_ALLOWED_YET",
    4: "INCOMPLETE",
    5: "MISSING_REQUIRED_ATTR",
    6: "ATTR_NOT_ALLOWED",
    7: "ATTR_VALUE_INVALID",
    8: "CHAR_CONTENT_INVALID",
    9: "RECOVER",
    10: "MISMATCHED_TAG",
    11: "UNCLOSED_ELEMENT",
    12: "UNESCAPED_LT",
    13: "MALFORMED_ENTITY_REF",
}
from .error import LeptrisError, ParseError, status_message

# The compiled accelerator, resolved ONCE. ``from .element import
# _accel`` inside the per-document methods runs the import machinery
# on every call even for an already-loaded module (~0.3us each on
# CPython 3.10): parse(), root and close() paid three of them per
# small-document parse — most of the binding's fixed cost over a
# ~0.4us engine parse. element.py needs this module's names, so the
# deferral stays, but it happens once per process.
_ACCEL = None
_ACCEL_RESOLVED = False
# Bound accelerator entry points resolved once with _ACCEL (module
# attribute lookups and the classmethod seam dropped from the
# per-document fast paths, leptris-py#469).
_PARSE_DOCUMENT = None
_DOCUMENT_ROOT = None
_FFI_NULL = _ffi.ffi.NULL


def _check_strict_namespaces(accel, address):
    """Strict-parse namespace-prefix check (leptris-py#454): a
    prefixed element/attribute name with no in-scope declaration is
    rejected (lxml raises XMLSyntaxError; the engine accepts it)."""
    problem = accel.check_namespaces(address)
    if problem is None:
        return
    # the caller has not wrapped the document yet: release it first
    accel.close_document(address)
    is_attr, prefix, name, on, line = problem
    if is_attr:
        detail = (
            f"Namespace prefix {prefix} for attribute {name} on {on}"
            " is not defined"
        )
    else:
        detail = f"Namespace prefix {prefix} on {name} is not defined"
    if line:
        detail += f", line {line}"
    raise ParseError(detail)


def _make_document(cls, address, registry, buffer=None):
    """Construct a Document around an engine-produced tree
    (leptris-py#469): the plain-function body of ``Document._from_parts``
    so the accelerator can call it directly by reference."""
    doc = cls.__new__(cls)
    doc._ptr = _FFI_NULL
    doc._freed = False
    doc._accel_registry = registry
    doc._raw_addr = address
    doc._buffer = buffer
    return doc


def _resolve_accel():
    global _ACCEL, _ACCEL_RESOLVED, _PARSE_DOCUMENT, _DOCUMENT_ROOT
    _ACCEL_RESOLVED = True
    try:
        from .element import _accel
    except ImportError:  # pragma: no cover - accelerator not built
        _ACCEL = None
    else:
        _ACCEL = _accel
        _accel.set_document_factory(_make_document, Document, _FFI_NULL)
        _PARSE_DOCUMENT = _accel.parse_document
        _DOCUMENT_ROOT = _accel.document_root
    return _ACCEL


def serialize_options(
    encoding: Optional[str] = None,
    pretty_print: bool = False,
    xml_declaration: Optional[bool] = None,
) -> Tuple[object, List[object]]:
    """Build a LeptrisSerializeOptions (or NULL for defaults).

    Returns (pointer, keepalive) — the keepalive list must stay
    referenced until serialization completes.
    """
    ffi = _ffi.ffi
    declaration = xml_declaration
    if declaration is None:
        # lxml default: an explicit encoding implies a declaration.
        declaration = encoding is not None
    if not declaration and not pretty_print and encoding is None:
        return ffi.NULL, []
    options = ffi.new("LeptrisSerializeOptions*")
    keepalive = [options]
    options.indent = 2 if pretty_print else 0
    options.xml_declaration = 1 if declaration else 0
    if encoding is not None:
        buffer = ffi.new("char[]", encoding.encode("utf-8"))
        options.encoding = buffer
        keepalive.append(buffer)
    return options, keepalive


class Document:
    __slots__ = ("_ptr", "_freed", "_accel_registry", "_raw_addr", "_buffer",
                 "_accel_iter_cache")

    @classmethod
    def create(cls) -> "Document":
        """A fresh, empty document for programmatic construction.

        Pair with :meth:`create_element` and :meth:`set_root`, or
        build through :meth:`Element.create_child`. The tree
        serializes with the standard writers.

        .. versionadded:: 1.9.216.0
        """
        from .element import _accel

        registry = _accel.new_registry()
        addr = _ffi.lib.leptris_document_create()
        if addr == _ffi.ffi.NULL:
            raise LeptrisError("document_create failed")
        return cls._from_parts(
            int(_ffi.ffi.cast("uintptr_t", addr)), registry
        )

    def create_element(self, name, attrs=None) -> "Element":
        """Create an element owned by this document (unattached).

        With ``attrs`` (a name → value dict, libleptris 1.9.237+)
        the element and all its attributes are built in ONE C call
        (``leptris_element_new_with_attributes``).

        A Clark-notation name (``"{uri}local"``, the form parsed
        tags report) and Clark-notation attribute keys are accepted:
        the namespace declaration the serialized output needs is
        emitted (reusing an in-scope declaration, a prefix registered
        through :func:`leptris.etree.register_namespace`, or a fresh
        ``nsN`` prefix), so the result reads back as ``{uri}local``
        and serializes as well-formed XML.  Malformed Clark names
        raise ValueError.

        Attach it with :meth:`set_root`, or build in place with
        :meth:`Element.create_child`.

        .. versionadded:: 1.9.216.0
        .. versionchanged:: 1.9.237.0
            added ``attrs``.
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        if isinstance(name, str):
            name = name.encode("utf-8")
        if not isinstance(name, bytes) or not name:
            raise ValueError("element name must be a non-empty str")
        from .element import _accel

        namespace_uri = None
        if name[:1] == b"{":
            namespace_uri, local = _clark.split(name.decode("utf-8"))
            name = local.encode("utf-8")

        clark_attrs = None
        if attrs:
            if not isinstance(attrs, dict):
                raise TypeError("attrs must be a dict or None")
            if any(_clark.is_clark(str(attr_name)) for attr_name in attrs):
                plain_attrs = {}
                clark_attrs = []
                for attr_name, attr_value in attrs.items():
                    text_name = str(attr_name)
                    if _clark.is_clark(text_name):
                        attr_uri, attr_local = _clark.split(text_name)
                        clark_attrs.append(
                            (attr_uri, attr_local, str(attr_value))
                        )
                    else:
                        plain_attrs[text_name] = attr_value
                attrs = plain_attrs

        if attrs:
            names = list(attrs)
            name_arr = _ffi.ffi.new("const char*[]", len(names))
            value_arr = _ffi.ffi.new("const char*[]", len(names))
            keepalive = []
            for index, (attr_name, attr_value) in enumerate(
                attrs.items()
            ):
                name_c = _ffi.ffi.new(
                    "char[]", str(attr_name).encode("utf-8")
                )
                value_c = _ffi.ffi.new(
                    "char[]", str(attr_value).encode("utf-8")
                )
                name_arr[index] = name_c
                value_arr[index] = value_c
                keepalive.append(name_c)
                keepalive.append(value_c)
            raw = _ffi.lib.leptris_element_new_with_attributes(
                self._cd(), name, name_arr, value_arr, len(names)
            )
            del keepalive
        else:
            raw = _ffi.lib.leptris_element_create(self._cd(), name)
        if raw == _ffi.ffi.NULL:
            raise LeptrisError("element_create failed")
        if namespace_uri is not None:
            _clark.bind_element_namespace(raw, namespace_uri)
        element = _accel.create(
            int(_ffi.ffi.cast("uintptr_t", raw)),
            _ffi.ffi.cast("LeptrisElement", raw),
            self,
        )
        if clark_attrs:
            for attr_uri, attr_local, attr_value in clark_attrs:
                if attr_uri:
                    element.set(
                        f"{{{attr_uri}}}{attr_local}", attr_value
                    )
                else:
                    element.set(attr_local, attr_value)
        return element

    def set_root(self, element):
        """Attach ``element`` as this document's root; returns the
        INSTALLED element.

        A same-document element installs as itself. A foreign
        element (owned by another document) is ADOPTED BY COPY
        (libleptris 1.9.298+, leptris-ruby#371): the subtree is
        deep-copied into this document's pool, the source document
        loses the element (a source root leaves it rootless), and
        the returned wrapper is the NEW installed handle — keep
        working with the return value, not the passed element.

        .. versionchanged:: 1.9.298.0 returns the installed Element
           (was the Document); foreign roots adopt by copy
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        from .element import Element, _make

        if not isinstance(element, Element):
            raise TypeError("expected an Element")
        installed = _ffi.ffi.new("LeptrisElement*")
        rc = _ffi.lib.leptris_document_set_root_ex(
            self._cd(), element._cd(), installed
        )
        if rc != 0:
            raise LeptrisError(f"set_root failed (status {rc})")
        from .element import _accel

        _accel.clear_iter_cache(self)
        return _make(installed[0], self)

    # In-place parses retain pointers into the input buffer until
    # document_free; the view (which owns the bytearray) must outlive
    # the document. Dropped in close(), after the free.
    _from_parts = classmethod(_make_document)

    @classmethod
    def parse(
        cls,
        xml,
        *,
        recover: bool = False,
        attribute_defaults: bool = False,
        remove_blank_text: bool = False,
        skip_dup_detection: bool = False,
        skip_source_positions: bool = False,
        strict_wf: bool = False,
    ) -> "Document":
        """Parse XML. With recover=True structural errors keep the
        best-effort tree (XML_PARSE_RECOVER parity, libleptris
        1.9.344+): a close tag naming an open ancestor closes the
        intermediates implicitly, a stray close is dropped, and an
        element still open at EOF closes — each recovery records a
        parse diagnostic (see ``parse_diagnostics``); still-
        unrecoverable failures (e.g. encoding) yield an empty
        (rootless) Document instead of raising ParseError. With
        attribute_defaults=True,
        DTD ATTLIST default (and #FIXED) values materialize on
        matching elements (lxml applies them by default; the XML 1.0
        spec permits either — libleptris 1.9.8 defaults to excluding
        them, like ElementTree, and this binding follows unless
        asked). With remove_blank_text=True, whitespace-only text
        nodes are dropped at parse time (lxml's parser option of
        the same name) — ~35% faster on pretty-printed documents,
        and pretty-printing via tostring() re-indents anyway.

        Duplicate attributes: since libleptris 1.10.27 (#2545) the
        default strict lane rejects them (XML 1.0 Unique Att Spec,
        libxml2 parity) with ParseError; ``recover=True`` keeps the
        first definition and records a RECOVER diagnostic; with
        ``skip_dup_detection=True`` duplicates are admitted silently
        (first still wins for queries; no diagnostic). With
        ``skip_source_positions=True`` element source columns degrade
        to zeros (lines still resolve).

        With ``strict_wf=True`` (libleptris 1.10.x, leptris#2607) the
        C-side strict XML 1.0/1.1 + Namespaces in XML 1.0
        well-formedness pass runs before every parse lane: unbound
        element/attribute prefixes, reserved xml/xmlns declarations,
        duplicate expanded-name attributes (same namespace URI + local
        name under different prefixes), QName/NCName lexical errors,
        illegal characters (XML 1.1 restricted characters literal vs
        character reference) and undeclared entity references raise
        ParseError — even with recover=True. The pass validates UTF-8
        input; a document declaring a non-UTF-8 encoding raises
        ParseError when strict_wf is requested."""
        # One-dispatch fast path: the writable copy, the declaration
        # sniff, the in-place engine parse, the registry and the
        # wrapper all happen in one accelerator call. None back means
        # the cold path below owns this input (non-UTF-8 declared
        # encoding, unsupported type, empty input, or a parse failure
        # whose error the cold path reports — or retries through
        # encoding auto-detection).
        if type(xml) is str or isinstance(xml, (bytes, bytearray)):
            parse_document = _PARSE_DOCUMENT
            if parse_document is None:
                if not _ACCEL_RESOLVED:
                    _resolve_accel()
                parse_document = _PARSE_DOCUMENT
            if parse_document is not None:
                if (recover or attribute_defaults or remove_blank_text
                        or skip_dup_detection or skip_source_positions
                        or strict_wf):
                    doc = parse_document(
                        xml,
                        recover,
                        (1 if remove_blank_text else 0)
                        | (2 if attribute_defaults else 0)
                        | (8 if skip_dup_detection else 0)
                        | (16 if skip_source_positions else 0)
                        | (512 if strict_wf else 0),
                        cls,
                    )
                else:
                    doc = parse_document(xml, False, 0, cls)
                if doc is not None:
                    return doc
        if isinstance(xml, str):
            xml = xml.encode("utf-8")
        if not isinstance(xml, (bytes, bytearray, memoryview)):
            raise TypeError("xml must be str or bytes")
        data = bytearray(xml)  # writable copy: the engine may parse in place
        if not data:
            raise ParseError("parse error: empty input")
        from .element import _accel

        # A declared non-UTF-8 encoding must bypass the fast path:
        # the engine's UTF-8 parse is lenient and would "succeed"
        # with unconverted bytes instead of failing into the retry.
        head = bytes(data[:512])
        if b"encoding=" in head:
            import re

            match = re.search(
                rb"encoding\s*=\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]",
                head,
                re.I,
            )
            if match and match.group(1).lower() not in (
                b"utf-8", b"utf8", b"us-ascii", b"ascii"
            ):
                if strict_wf:
                    enc = match.group(1).decode("ascii", "replace")
                    raise ParseError(
                        "strict_wf validates UTF-8 input "
                        f"(document declares encoding {enc})"
                    )
                address, registry, status = _accel.parse_with_encoding(
                    bytes(data), recover
                )
                if address is None:
                    raise ParseError(status_message(status))
                if not recover:
                    _check_strict_namespaces(_accel, address)
                return cls._from_parts(address, registry)

        view = _ffi.ffi.from_buffer("char[]", data)
        address, registry, status = _accel.parse_inplace(
            int(_ffi.ffi.cast("uintptr_t", view)),
            len(data),
            recover,
            (1 if remove_blank_text else 0)
            | (2 if attribute_defaults else 0)
            | (8 if skip_dup_detection else 0)
            | (16 if skip_source_positions else 0)
            | (512 if strict_wf else 0),
        )
        if address is None and not recover and not strict_wf:
            # Non-UTF-8 encodings fail the UTF-8 fast path; retry
            # through the engine's encoding auto-detection (BOM,
            # declaration, heuristic — UTF-16/32 and single-byte
            # alike, content converted to UTF-8 since libleptris
            # 1.9.15/#613): lxml parity at zero fast-path cost.
            address, registry, status = _accel.parse_with_encoding(
                bytes(data), recover
            )
            if address is not None:
                _check_strict_namespaces(_accel, address)
                return cls._from_parts(address, registry)
        if address is None:
            raise ParseError(status_message(status))
        if not recover:
            _check_strict_namespaces(_accel, address)
        return cls._from_parts(address, registry, view)

    @classmethod
    def parse_file(cls, path) -> "Document":
        path = os.fspath(path)
        if isinstance(path, str):
            path = path.encode("utf-8")
        from .element import _accel

        address, registry, status = _accel.parse_file(path)
        if address is None:
            raise ParseError(status_message(status))
        return cls._from_parts(address, registry)  # file parse copies internally

    def _cd(self):
        """cffi handle for cold cffi paths, created lazily."""
        ptr = self._ptr
        if ptr == _ffi.ffi.NULL:
            ptr = _ffi.ffi.cast("LeptrisDocument", self._raw_addr)
            self._ptr = ptr
        return ptr

    @property
    def root(self) -> Optional["Element"]:
        if self._freed:
            raise LeptrisError("operation on a closed document")
        document_root = _DOCUMENT_ROOT
        if document_root is None:
            if not _ACCEL_RESOLVED:
                _resolve_accel()
            document_root = _DOCUMENT_ROOT

        return document_root(self._raw_addr, self)

    def getroot(self) -> Optional["Element"]:
        return self.root

    @property
    def doctype(self):
        """The DOCTYPE declaration as ``(name, public_id,
        system_id)``, or None when absent.

        HTML documents record the doctype since libleptris 1.9.116
        (WHATWG mode lowercases the name; html4 preserves it).
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        lib = _ffi.lib
        dt = lib.leptris_document_internal_subset(self._cd())
        if dt == _ffi.ffi.NULL:
            return None

        def _text(ptr):
            return (
                _ffi.ffi.string(ptr).decode("utf-8", "replace")
                if ptr != _ffi.ffi.NULL
                else None
            )

        return (
            _text(lib.leptris_doctype_get_name(dt)),
            _text(lib.leptris_doctype_get_public_id(dt)),
            _text(lib.leptris_doctype_get_system_id(dt)),
        )

    def toplevel_comments(self) -> List[str]:
        """Document-level comments outside the root (prolog then epilog).

        Requires libleptris 1.9.3+. Contents are the text between the
        markers; the markers themselves are not included.
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        lib, ffi = _ffi.lib, _ffi.ffi
        doc = self._cd()
        count = lib.leptris_document_comment_count(doc)
        items = []
        for index in range(count):
            ptr = lib.leptris_document_comment_content(doc, index)
            items.append(
                ffi.string(ptr).decode("utf-8") if ptr != ffi.NULL else ""
            )
        return items

    def toplevel_pis(self) -> List[Tuple[str, Optional[str]]]:
        """Document-level processing instructions outside the root.

        Returns (target, data) pairs. A dataless PI (<?target?>)
        yields data as the empty string (libleptris 1.9.3+).
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        lib, ffi = _ffi.lib, _ffi.ffi
        doc = self._cd()
        count = lib.leptris_document_pi_count(doc)
        items = []
        for index in range(count):
            target = lib.leptris_document_pi_target(doc, index)
            data = lib.leptris_document_pi_data(doc, index)
            items.append(
                (
                    ffi.string(target).decode("utf-8") if target != ffi.NULL else "",
                    (
                        ffi.string(data).decode("utf-8")
                        if data != ffi.NULL
                        else None
                    ),
                )
            )
        return items

    def xpath(self, expression: str, *, context=None, namespaces=None,
              variables=None, version=None):
        if self._freed:
            raise LeptrisError("operation on a closed document")
        from .xpath import _version_flag

        _version_flag(version)
        if version is None and variables is None:
            from .xpath import _c_evaluate

            items = _c_evaluate(self, context, expression, namespaces)
            if items is not None:
                return items
        if version is None and variables is not None:
            from .xpath import _c_evaluate_vars

            items = _c_evaluate_vars(
                self, context, expression, variables
            )
            if items is not None:
                return items
        from .xpath import _XPathEngine

        return _XPathEngine.evaluate(
            self, context, expression, namespaces=namespaces,
            variables=variables, version=version,
        )

    def write(
        self,
        file,
        *,
        encoding: Optional[str] = None,
        pretty_print: bool = False,
        xml_declaration: Optional[bool] = None,
        method: Optional[str] = None,
    ) -> None:
        if self._freed:
            raise LeptrisError("operation on a closed document")
        if hasattr(file, "write"):
            from .api import tostring

            file.write(
                tostring(
                    self,
                    encoding=encoding,
                    pretty_print=pretty_print,
                    xml_declaration=xml_declaration,
                    method=method,
                )
            )
            return
        if method == "html":
            if isinstance(path := os.fspath(file), str):
                path = path.encode("utf-8")
            options, _keepalive = serialize_options(
                encoding, pretty_print, xml_declaration
            )
            status = _ffi.lib.leptris_document_save_html(
                self._cd(), path, options
            )
            if status != 0:
                raise LeptrisError(status_message(status))
            return
        path = os.fspath(file)
        if isinstance(path, str):
            path = path.encode("utf-8")
        options, _keepalive = serialize_options(encoding, pretty_print, xml_declaration)
        status = _ffi.lib.leptris_document_save_file(self._cd(), path, options)
        if status != 0:
            raise LeptrisError(status_message(status))

    def save_html(
        self,
        path,
        *,
        encoding: Optional[str] = None,
        pretty_print: bool = False,
        indent_html: bool = False,
    ) -> None:
        """Save as HTML (libleptris 1.9.225+): void-element shapes
        and block layout regardless of the document's flavor.

        ``indent_html`` (libleptris 1.9.340+) nests the layout —
        content following mixed text stays indented instead of the
        historical newline-only shape; meaningful with
        ``pretty_print``.

        .. versionadded:: 1.9.226.0
        """
        if indent_html:
            from .api import tostring

            text = tostring(self.getroot(), method="html",
                            pretty_print=True, indent_html=True)
            data = (
                text.encode("utf-8")
                if isinstance(text, str) else text
            )
            with open(os.fspath(path), "wb") as handle:
                handle.write(data)
            return
        self.write(
            path,
            encoding=encoding,
            pretty_print=pretty_print,
            xml_declaration=False,
            method="html",
        )

    @property
    def version(self) -> Optional[str]:
        """The XML declaration's version (None when absent; the
        engine default is "1.0" for parsed docs)."""
        if self._freed:
            raise LeptrisError("operation on a closed document")
        from ._ffi import lib, ffi

        value = lib.leptris_document_version(self._cd())
        return ffi.string(value).decode("utf-8", "replace") if value != ffi.NULL else None

    @property
    def standalone(self) -> Optional[bool]:
        """The XML declaration's standalone flag (None when the
        declaration carries no standalone attribute)."""
        if self._freed:
            raise LeptrisError("operation on a closed document")
        from ._ffi import lib

        # The engine signals absence with -1.
        value = lib.leptris_document_standalone(self._cd())
        return None if value < 0 else bool(value)

    def process_xinclude(self, base_url: Optional[str] = None) -> "Document":
        if self._freed:
            raise LeptrisError("operation on a closed document")
        base = base_url.encode("utf-8") if base_url is not None else _ffi.ffi.NULL
        rc = _ffi.lib.leptris_xinclude_process(self._cd(), base)
        if rc != 0:
            raise LeptrisError("XInclude processing failed")
        from .element import _accel

        _accel.clear_iter_cache(self)
        return self

    @property
    def parse_diagnostics(self):
        """Recover-class events recorded while parsing this
        document (libleptris 1.9.206+): the input was not
        conformant, the document is still usable (e.g. duplicate
        attributes under ``recover=True``). One
        :class:`ParseDiagnostic` (kind, message) per event; empty for
        a clean parse.

        .. versionadded:: 1.9.208.0
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        lib, ffi = _ffi.lib, _ffi.ffi
        count = lib.leptris_document_parse_diag_count(self._cd())
        out = []
        for index in range(count):
            kind = ffi.new("LeptrisDiagKind*")
            buf = ffi.new("char[256]")
            if not lib.leptris_document_parse_diag(
                self._cd(), index, kind, buf, 256
            ):
                break
            out.append(ParseDiagnostic(
                kind=_DIAG_KIND_NAMES.get(kind[0], f"kind{kind[0]}"),
                message=ffi.string(buf).decode("utf-8", "replace"),
            ))
        return out

    def clear_declaration(self) -> "Document":
        """Un-set the XML declaration: serialization emits none,
        exactly as if the input had none. Idempotent.

        .. versionadded:: 1.9.204.0
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        _ffi.lib.leptris_document_clear_declaration(self._cd())
        return self

    def remove_doctype(self) -> bool:
        """Un-set the document's DOCTYPE (libleptris 1.9.204+).

        Returns True when a DOCTYPE was removed, False when the
        document had none.

        .. versionadded:: 1.9.204.0
        """
        if self._freed:
            raise LeptrisError("operation on a closed document")
        rc = _ffi.lib.leptris_document_remove_doctype(self._cd())
        if rc == 0:
            from .element import _accel

            _accel.clear_iter_cache(self)
            return True
        if rc == -6:  # LEPTRIS_ERROR_NOT_FOUND
            return False
        raise LeptrisError(f"remove_doctype failed (status {rc})")

    def close(self) -> None:
        if not self._freed:
            accel = _ACCEL
            if accel is None:
                if not _ACCEL_RESOLVED:
                    _resolve_accel()
                accel = _ACCEL
            registry = getattr(self, "_accel_registry", None)
            if accel is not None:
                accel.release_document(self._raw_addr, registry)
            self._accel_iter_cache = None
            self._freed = True
            self._ptr = _FFI_NULL
            self._buffer = None

    @property
    def closed(self) -> bool:
        return self._freed

    def __enter__(self) -> "Document":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # close() is idempotent and never raises; as __del__ it skips the
    # wrapper frame on every refcount-zero document drop.
    __del__ = close
