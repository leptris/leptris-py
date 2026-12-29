"""lxml-compatible ``leptris.etree`` facade.

Libraries that already switch between lxml and ElementTree can target
this module without an adapter of their own:

- :class:`Element` / :func:`SubElement` build elements without an
  explicit :class:`~leptris.Document` (an unattached element rides a
  hidden document until it is appended to a tree);
- :meth:`~leptris.Element.append` / :meth:`~leptris.Element.insert`
  move elements between trees (lxml's cross-tree move semantics);
  :meth:`~leptris.Element.remove` detaches a child, and element
  equality is identity on the underlying node (``parent[0] == child``);
- :class:`XMLParser` carries the parse options and :func:`parse` /
  :func:`fromstring` accept it; a strict parse rejects an undeclared
  namespace prefix with :class:`XMLSyntaxError` (lxml parity);
- :func:`register_namespace` picks the prefixes used when Clark
  names (``"{uri}local"``) are written;
- :class:`XMLSchema` wraps :class:`leptris.xsd.XSD` with lxml's
  ``file=`` keyword; ``validate`` accepts an Element built by
  :func:`Element` (document-less), and ``error_log`` entries carry
  ``.message`` (plus ``.line`` / ``.column`` / ``.kind``);
- :class:`XPathEvalError` is the etree spelling of the binding's
  :class:`~leptris.XPathError`.

Clark-notation names are accepted by the create path
(:func:`Element`, :func:`SubElement`, :meth:`.set()`); the namespace
declaration the serialized output needs is emitted, so every tree
serializes as well-formed XML.
"""

from __future__ import annotations

import abc
import os

from . import _clark, _ffi
from .api import tostring as _tostring
from .document import Document
from .element import Element as _CoreElement
from .error import LeptrisError, ParseError, XPathError, XSDError
from .xsd import XSD

__all__ = [
    "DocumentInvalid",
    "Element",
    "ElementTree",
    "ParseError",
    "QName",
    "SubElement",
    "XMLParser",
    "XMLSchema",
    "XMLSchemaError",
    "XMLSyntaxError",
    "XPathError",
    "XPathEvalError",
    "fromstring",
    "iselement",
    "parse",
    "register_namespace",
    "tostring",
]

# lxml's etree.XMLSyntaxError is the parse error type
XMLSyntaxError = ParseError

# lxml's etree.XPathEvalError (an XPathError subclass there): the
# binding raises XPathError, so the etree spelling aliases it and
# every XPath failure is catchable under either name.
XPathEvalError = XPathError


class XMLSchemaError(XSDError):
    """Raised when an XSD schema cannot be compiled."""


class DocumentInvalid(LeptrisError):
    """Raised by :meth:`XMLSchema.assertValid` when a document does
    not validate against the schema."""


class QName:
    """Qualified name (lxml's ``etree.QName``).

    ``QName("{uri}local")``, ``QName("uri", "local")`` or
    ``QName("local")``; ``str(qname)`` is the Clark spelling,
    ``localname`` / ``namespace`` the parts.
    """

    __slots__ = ("_local", "_uri")

    def __init__(self, text_or_uri, tag=None):
        if not isinstance(text_or_uri, str):
            raise TypeError("QName requires a string")
        if tag is None:
            if text_or_uri.startswith("{"):
                uri, local = _clark.split(text_or_uri)
            else:
                uri, local = None, text_or_uri
        else:
            if not isinstance(tag, str):
                raise TypeError("QName tag must be a string")
            uri, local = text_or_uri or None, tag
        if not local:
            raise ValueError("QName requires a local name")
        self._uri = uri
        self._local = local

    @property
    def localname(self) -> str:
        return self._local

    @property
    def namespace(self):
        return self._uri

    @property
    def text(self) -> str:
        if self._uri:
            return f"{{{self._uri}}}{self._local}"
        return self._local

    def __str__(self) -> str:
        return self.text

    def __repr__(self) -> str:
        return f"QName({self.text!r})"

    def __eq__(self, other) -> bool:
        if isinstance(other, QName):
            return (
                self._local == other._local
                and self._uri == other._uri
            )
        if isinstance(other, str):
            return self.text == other
        return NotImplemented

    def __ne__(self, other):
        result = self.__eq__(other)
        if result is NotImplemented:
            return result
        return not result

    def __hash__(self) -> int:
        return hash(self.text)


def _merge_attrib(attrib, extra):
    merged = {}
    if attrib:
        if not isinstance(attrib, dict):
            try:
                attrib = dict(attrib)
            except (TypeError, ValueError):
                raise TypeError("attrib must be a mapping") from None
        merged.update(attrib)
    merged.update(extra)
    return merged


def _declare_nsmap(element, nsmap):
    for prefix, namespace in nsmap.items():
        if prefix is not None and not isinstance(prefix, str):
            raise TypeError("nsmap prefix must be a str or None")
        if not isinstance(namespace, str):
            raise TypeError("nsmap namespace must be a str")
        _clark.declare(element._cd(), prefix, namespace)


def _set_attributes(element, attrib, extra):
    for name, value in _merge_attrib(attrib, extra).items():
        if not isinstance(name, str):
            name = str(name)
        if not isinstance(value, str):
            value = str(value)
        element.set(name, value)


def _split_tag(tag):
    if not isinstance(tag, str):
        raise TypeError("tag must be a string")
    if not tag:
        raise ValueError("tag must be a non-empty string")
    if tag.startswith("{"):
        uri, local = _clark.split(tag)
    else:
        uri, local = None, tag
    return uri, local


class Element(abc.ABC):
    """Element factory (lxml's ``etree.Element``).

    ``Element(tag, attrib=None, nsmap=None, **extra)`` creates an
    element that is not attached to any tree.  It is owned by a
    hidden document that goes away with the element, or when the
    element is appended into another tree (a cross-tree append moves
    the subtree).

    ``tag`` may use Clark notation (``"{uri}local"``); the namespace
    declaration is emitted (``nsmap`` wins when it binds the URI).
    ``attrib`` and ``**extra`` are the attributes to set.

    Every :class:`leptris.Element` (including parsed ones) answers
    ``isinstance(element, etree.Element)``.
    """

    def __new__(cls, tag, attrib=None, nsmap=None, **extra):
        document = Document.create()
        uri, local = _split_tag(tag)
        element = document.create_element(local)
        if nsmap:
            _declare_nsmap(element, nsmap)
        if uri is not None:
            _clark.bind_element_namespace(element._cd(), uri)
        _set_attributes(element, attrib, extra)
        return element

    def __init__(self, tag, attrib=None, nsmap=None, **extra):
        # __new__ returns a core Element, which answers isinstance
        # via __subclasshook__; absorb the constructor arguments.
        pass

    @classmethod
    def __subclasshook__(cls, candidate):
        if cls is Element and issubclass(candidate, _CoreElement):
            return True
        return NotImplemented


def SubElement(parent, tag, attrib=None, nsmap=None, **extra):
    """Create a child element under ``parent`` and return it
    (lxml's ``etree.SubElement``)."""
    if not isinstance(parent, _CoreElement):
        raise TypeError("expected an Element parent")
    uri, local = _split_tag(tag)
    child = parent.create_child(local)
    if nsmap:
        _declare_nsmap(child, nsmap)
    if uri is not None:
        _clark.bind_element_namespace(child._cd(), uri)
    _set_attributes(child, attrib, extra)
    return child


def iselement(element):
    """True when ``element`` is an Element (lxml's ``iselement``)."""
    return isinstance(element, _CoreElement)


def register_namespace(prefix, uri):
    """Register a namespace prefix (``xml.etree.ElementTree`` /
    lxml semantics): the prefix is used whenever a Clark name
    ``"{uri}local"`` written through the create path needs a new
    declaration.  An empty prefix registers the default namespace."""
    _clark.register_namespace(prefix, uri)


class XMLParser:
    """lxml-compatible parser configuration.

    Options mapped to :meth:`leptris.Document.parse`:
    ``recover``, ``remove_blank_text``, ``attribute_defaults`` (and
    the binding's ``skip_dup_detection`` / ``skip_source_positions``
    perf opt-outs).  lxml's remaining tuning keywords (``huge_tree``,
    ``remove_comments``, ``resolve_entities``, ...) are accepted for
    API compatibility and ignored — libleptris has no tree-size cap
    to lift.
    """

    def __init__(
        self,
        encoding=None,
        attribute_defaults=False,
        dtd_validation=False,
        load_dtd=False,
        no_network=True,
        ns_clean=False,
        recover=False,
        remove_blank_text=False,
        remove_comments=False,
        remove_pis=False,
        strip_cdata=True,
        collect_ids=True,
        compact=True,
        resolve_entities=True,
        huge_tree=False,
        target=None,
        schema=None,
        **kwargs,
    ):
        self.encoding = encoding
        self.attribute_defaults = bool(attribute_defaults)
        self.dtd_validation = bool(dtd_validation)
        self.load_dtd = bool(load_dtd)
        self.no_network = bool(no_network)
        self.ns_clean = bool(ns_clean)
        self.recover = bool(recover)
        self.remove_blank_text = bool(remove_blank_text)
        self.remove_comments = bool(remove_comments)
        self.remove_pis = bool(remove_pis)
        self.strip_cdata = bool(strip_cdata)
        self.collect_ids = bool(collect_ids)
        self.compact = bool(compact)
        self.resolve_entities = bool(resolve_entities)
        self.huge_tree = bool(huge_tree)
        self.target = target
        self.schema = schema
        self.skip_dup_detection = bool(
            kwargs.pop("skip_dup_detection", False)
        )
        self.skip_source_positions = bool(
            kwargs.pop("skip_source_positions", False)
        )
        # remaining tuning keywords are accepted for compatibility
        self.extra_options = kwargs

    def _parse_kwargs(self):
        return {
            "recover": self.recover,
            "attribute_defaults": self.attribute_defaults,
            "remove_blank_text": self.remove_blank_text,
            "skip_dup_detection": self.skip_dup_detection,
            "skip_source_positions": self.skip_source_positions,
        }

    def __repr__(self):
        return (
            f"<XMLParser recover={self.recover}"
            f" remove_blank_text={self.remove_blank_text}"
            f" huge_tree={self.huge_tree}>"
        )


def _parser_kwargs(parser):
    if parser is None:
        return {}
    if not isinstance(parser, XMLParser):
        raise TypeError("parser must be an XMLParser")
    return parser._parse_kwargs()


def _unbound_prefix_error(prefix, local, owner, element):
    if owner is None:
        message = f"Namespace prefix {prefix} on {local} is not defined"
    else:
        message = (
            f"Namespace prefix {prefix} for {local} on {owner}"
            " is not defined"
        )
    line = element.sourceline
    if line:
        message = f"{message}, line {line}"
    return XMLSyntaxError(message)


def _check_namespace_prefixes(document):
    """Namespace well-formedness for a strict parse (``XMLParser``
    ``recover=False`` parity with lxml).

    The engine's strict parse admits an undeclared prefix (the name
    keeps its prefix and resolves to no namespace URI); lxml raises
    ``XMLSyntaxError``. Walk the parsed tree once: only an element
    carrying a prefix, or a prefixed attribute name, can fail."""
    root = document.getroot()
    if root is None:
        return
    lib = _ffi.lib
    null = _ffi.ffi.NULL
    for element in root.iter():
        prefix = element.prefix
        if prefix is not None and element.namespace is None:
            raise _unbound_prefix_error(
                prefix, element.tag, None, element
            )
        for name in element.keys():
            attr_prefix, colon, local = name.partition(":")
            if not colon or not attr_prefix:
                continue
            resolved = lib.leptris_element_namespace_for_prefix(
                element._cd(), attr_prefix.encode("utf-8")
            )
            if resolved == null:
                raise _unbound_prefix_error(
                    attr_prefix, local, element.tag, element
                )


def fromstring(text, parser=None):
    """Parse XML from a str or bytes; returns the root Element.

    ``parser`` is an :class:`XMLParser` (or ``None`` for defaults).
    A strict parse (``recover=False``, the default) raises
    :class:`XMLSyntaxError` on an undeclared namespace prefix, as
    lxml does; ``recover=True`` keeps the best-effort tree.
    """
    kwargs = _parser_kwargs(parser)
    document = Document.parse(text, **kwargs)
    if not kwargs.get("recover"):
        _check_namespace_prefixes(document)
    return document.getroot()


def parse(source, parser=None, base_url=None):
    """Parse XML from a file path or file-like object into a
    :class:`leptris.Document` — the ElementTree analogue, so
    ``tree.getroot()`` answers the root Element.

    ``parser`` is an :class:`XMLParser` carrying the parse options
    (when its options are all default, a path parse keeps the
    file-backed fast path).  ``base_url`` is accepted for lxml API
    compatibility and ignored.  A strict parse raises
    :class:`XMLSyntaxError` on an undeclared namespace prefix.
    """
    kwargs = _parser_kwargs(parser)
    if hasattr(source, "read"):
        data = source.read()
        if isinstance(data, str):
            data = data.encode("utf-8")
        document = Document.parse(data, **kwargs)
    else:
        path = os.fspath(source)
        if not any(kwargs.values()):
            document = Document.parse_file(path)
        else:
            with open(path, "rb") as handle:
                data = handle.read()
            document = Document.parse(data, **kwargs)
    if not kwargs.get("recover"):
        _check_namespace_prefixes(document)
    return document


def tostring(
    element_or_tree,
    *,
    encoding=None,
    method="xml",
    xml_declaration=None,
    pretty_print=False,
    with_tail=True,
    standalone=None,
    doctype=None,
    **kwargs,
):
    """Serialize an Element subtree or Document (lxml's
    ``etree.tostring``): bytes by default, ``encoding="unicode"`` for
    str."""
    if method in ("xml", None):
        c_method = None
    elif method == "html":
        c_method = "html"
    elif method == "text":
        raise NotImplementedError("method='text' is not supported")
    else:
        raise ValueError(f"unknown method {method!r}")
    return _tostring(
        element_or_tree,
        encoding=encoding,
        pretty_print=pretty_print,
        xml_declaration=xml_declaration,
        method=c_method,
    )


class XMLSchema:
    """lxml-compatible XSD schema wrapper over
    :class:`leptris.xsd.XSD`.

    ``XMLSchema(file=path)`` compiles from a file (relative
    ``xs:include`` / ``xs:import`` / ``xs:redefine`` schemaLocations
    resolve against the schema's directory); ``XMLSchema(doc)``
    compiles from a Document, Element, or schema text/bytes.

    ``validate(target)`` returns bool, ``assertValid(target)`` raises
    :class:`DocumentInvalid` on failure, ``error_log`` lists the last
    validation's failures.
    """

    def __init__(self, etree=None, *, file=None, **kwargs):
        if file is not None:
            if etree is not None:
                raise ValueError(
                    "pass either a schema tree or file=, not both"
                )
            try:
                self._xsd = XSD.from_file(file)
            except XSDError as error:
                raise XMLSchemaError(str(error)) from error
            return
        if etree is None:
            raise ValueError("XMLSchema requires a schema tree or file=")
        if isinstance(etree, (_CoreElement, Document)):
            source = _tostring(etree, encoding="unicode")
        elif isinstance(etree, (str, bytes)):
            source = etree
        else:
            raise TypeError(
                "XMLSchema expects a Document, Element, or schema"
                " text/bytes"
            )
        try:
            self._xsd = XSD(source)
        except XSDError as error:
            raise XMLSchemaError(str(error)) from error

    def validate(self, etree):
        """Validate a Document or Element against the schema.

        An Element built by :func:`Element` (or :func:`SubElement`)
        without an attached document is validatable too: it is
        validated as the root of a copy, the caller's tree untouched.
        """
        if not isinstance(etree, (Document, _CoreElement)):
            raise TypeError("expected a Document or Element")
        return self._xsd.validate(etree)

    def assertValid(self, etree):
        """Validate and raise :class:`DocumentInvalid` on failure."""
        if not self.validate(etree):
            detail = "; ".join(self.error_log) or (
                "document is not valid against the schema"
            )
            raise DocumentInvalid(detail)

    def is_valid(self, etree):
        """Alias for :meth:`validate` (lxml 6 spelling)."""
        return self.validate(etree)

    @property
    def error_log(self):
        """Every failure from the last :meth:`validate` call, as
        error entries (``str`` subclasses carrying lxml's log-entry
        fields: ``message``, ``line``, ``column``, ``level``, plus
        the engine's ``kind`` / ``component``)."""
        return list(self._xsd.error_log)

    def close(self):
        self._xsd.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class ElementTree:
    """lxml-shaped ElementTree wrapper.

    ``ElementTree(root)`` wraps an Element (or Document);
    ``ElementTree(file=path, parser=parser)`` parses a tree; calling
    :func:`parse` directly returns a :class:`leptris.Document`, whose
    ``getroot()`` / ``write()`` already mirror this class.
    """

    __slots__ = ("_root", "_document")

    def __init__(self, element=None, file=None, parser=None):
        if file is not None:
            document = parse(file, parser)
            self._document = document
            self._root = document.getroot()
            return
        if isinstance(element, Document):
            self._document = element
            self._root = element.getroot()
            return
        if isinstance(element, _CoreElement):
            self._document = element.document
            self._root = element
            return
        if element is None:
            self._document = Document.create()
            self._root = None
            return
        raise TypeError("expected an Element, Document, or file=")

    def getroot(self):
        return self._root

    def write(
        self,
        file,
        *,
        encoding=None,
        xml_declaration=None,
        pretty_print=False,
        method="xml",
    ):
        if self._root is None:
            raise LeptrisError("empty ElementTree")
        data = tostring(
            self._root,
            encoding=encoding,
            xml_declaration=xml_declaration,
            pretty_print=pretty_print,
            method=method,
        )
        if hasattr(file, "write"):
            if isinstance(data, str):
                data = data.encode("utf-8")
            file.write(data)
        else:
            if isinstance(data, str):
                data = data.encode("utf-8")
            with open(os.fspath(file), "wb") as handle:
                handle.write(data)
