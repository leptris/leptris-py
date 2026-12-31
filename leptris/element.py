"""Element — lxml-compatible view over LeptrisElement.

Elements are owned by their parent Document; they are never freed
directly. Element objects keep a reference to the Document so the
tree cannot outlive its pool.

``tag`` uses lxml's Clark notation (``{uri}local``). ``text``/``tail``
follow the ElementTree model: computed from the adjacent node-level
text and CDATA runs (runs merge, as lxml's default parser does),
NOT from the C API's whole-subtree concatenated ``element_text``.
"""

from __future__ import annotations

import re
from typing import Iterator, Optional

from . import _clark, _ffi
from .error import LeptrisError

_QNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")
_QNAME_OK = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*(::.*)?$")



class _ElementMethods:
    """Method host: the API surface attached onto the C heap type in
    _leptrisaccel (allocation and the hot accessors live there)."""

    __slots__ = ()

    @property
    def document(self) -> "Document":
        return self._document

    @property
    def sourceline(self) -> int:
        """The 1-based source line this element's tag was parsed
        from, or 0 for unknown/programmatically created nodes —
        lxml's ``sourceline`` (libleptris 1.9.180+). The engine also
        records Jing-convention columns; they are not exposed."""
        position = _ffi.ffi.new("LeptrisSourcePosition*")
        _ffi.lib.leptris_node_source_position(self._raw(), position)
        return position.line

    def _check_alive(self) -> None:
        if self._document.closed:
            raise LeptrisError("operation on a closed document")

    def _child_at(self, index: int) -> "Element":
        ptr = _ffi.lib.leptris_element_child(self._cd(), index)
        if ptr == _ffi.ffi.NULL:
            raise IndexError("child index out of range")
        return _make(ptr, self._document)

    def _py_getitem(self, index):
        # C fast path handles plain ints when the accelerator is
        # bound; this covers slices (and is the whole implementation
        # in pure mode).
        self._check_alive()
        count = _ffi.lib.leptris_element_child_count(self._cd())
        if isinstance(index, slice):
            return [self._child_at(i) for i in range(*index.indices(count))]
        if index < 0:
            index += count
        if not 0 <= index < count:
            raise IndexError("child index out of range")
        return self._child_at(index)

    def __iter__(self) -> Iterator["Element"]:
        self._check_alive()
        return iter(_accel.children(self))

    def create_child(self, name, attrs=None) -> "Element":
        """Create + append a child element in one call
        (libleptris 1.9.216+). The child is owned by this
        element's document. With ``attrs`` (1.9.237+) the child
        is built through the single-crossing
        ``leptris_element_new_with_attributes`` entry.

        Clark-notation names and attribute keys (``"{uri}local"``)
        are accepted; the namespace declaration the serialized
        output needs is emitted (see
        :meth:`Document.create_element`).

        .. versionadded:: 1.9.216.0
        """
        self._check_alive()
        if isinstance(name, str):
            name = name.encode("utf-8")
        if not isinstance(name, bytes) or not name:
            raise ValueError("element name must be a non-empty str")
        from .document import Document

        document = self._document
        if document is None or document._freed:
            raise LeptrisError("operation on a closed document")

        if name[:1] == b"{" or (
            attrs
            and isinstance(attrs, dict)
            and any(_clark.is_clark(str(k)) for k in attrs)
        ):
            return self._create_clark_child(name, attrs)
        if attrs:
            child = document.create_element(name, attrs)
            rc = _ffi.lib.leptris_element_append_child(
                self._cd(), child._cd()
            )
            if rc != 0:
                raise LeptrisError(f"append failed (status {rc})")
            _accel.clear_iter_cache(document)
            return child
        raw = _ffi.lib.leptris_element_create_child(
            self._cd(), name
        )
        if raw == _ffi.ffi.NULL:
            raise LeptrisError("element_create_child failed")
        _accel.clear_iter_cache(document)
        return _accel.create(
            int(_ffi.ffi.cast("uintptr_t", raw)),
            _ffi.ffi.cast("LeptrisElement", raw),
            document,
        )

    def _create_clark_child(self, name: bytes, attrs) -> "Element":
        """Clark-aware child construction: create the element with
        its local name (so the parent's in-scope declarations are
        visible once attached), attach it, then bind the namespace
        and set Clark attributes."""
        document = self._document
        if attrs is not None and not isinstance(attrs, dict):
            raise TypeError("attrs must be a dict or None")
        if name[:1] == b"{":
            namespace_uri, local = _clark.split(name.decode("utf-8"))
        else:
            namespace_uri, local = None, name.decode("utf-8")
        plain_attrs = None
        clark_attrs = []
        if attrs:
            plain_attrs = {}
            for attr_name, attr_value in attrs.items():
                text_name = str(attr_name)
                if _clark.is_clark(text_name):
                    attr_uri, attr_local = _clark.split(text_name)
                    clark_attrs.append((attr_uri, attr_local, attr_value))
                else:
                    plain_attrs[text_name] = attr_value
        child = document.create_element(local, plain_attrs)
        rc = _ffi.lib.leptris_element_append_child(
            self._cd(), child._cd()
        )
        if rc != 0:
            raise LeptrisError(f"append failed (status {rc})")
        if namespace_uri is not None:
            _clark.bind_element_namespace(child._cd(), namespace_uri)
        for attr_uri, attr_local, attr_value in clark_attrs:
            if attr_uri:
                child.set(f"{{{attr_uri}}}{attr_local}", attr_value)
            else:
                child.set(attr_local, attr_value)
        _accel.clear_iter_cache(document)
        return child

    def _adopt_foreign(self, child: "Element") -> None:
        """Move a foreign child's subtree into this element's
        document in one engine pass (``leptris_document_adopt_move``,
        libleptris 1.10+, #1548): the source loses the subtree and
        the caller's element object is re-homed onto the moved node
        (lxml's cross-tree ``append`` moves the element)."""
        from .document import Document

        document = self._document
        source = child._document
        if source is None or not isinstance(source, Document):
            raise TypeError("cannot adopt an element with no owning document")
        if source.closed:
            raise LeptrisError("operation on a closed document")
        ffi = _ffi.ffi
        moved = ffi.new("LeptrisElement*")
        rc = _ffi.lib.leptris_document_adopt_move(
            document._cd(), source._cd(), child._cd(), moved
        )
        if rc != 0:
            raise LeptrisError(f"adopt failed (status {rc})")
        _accel.clear_iter_cache(source)
        _accel.rebase(
            child, int(ffi.cast("uintptr_t", moved[0])), document
        )

    def append(self, child) -> None:
        """Append a child element.

        A child owned by another document is MOVED into this
        element's document (libleptris 1.10+: one-pass re-home,
        ``leptris_document_adopt_move``) and the caller's element
        object follows the installed node — lxml's cross-tree
        ``append`` semantics; a child already in this document is
        appended (or moved here from its current parent).

        .. versionadded:: 1.9.216.0
        """
        self._check_alive()
        if not isinstance(child, Element):
            raise TypeError("expected an Element")
        child._check_alive()
        if child._document is not self._document:
            self._adopt_foreign(child)
        rc = _ffi.lib.leptris_element_append_child(
            self._cd(), child._cd()
        )
        if rc != 0:
            raise LeptrisError(f"append failed (status {rc})")
        _accel.clear_iter_cache(self._document)

    def insert(self, index: int, child) -> None:
        """Insert ``child`` before this element's child at
        ``index`` (lxml's ``.insert()``).

        ``index`` follows list semantics — negative indices count
        from the end and clamp at the start, an index past the last
        child appends. A child owned by another document is moved
        into this element's document (see :meth:`append`).
        """
        self._check_alive()
        if not isinstance(child, Element):
            raise TypeError("expected an Element")
        child._check_alive()
        if not isinstance(index, int):
            raise TypeError("index must be an int")
        if child._document is not self._document:
            self._adopt_foreign(child)
        count = _ffi.lib.leptris_element_child_count(self._cd())
        if index < 0:
            index += count
        if index < 0:
            index = 0
        if index >= count:
            rc = _ffi.lib.leptris_element_append_child(
                self._cd(), child._cd()
            )
        else:
            sibling = _ffi.lib.leptris_element_child(self._cd(), index)
            if sibling == child._cd():
                # already at this position: lxml insert is a no-op
                return
            rc = _ffi.lib.leptris_element_insert_before(
                sibling, child._cd()
            )
        if rc != 0:
            raise LeptrisError(f"insert failed (status {rc})")
        _accel.clear_iter_cache(self._document)

    def remove(self, child) -> None:
        """Remove a direct child element (lxml's ``.remove()``).

        Raises ``ValueError`` (lxml's message) when ``child`` is not
        a child of this element — including a grandchild, a foreign
        document's element, or an already-removed child. The removed
        element stays usable and detached. Text runs around the
        child are node-level siblings of this element in this
        binding's model and stay in place.
        """
        self._check_alive()
        if not isinstance(child, Element):
            raise TypeError("expected an Element")
        child._check_alive()
        if child._document is not self._document:
            raise ValueError("Element is not a child of this node.")
        rc = _ffi.lib.leptris_element_remove_child(
            self._cd(), child._cd()
        )
        if rc != 0:
            raise ValueError("Element is not a child of this node.")
        _accel.clear_iter_cache(self._document)

    def set(self, name, value) -> None:
        """Set an attribute (lxml's ``.set()``; libleptris 1.9.216+).

        A Clark-notation attribute name (``"{uri}local"``) is
        accepted: a namespace declaration is emitted on the element
        (reusing an in-scope prefix, a registered one, or a fresh
        ``nsN`` prefix) so the serialized attribute is well-formed
        and :meth:`get` answers the Clark spelling.

        .. versionadded:: 1.9.216.0
        """
        self._check_alive()
        name_text = None
        if isinstance(name, str):
            name_text = name
        elif isinstance(name, bytes):
            try:
                name_text = name.decode("utf-8")
            except UnicodeDecodeError:
                name_text = None
        if name_text is not None and name_text[:1] == "{":
            uri, local = _clark.split(name_text)
            name = _clark.attribute_qname(self._cd(), uri, local)
        if isinstance(name, str):
            name = name.encode("utf-8")
        if isinstance(value, str):
            value = value.encode("utf-8")
        rc = _ffi.lib.leptris_element_set_attribute(
            self._cd(), name, value
        )
        if rc != 0:
            raise LeptrisError(f"set_attribute failed (status {rc})")
        _accel.clear_iter_cache(self._document)
        _accel.clear_attrib_cache(self)

    def visit_entering(self, visit) -> None:
        """Walk this subtree in document order, calling
        ``visit(node, depth)`` ONCE per node as it is entered
        (libleptris 1.9.232+, ``leptris_node_visit_entering``):
        elements are not re-visited after their subtree -- half the
        callbacks of a full enter/leave walk. ``depth`` is 0 at this
        element. One C call; nodes are wrapped lazily in the
        callback.

        The walk is read-only: mutating the tree from the callback
        is not supported (engine contract).

        .. versionadded:: 1.9.232.0
        """
        self._check_alive()
        document = self._document
        if document is None or document._freed:
            raise LeptrisError("operation on a closed document")
        ffi = _ffi.ffi
        lib = _ffi.lib
        from .node import Node

        def trampoline(_user_data, node, entering, depth):
            ptr = ffi.cast("LeptrisNodeRef", node)
            if lib.leptris_node_get_type(ptr) == _ffi.NODE_ELEMENT:
                visit(_make(ptr, document), depth)
            else:
                visit(Node(ptr, document), depth)

        cb = ffi.callback(
            "void(void*, LeptrisNodeRef, int, int)"
        )(trampoline)
        lib.leptris_node_visit_entering(
            ffi.cast("LeptrisNodeRef", self._cd()), cb, ffi.NULL
        )

    def attribute_pairs(self, *, ns: bool = False) -> list:
        """All attributes in one C pass (libleptris 1.9.216+):
        ``(name, value)`` pairs, replacing the per-attribute walk
        on hot paths that touch every attribute.

        With ``ns=True`` (libleptris 1.9.353+, #1689): ``(name,
        value, prefix, uri)`` 4-tuples read through the
        attributes-snapshot face — the prefix as spelled, the URI
        resolved through the element's in-scope declarations
        (#1664 semantics); no-namespace attributes carry
        ``(None, None)``.

        .. versionadded:: 1.9.216.0
        .. versionchanged:: 1.9.353.0
           added ``ns``.
        """
        self._check_alive()
        return _accel.attribute_pairs(self, ns)

    def iter(self, tag: Optional[str] = None) -> Iterator["Element"]:
        # The C cursor walks first_child/next_sibling/parent directly —
        # no expression is built and no engine evaluation happens, so
        # the descendant-or-self root omission (leptris/leptris#557)
        # cannot bite here. The accelerator's poison check raises the
        # same LeptrisError for a closed document; the pure-Python
        # filter fallback below keeps the explicit alive check.
        if tag is None or tag == "*":
            return _accel.subtree_iter_all(self)
        if tag.startswith("{") and "}" in tag:
            uri, local = tag[1:].split("}", 1)
            return _accel.subtree_iter(self, True, uri, local)
        if _QNAME.match(tag):
            return _accel.subtree_iter(self, True, None, tag)
        self._check_alive()
        return self._iter_filter(tag)

    def _iter_filter(self, tag) -> Iterator["Element"]:
        # Names that are not expressible as an XPath name test
        # (lxml treats them as non-matching filters).
        if self.tag == tag:
            yield self
        for child in self:
            yield from child._iter_filter(tag)

    def iterdescendants(self, tag: Optional[str] = None) -> Iterator["Element"]:
        self._check_alive()
        if tag is None or tag == "*":
            return _accel.subtree_iter(self, False, None, None)
        if tag.startswith("{") and "}" in tag:
            uri, local = tag[1:].split("}", 1)
            return _accel.subtree_iter(self, False, uri, local)
        if _QNAME.match(tag):
            return _accel.subtree_iter(self, False, None, tag)
        return self._iter_descendants_filter(tag)

    def _iter_descendants_filter(self, tag) -> Iterator["Element"]:
        for child in self:
            yield from child._iter_filter(tag)

    def to_node(self) -> "Node":
        from .node import Node

        return Node(_ffi.lib.leptris_element_as_node(self._cd()), self._document)

    # -- queries ---------------------------------------------------------

    def xpath(self, expression: str, *, namespaces=None, variables=None,
              version=None):
        from .xpath import _version_flag

        _version_flag(version)
        if version is None and variables is None:
            items = _c_evaluate(self._document, self, expression, namespaces)
            if items is not None:
                return items
        return self._document.xpath(
            expression, context=self, namespaces=namespaces,
            variables=variables, version=version,
        )

    def findall(self, path: str, namespaces=None) -> list:
        if "{" in path or namespaces:
            expression, extra = expand_clark_names(path, namespaces)
            merged = dict(namespaces) if namespaces else {}
            merged.update(extra)
            items = _c_evaluate(self._document, self, expression, merged or None)
            if items is not None:
                return items
            return self._document.xpath(
                expression, context=self, namespaces=merged or None
            )
        if _QNAME_OK.match(path):
            # plain path: straight to the all-C evaluator
            items = _c_evaluate(self._document, self, path, None)
            if items is not None:
                return items
            return self._document.xpath(path, context=self)
        expression, extra = expand_clark_names(path, namespaces)
        return self._document.xpath(
            expression, context=self, namespaces=extra or None
        )

    def find(self, path: str, namespaces=None) -> Optional["Element"]:
        self._check_alive()
        if namespaces is None and "{" not in path:
            raw = self._raw
            if _accel is not None:
                if "/" in path:
                    # plain multi-step path: first-match walk, no list
                    steps = path.split("/")
                    if steps and all(_QNAME.match(s) for s in steps):
                        return _accel.find_path(raw, steps, self._document)
                elif _QNAME_OK.match(path):
                    return _accel.find_first(raw, path, self._document)
        results = self.findall(path, namespaces)
        return results[0] if results else None

    def digest(self, drop_whitespace: bool = False,
               attr_order: bool = False) -> int:
        """On-demand content digest of this subtree (Merkle hash).

        Stable across processes: element name/prefix/namespace,
        attributes sorted by (namespace, local), children
        recursively in document order; text/CDATA/comment/PI hash
        their content. Equality implies subtree equivalence under
        the flags; inequality implies nothing — descend and decide.

        - drop_whitespace=True: whitespace-only text nodes are
          skipped (logically-equivalent pretty-printed trees hash
          equal).
        - attr_order=True (libleptris 1.9.208+): attributes hash in
          DOCUMENT order instead of the sorted canonical order —
          equality then additionally implies attribute-order
          identity, and documents differing only in attribute
          order hash DIFFERENT.

        Zero cost when never called.
        """
        self._check_alive()
        flags = (1 if drop_whitespace else 0) | (2 if attr_order else 0)
        return _ffi.lib.leptris_node_digest(
            _ffi.ffi.cast("LeptrisNodeRef", self._cd()),
            flags,
        )

    def findtext(self, path: str, default=None, namespaces=None) -> Optional[str]:
        found = self.find(path, namespaces)
        if found is None:
            return default
        text = found.text
        return text if text is not None else default

    def _cd(self):
        """cffi handle for this element, created lazily when the C
        fast paths produced it without one."""
        ptr = self._ptr
        if ptr is None:
            ptr = _ffi.ffi.cast("LeptrisElement", self._raw)
            self._ptr = ptr
        return ptr

    def __repr__(self) -> str:
        return f"<Element {self.tag!r} at {id(self):#x}>"

    def __eq__(self, other):
        """lxml element identity: two wrappers are equal when they
        denote the same node of the same document (an element equals
        itself; two parses never compare equal)."""
        if self is other:
            return True
        if not isinstance(other, Element):
            return NotImplemented
        document = self._document
        if document is None or document is not other._document:
            return False
        if document.closed:
            return False
        return self._raw == other._raw

    def __hash__(self):
        document = self._document
        if document is None or document.closed:
            return object.__hash__(self)
        return hash((self._raw, id(document)))


from . import _leptrisaccel as _accel
from .xpath import _c_evaluate, expand_clark_names

# The C heap type is self-describing: a member it provides (hot
# accessors, slots) resolves to something beyond object's default, so
# it is left alone — the ownership contract has one home, the C module.
Element = _accel.Element
_TYPE_MACHINERY = frozenset(
    ("__slots__", "__module__", "__dict__", "__weakref__",
     "__doc__", "__qualname__")
)
for _name, _value in _ElementMethods.__dict__.items():
    if _name in _TYPE_MACHINERY:
        continue
    if getattr(Element, _name, None) is getattr(object, _name, None):
        setattr(Element, _name, _value)


def _element_init(self, _ptr, document):
    self._ptr = _ptr
    self._document = document
    self._raw = int(_ffi.ffi.cast("uintptr_t", _ptr))


Element.__init__ = _element_init

# The C itertext returns a list; the API contract is an iterator.
_itertext_c = Element.itertext
Element.itertext = lambda self: iter(_itertext_c(self))


def _make(_ptr, document):
    return _accel.create(int(_ffi.ffi.cast("uintptr_t", _ptr)), _ptr, document)


def _materialize(buffer, document):
    count = len(buffer)
    return _accel.materialize(
        _ffi.ffi.unpack(buffer, count),
        document,
        _ffi.ffi.unpack(_ffi.ffi.cast("uintptr_t*", buffer), count),
    )


_lib = _ffi.lib
# Fns declaration order in _leptrisaccel.c is the protocol: this
# tuple must list the libleptris symbols in exactly that order.
_BIND_NAMES = (
    "leptris_element_name",
    "leptris_element_namespace",
    "leptris_element_attribute",
    "leptris_element_attribute_ns",
    "leptris_element_child",
    "leptris_element_child_count",
    "leptris_element_as_node",
    "leptris_node_first_child",
    "leptris_node_next_sibling",
    "leptris_node_get_type",
    "leptris_text_node_get_content",
    "leptris_cdata_node_get_content",
    "leptris_element_first_child_any",
    "leptris_element_prefix",
    "leptris_element_previous_sibling_any",
    "leptris_element_set_text",
    "leptris_element_attribute_count",
    "leptris_element_attribute_pairs",
    "leptris_element_attribute_int",
    "leptris_element_attribute_double",
    "leptris_element_attribute_bool",
    "leptris_element_first_attribute",
    "leptris_attribute_next",
    "leptris_attribute_get_name",
    "leptris_attribute_get_value",
    "leptris_element_parent",
    "leptris_element_next_sibling_any",
    "leptris_node_line",
    "leptris_xpath_eval",
    "leptris_xpath_result_type",
    "leptris_xpath_result_count",
    "leptris_xpath_result_get_nodes",
    "leptris_xpath_result_free",
    "leptris_xpath_result_number",
    "leptris_xpath_result_boolean",
    "leptris_xpath_result_string",
    "leptris_free_string",
    "leptris_xpath_ns_set_new",
    "leptris_xpath_ns_set_free",
    "leptris_xpath_ns_set_add",
    "leptris_xpath_eval_ns",
    "leptris_element_serialize",
    "leptris_element_serialize_into",
    "leptris_document_serialize",
    "leptris_parse_string",
    "leptris_parse_string_ex",
    "leptris_parse_file",
    "leptris_document_root",
    "leptris_document_free",
    "leptris_xpath_compiled_eval",
    "leptris_xpath_compiled_eval_ns",
    "leptris_parse_string_inplace",
    "leptris_xpath_variable_set_new",
    "leptris_xpath_variable_set_free",
    "leptris_xpath_variable_set_boolean",
    "leptris_xpath_variable_set_number",
    "leptris_xpath_variable_set_string",
    "leptris_xpath_compiled_eval_vars",
    "leptris_parse_string_with_encoding",
    "leptris_xpath_compiled_eval_ns_vars",
    "leptris_iterparse_next",
    "leptris_plan_value_kind",
    "leptris_plan_value_name",
    "leptris_plan_value_type_tag",
    "leptris_plan_value_string",
    "leptris_plan_value_length",
    "leptris_plan_value_position",
    "leptris_plan_value_count",
    "leptris_plan_value_at",
    "leptris_plan_value_int",
    "leptris_plan_value_float",
    "leptris_plan_value_bool",
    "leptris_plan_value_attribute",
    "leptris_xpath_eval_with_vars_context",
    "leptris_sax_recorder_records",
    "leptris_sax_recorder_arena",
    "leptris_xquery_eval",
    "leptris_plan_value_attribute_count",
    "leptris_plan_value_attributes_snapshot",
    "leptris_element_attributes_snapshot",
    "leptris_iterparse_new_ex_flags",
    "leptris_iterparse_free",
    "leptris_attribute_namespace_uri",
    "leptris_element_remove_child",
    "leptris_element_insert_before",
    "leptris_element_insert_after",
    "leptris_text_node_create",
    "leptris_text_node_set_content",
    "leptris_cdata_node_set_content",
    "leptris_parse_html4_string",
    "leptris_parse_html_string",
    "leptris_element_serialize_ext_sized",
    "leptris_document_serialize_ext_sized",
    "leptris_document_serialize_html",
)
_accel.bind(
    [
        int(_ffi.ffi.cast("uintptr_t", getattr(_lib, name)))
        for name in _BIND_NAMES
    ],
    LeptrisError,
)
