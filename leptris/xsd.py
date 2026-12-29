"""W3C XML Schema (XSD) — tier 1 (libleptris 1.9.319+, #1075):
compile a schema and validate lexical values.

Tier-1 scope: the top-level declaration model (xs:element /
xs:attribute / xs:simpleType / xs:complexType / xs:group /
xs:attributeGroup / xs:notation), built-in datatype lexical
validation, user simpleType validation with restriction facets, and
INSTANCE VALIDATION with enumerated errors (slices 3+4,
libleptris 1.9.321+ — element declarations, attribute rows with
typed values, text lexical checks, and content models via NFA).
Identity constraints are later slices.
"""

from __future__ import annotations

from . import _engine, _ffi
from .error import XSDError


class XSDErrorEntry(str):
    """One XSD validation failure — a ``str`` carrying the engine's
    message text (string consumers keep working) plus the structured
    finding fields (libleptris 1.9.382+, ``leptris_xsd_error_report``):

    - ``message``: the same text ``str(entry)`` returns;
    - ``line`` / ``column``: the instance source position (1-based,
      0 when unknown);
    - ``kind``: the engine's stable failure class (``"element-decl"``,
      ``"attribute-use"``, ``"content-model"``, ``"simpleType-facet"``,
      ``"type-resolution"``, ``"assertion"``,
      ``"identity-constraint"``);
    - ``component``: the declaring schema component's name, or None;
    - ``level``: always 2 — lxml's ``ErrorLevels.ERROR`` (every
      validation failure is an error).
    """

    level = 2

    def __new__(cls, message, *, line=0, column=0, kind=None,
                component=None):
        entry = super().__new__(cls, message)
        entry.message = message
        entry.line = line
        entry.column = column
        entry.kind = kind
        entry.component = component
        return entry

    def __repr__(self) -> str:
        return (
            f"XSDErrorEntry({str(self)!r}, line={self.line},"
            f" column={self.column}, kind={self.kind!r})"
        )


def _decode(char):
    if char == _ffi.ffi.NULL:
        return None
    return _ffi.ffi.string(char).decode("utf-8", "replace")


def _rooted_copy(element):
    """A fresh document whose root is a copy of ``element``.

    ``leptris_element_copy`` deep-copies the subtree into the new
    document (the source element and its tree stay intact), and
    installing the copy as the root gives the engine's validator the
    document root it walks."""
    from .document import Document
    from .element import _make

    document = Document.create()
    raw = _ffi.lib.leptris_element_copy(element._cd(), document._cd())
    if raw == _ffi.ffi.NULL:
        document.close()
        raise XSDError("xsd_validate: could not copy the element")
    document.set_root(_make(raw, document))
    return document


class XSD(_engine.CompiledSource):
    """A compiled XSD schema: declaration model plus lexical
    validation of built-in and user simple types."""

    @staticmethod
    def _parse(encoded, length):
        # xsd_compile returns an ERROR-CARRYING handle on failure
        # (xsd_error says why) — the compiled-source base raises on
        # NULL only, so the error path is surfaced by __init__ via
        # error() below, and the handle still needs freeing.
        return _ffi.lib.leptris_xsd_compile(
            encoded, length, _ffi.ffi.NULL
        )

    _free = _ffi.lib.leptris_xsd_free
    _label = "XSD schema"
    _error = XSDError

    def __init__(self, text):
        super().__init__(text)
        if self.error() is not None:
            detail = self.error()
            handle = self._handle
            self._handle = None
            if handle is not None:
                _ffi.lib.leptris_xsd_free(handle)
            raise XSDError(f"XSD schema invalid: {detail}")

    def error(self):
        """The last compile error detail, or ``None`` when the
        schema is valid (engine-owned; lives until :meth:`close`)."""
        char = _ffi.lib.leptris_xsd_error(self._handle)
        return (
            _ffi.ffi.string(char).decode("utf-8", "replace")
            if char != _ffi.ffi.NULL
            else None
        )

    @property
    def declaration_count(self) -> int:
        """Top-level schema declarations compiled (0 is valid)."""
        return _ffi.lib.leptris_xsd_declaration_count(self._handle)

    def valid_builtin(self, builtin: str, lexical: str) -> bool | None:
        """Validate ``lexical`` against the built-in datatype named
        ``builtin`` (the ``"xs:NAME"`` reference spelling).

        Returns ``True``/``False``; ``None`` when the name is not in
        the tier-1 built-in table.
        """
        rc = _ffi.lib.leptris_xsd_builtin_valid(
            builtin.encode("utf-8"), lexical.encode("utf-8")
        )
        return None if rc == -1 else bool(rc)

    @classmethod
    def from_file(cls, path) -> "XSD":
        """Compile a schema from a file path: relative
        ``xs:include`` / ``xs:import`` / ``xs:redefine``
        schemaLocations resolve against the schema's own directory
        (``leptris_xsd_compile_file``, libleptris 1.9.331+).

        .. versionadded:: 1.9.331.0
        """
        encoded = str(path).encode("utf-8")
        handle = _ffi.lib.leptris_xsd_compile_file(
            encoded, _ffi.ffi.NULL
        )
        if handle == _ffi.ffi.NULL:
            raise XSDError(
                f"XSD schema file could not be read: {path}"
            )
        obj = cls.__new__(cls)
        obj._source = encoded
        obj._handle = handle
        if obj.error() is not None:
            detail = obj.error()
            obj.close()
            raise XSDError(f"XSD schema invalid: {detail}")
        return obj

    def validate(self, document_or_element) -> bool:
        """Validate a Document (or an Element via its document)
        against the schema: element declarations by name, attribute
        rows (required use + typed values, lenient qualified
        spellings), text lexical checks for simple-typed elements,
        and child content models.

        An Element riding a rootless document — built by
        :meth:`Document.create_element` or ``etree.Element(tag)``,
        never attached — is validated as the root of a COPY of its
        subtree: the engine's validator walks a document root, and
        the caller's element (and its document) is left untouched.

        Failures accumulate on the schema and enumerate through
        :attr:`error_log` (the next :meth:`validate` replaces them).

        Nested element attributes are lexical-checked (the slice-4
        boundary closed in libleptris 1.9.331).

        .. versionadded:: 1.9.321.0
        """
        from .element import Element

        element = (
            document_or_element
            if isinstance(document_or_element, Element)
            else None
        )
        document = self._document(document_or_element)
        temporary = None
        if element is not None and document.root is None:
            # An unattached element rides a hidden rootless document;
            # materialize a rooted copy for the engine's document walk.
            temporary = _rooted_copy(element)
            document = temporary
        try:
            rc = _ffi.lib.leptris_xsd_validate(
                self._handle, document._cd()
            )
        finally:
            if temporary is not None:
                temporary.close()
        if rc == -1:
            raise XSDError("xsd_validate: bad arguments")
        return bool(rc)

    @property
    def error_log(self):
        """Every failure from the last :meth:`validate` call (empty
        for a valid document), as :class:`XSDErrorEntry` records —
        ``str`` subclasses carrying the engine message plus
        ``message`` / ``line`` / ``column`` / ``kind`` /
        ``component``."""
        lib, ffi = _ffi.lib, _ffi.ffi
        records_out = ffi.new("const LeptrisXsdErrorRecord**")
        count = lib.leptris_xsd_error_report(self._handle, records_out)
        out = []
        if count == 0 or records_out[0] == ffi.NULL:
            return out
        records = records_out[0]
        for i in range(count):
            record = records[i]
            out.append(
                XSDErrorEntry(
                    _decode(record.message) or "",
                    line=int(record.line),
                    column=int(record.column),
                    kind=_decode(record.kind),
                    component=_decode(record.component),
                )
            )
        return out

    def valid(self, type_name: str, lexical: str) -> bool | None:
        """Validate ``lexical`` against a user simpleType compiled
        into this schema, by local name — restriction chains
        validate every hop's facets.

        Returns ``True``/``False``; ``None`` when the schema has no
        such simpleType.
        """
        rc = _ffi.lib.leptris_xsd_simple_valid(
            self._handle,
            type_name.encode("utf-8"),
            lexical.encode("utf-8"),
        )
        return None if rc == -1 else bool(rc)
