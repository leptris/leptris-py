"""Clark-notation write helpers.

Parsed trees report tags as ``{uri}local`` (lxml / ElementTree Clark
notation) and ``find`` / ``findall`` accept that form.  The write
path mirrors it: :meth:`Document.create_element`,
:meth:`Element.create_child` and :meth:`Element.set` accept Clark
names and emit the namespace declaration the serialized output
needs, so the result is well-formed XML whose tag reads back as
``{uri}local``.

Prefix choice, in order:

- an in-scope declaration already bound to the URI is reused (a
  default binding for element names, a prefixed binding for both
  element and attribute names);
- a prefix registered through :func:`register_namespace`
  (``xml.etree.ElementTree.register_namespace`` semantics);
- a generated ``ns0``, ``ns1``, ... prefix that does not collide
  with any prefix already in scope.

The XML namespace (``xml:lang`` and friends) rides its reserved
prefix and needs no declaration.
"""

from __future__ import annotations

import re

from . import _ffi
from .error import LeptrisError

XML_NS = "http://www.w3.org/XML/1998/namespace"

# uri -> prefix ("" is the default namespace).  Mirrors
# xml.etree.ElementTree's register_namespace map.
_NAMESPACE_MAP = {}

# distinct from None, which is itself a prefix value (the default
# namespace declaration)
_MISSING = object()

_RESERVED_PREFIX = re.compile(r"ns\d+$")


def register_namespace(prefix, uri):
    """Register a namespace prefix (ElementTree / lxml semantics).

    The prefix is used whenever a Clark name ``{uri}local`` written
    through the create path needs a new declaration.  An empty prefix
    registers ``uri`` as the default namespace (element names only).
    Registering a prefix again replaces the earlier binding for that
    prefix or for that URI.
    """
    if not isinstance(prefix, str) or not isinstance(uri, str):
        raise TypeError("prefix and uri must be strings")
    if _RESERVED_PREFIX.match(prefix):
        raise ValueError("Prefix format reserved for internal use")
    for existing_uri, existing_prefix in list(_NAMESPACE_MAP.items()):
        if existing_uri == uri or existing_prefix == prefix:
            del _NAMESPACE_MAP[existing_uri]
    _NAMESPACE_MAP[uri] = prefix


def split(name):
    """Split a Clark name ``{uri}local`` into ``(uri, local)``.

    Returns ``None`` for a plain name (no leading ``{``).  Raises
    ValueError for malformed Clark notation (lxml's ``Element``
    rejects the same shapes).
    """
    if not name.startswith("{"):
        return None
    end = name.find("}")
    if end < 0:
        raise ValueError(f"malformed Clark name {name!r}: missing '}}'")
    uri = name[1:end]
    local = name[end + 1:]
    if not local:
        raise ValueError(f"malformed Clark name {name!r}: empty local name")
    if "{" in uri or "{" in local or "}" in local:
        raise ValueError(f"malformed Clark name {name!r}: nested braces")
    if ":" in local:
        raise ValueError(
            f"malformed Clark name {name!r}: local name must not"
            " contain ':'"
        )
    return uri, local


def is_clark(name):
    """True when ``name`` starts with '{' (a Clark name candidate)."""
    return name.startswith("{")


# -- engine helpers -----------------------------------------------------


def _encode(text):
    return text.encode("utf-8")


def _string(ptr):
    if ptr == _ffi.ffi.NULL:
        return None
    return _ffi.ffi.string(ptr).decode("utf-8")


def _declared(raw):
    """``(prefix_or_None, uri)`` pairs declared directly on ``raw``."""
    lib = _ffi.lib
    items = []
    for index in range(lib.leptris_element_namespace_count(raw)):
        items.append(
            (
                _string(lib.leptris_element_namespace_decl_prefix(raw, index)),
                _string(lib.leptris_element_namespace_decl_uri(raw, index)),
            )
        )
    return items


def _in_scope(raw):
    """``(prefix_or_None, uri)`` pairs in scope at ``raw``, nearest
    declaration first; a prefix shadowed by a nearer declaration
    appears once."""
    lib = _ffi.lib
    null = _ffi.ffi.NULL
    seen = set()
    items = []
    node = raw
    while node != null:
        for prefix, uri in _declared(node):
            if prefix not in seen:
                seen.add(prefix)
                items.append((prefix, uri))
        node = lib.leptris_element_parent(node)
    return items


def _find_prefix(raw, uri):
    """The in-scope prefix bound to ``uri`` (None for the default
    namespace), or ``_MISSING``."""
    for prefix, decl_uri in _in_scope(raw):
        if decl_uri == uri:
            return prefix
    return _MISSING


def _in_scope_uri(raw, prefix):
    """The URI bound to ``prefix`` at ``raw``, or ``_MISSING``."""
    for decl_prefix, uri in _in_scope(raw):
        if decl_prefix == prefix:
            return uri
    return _MISSING


def _fresh_prefix(raw):
    used = {prefix for prefix, _uri in _in_scope(raw) if prefix}
    used.update(("xml", "xmlns"))
    index = 0
    while f"ns{index}" in used:
        index += 1
    return f"ns{index}"


def _choose_prefix(raw, uri, *, allow_default):
    """Prefix to declare for ``uri`` at ``raw``.

    Returns None for the default namespace (``allow_default`` only),
    a registered prefix when one is set and not shadowing a
    different in-scope binding, else a fresh ``nsN`` prefix.
    """
    registered = _NAMESPACE_MAP.get(uri)
    if registered is not None:
        if registered == "":
            if allow_default:
                return None
        else:
            bound = _in_scope_uri(raw, registered)
            if bound is _MISSING or bound == uri:
                return registered
    return _fresh_prefix(raw)


def _add_declaration(raw, prefix, uri):
    lib, ffi = _ffi.lib, _ffi.ffi
    prefix_c = ffi.NULL if prefix is None else _encode(prefix)
    rc = lib.leptris_element_add_namespace_definition(
        raw, prefix_c, _encode(uri)
    )
    if rc != 0:
        raise LeptrisError(
            f"add_namespace_definition failed (status {rc})"
        )


# -- public helpers -----------------------------------------------------


def declare(raw, prefix, uri):
    """Add an explicit namespace declaration (prefix None / '' means
    the default namespace) on the element."""
    if not isinstance(uri, str):
        raise TypeError("namespace URI must be a str")
    if prefix is not None and not isinstance(prefix, str):
        raise TypeError("namespace prefix must be a str or None")
    _add_declaration(raw, prefix or None, uri)


def bind_element_namespace(raw, uri):
    """Give a freshly created element (named with its local part)
    namespace ``uri`` so its tag reads ``{uri}local`` and the
    serialized tree is well-formed.

    Reuses an in-scope declaration when one exists; otherwise
    declares one on the element itself (self-contained, so a detached
    element still serializes well-formed).  An empty URI
    (``"{}local"``) means explicitly no namespace: an inherited
    default namespace is detached with ``xmlns=""``.
    """
    lib = _ffi.lib
    if not uri:
        if _string(lib.leptris_element_namespace(raw)) is not None:
            rc = lib.leptris_element_set_namespace(raw, _ffi.ffi.NULL)
            if rc != 0:
                raise LeptrisError(f"set_namespace failed (status {rc})")
        return
    if _string(lib.leptris_element_namespace(raw)) == uri:
        return
    prefix = _find_prefix(raw, uri)
    if prefix is not _MISSING:
        # A prefixed declaration is in scope: adopt its prefix.
        rc = lib.leptris_element_set_namespace(raw, _encode(uri))
        if rc != 0:
            raise LeptrisError(f"set_namespace failed (status {rc})")
        return
    chosen = _choose_prefix(raw, uri, allow_default=True)
    _add_declaration(raw, chosen, uri)
    if chosen is None:
        # the default declaration resolves the unprefixed name to uri
        return
    rc = lib.leptris_element_set_namespace(raw, _encode(uri))
    if rc != 0:
        raise LeptrisError(f"set_namespace failed (status {rc})")


def attribute_qname(raw, uri, local):
    """The QName to hand to ``leptris_element_set_attribute`` for a
    Clark attribute name ``{uri}local``.

    Reuses an in-scope prefix bound to ``uri``; otherwise declares a
    prefix on ``raw``.  An attribute can never ride the default
    namespace, so a default-only binding gets a generated prefix.
    """
    if not uri:
        return local
    if uri == XML_NS:
        return f"xml:{local}"
    prefix = _find_prefix(raw, uri)
    if prefix is _MISSING or prefix is None:
        prefix = _choose_prefix(raw, uri, allow_default=False)
        if _in_scope_uri(raw, prefix) != uri:
            _add_declaration(raw, prefix, uri)
    return f"{prefix}:{local}"
