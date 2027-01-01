"""XSLT 1.0 transformation — lxml's etree.XSLT shape.

Compile a stylesheet once, apply it to any number of documents:

    transform = leptris.XSLT(stylesheet_xml)
    result = transform(source_doc)          # -> Document
    leptris.tostring(result)

The engine ships the full XSLT 1.0 core plus EXSLT functions
(libleptris 1.9.1+); EXSLT registration is enabled on each result.

Transform-scoped extension functions (libleptris 1.10.37, #2686):
register Python callables on a compiled stylesheet with
:meth:`XSLT.register_function`; they are callable from transform
expressions of THIS stylesheet only — template ``select``/``match``
expressions, XPath predicates, attribute value templates ``{...}``,
``xsl:value-of`` / ``xsl:if`` / ``xsl:when`` tests, and top-level
params:

    transform = XSLT(stylesheet_xml)
    transform.register_function("urn:my", "double", 1, 1, lambda n: n * 2)
    transform.register_function(
        "urn:my", "keep", 1, 1,
        lambda nodes: any(n.tag == "item" for n in nodes),
    )
    transform(doc, params={"n": "my:double(21)"})
"""

from __future__ import annotations

import threading

from . import _engine, _ffi
from .document import Document
from .error import XSLTError, status_message
from .node import Node


class _FnAttributeNode(Node):
    """Synthetic attribute node from an extension-function node-set
    argument. The engine's public callback API has no per-node
    accessor for synthetic attribute nodes, so only a single-node
    set's XPath string value (the attribute's value) is recoverable;
    ``content`` exposes it, ``None`` for multi-node sets."""

    __slots__ = ("_value",)

    def __init__(self, ptr, document, value):
        super().__init__(ptr, document)
        self._value = value

    @property
    def type(self):
        return _ffi.NODE_ATTRIBUTE

    @property
    def content(self):
        return self._value

# Thread-local stack of source documents currently being transformed:
# callbacks resolve borrowed node handles against the document of the
# apply in flight, and concurrent transforms of one stylesheet do not
# share this state.
_ACTIVE_DOCUMENTS = threading.local()


def _push_document(document):
    stack = getattr(_ACTIVE_DOCUMENTS, "stack", None)
    if stack is None:
        stack = []
        _ACTIVE_DOCUMENTS.stack = stack
    stack.append(document)


def _active_document():
    stack = getattr(_ACTIVE_DOCUMENTS, "stack", None)
    return stack[-1] if stack else None


def _apply_failure() -> XSLTError:
    """XSLTError carrying the engine's thread-local transform detail
    (e.g. an extension-function failure message)."""
    message = _ffi.lib.leptris_last_error()
    if message != _ffi.ffi.NULL:
        detail = _ffi.ffi.string(message).decode("utf-8", "replace")
        if detail:
            return XSLTError(f"XSLT transformation failed: {detail}")
    return XSLTError("XSLT transformation failed")


def _decode_call_args(call):
    count = _ffi.lib.leptris_xslt_fn_arg_count(call)
    return [_decode_call_arg(call, index) for index in range(count)]


def _decode_call_arg(call, index):
    ffi = _ffi.ffi
    lib = _ffi.lib
    kind = lib.leptris_xslt_fn_arg_kind(call, index)
    if kind == _ffi.XSLT_FN_ARG_STRING:
        ptr = lib.leptris_xslt_fn_arg_string(call, index)
        return "" if ptr == ffi.NULL else ffi.string(ptr).decode("utf-8")
    if kind == _ffi.XSLT_FN_ARG_NUMBER:
        out = ffi.new("double*")
        if not lib.leptris_xslt_fn_arg_number(call, index, out):
            raise XSLTError(f"argument {index}: numeric value unavailable")
        return float(out[0])
    if kind == _ffi.XSLT_FN_ARG_BOOLEAN:
        out = ffi.new("int*")
        if not lib.leptris_xslt_fn_arg_boolean(call, index, out):
            raise XSLTError(f"argument {index}: boolean value unavailable")
        return bool(out[0])
    if kind == _ffi.XSLT_FN_ARG_NODESET:
        return _decode_node_set_arg(call, index)
    if kind == _ffi.XSLT_FN_ARG_SEQUENCE:
        count = lib.leptris_xslt_fn_arg_item_count(call, index)
        items = []
        for item_index in range(count):
            ptr = lib.leptris_xslt_fn_arg_item_string(
                call, index, item_index
            )
            items.append(
                "" if ptr == ffi.NULL else ffi.string(ptr).decode("utf-8")
            )
        return items
    ptr = lib.leptris_xslt_fn_arg_string(call, index)
    return "" if ptr == ffi.NULL else ffi.string(ptr).decode("utf-8")


def _decode_node_set_arg(call, index):
    ffi = _ffi.ffi
    lib = _ffi.lib
    document = _active_document()
    if document is None:
        raise XSLTError(
            "extension function called with no active transform document"
        )
    from .element import _make

    count = lib.leptris_xslt_fn_arg_node_count(call, index)
    nodes = []
    for node_index in range(count):
        ptr = lib.leptris_xslt_fn_arg_node(call, index, node_index)
        if ptr == ffi.NULL:
            continue
        if lib.leptris_node_get_type(ptr) == _ffi.NODE_ELEMENT:
            nodes.append(_make(ffi.cast("LeptrisElement", ptr), document))
        elif lib.leptris_node_get_type(ptr) == _ffi.NODE_ATTRIBUTE:
            value = None
            if count == 1:
                text = lib.leptris_xslt_fn_arg_string(call, index)
                if text != ffi.NULL:
                    value = ffi.string(text).decode("utf-8")
            nodes.append(_FnAttributeNode(ptr, document, value))
        else:
            nodes.append(Node(ptr, document))
    return nodes


def _encode_result(call, value):
    from .element import Element
    from .node import Node

    lib = _ffi.lib
    if value is None:
        lib.leptris_xslt_fn_return_string(call, b"")
    elif isinstance(value, bool):
        lib.leptris_xslt_fn_return_boolean(call, 1 if value else 0)
    elif isinstance(value, (int, float)):
        lib.leptris_xslt_fn_return_number(call, float(value))
    elif isinstance(value, str):
        lib.leptris_xslt_fn_return_string(call, value.encode("utf-8"))
    elif isinstance(value, (list, tuple)):
        _return_nodes(call, value)
    elif isinstance(value, (Element, Node, Document)):
        _return_nodes(call, [value])
    else:
        raise TypeError(
            "unsupported extension function return type: "
            f"{type(value).__name__}"
        )


def _node_ref(item):
    ffi = _ffi.ffi
    from .element import Element
    from .node import Node

    if isinstance(item, Element):
        item._check_alive()
        ref = _ffi.lib.leptris_element_as_node(item._cd())
    elif isinstance(item, Node):
        item._check_alive()
        ref = item._ptr
    elif isinstance(item, Document):
        if item.closed:
            raise XSLTError(
                "extension function returned a node from a closed document"
            )
        ref = _ffi.lib.leptris_document_node(item._cd())
    else:
        raise TypeError(
            "node-set result items must be Element, Node or Document, "
            f"got {type(item).__name__}"
        )
    if ref == ffi.NULL:
        raise XSLTError("extension function returned an invalid node handle")
    return ref


def _return_nodes(call, items):
    ffi = _ffi.ffi
    refs = [_node_ref(item) for item in items]
    if not refs:
        _ffi.lib.leptris_xslt_fn_return_nodes(call, ffi.NULL, 0)
        return
    arr = ffi.new("LeptrisNodeRef[]", len(refs))
    for i, ref in enumerate(refs):
        arr[i] = ref
    _ffi.lib.leptris_xslt_fn_return_nodes(call, arr, len(refs))


def _fail_call(call, exc):
    message = f"{type(exc).__name__}: {exc}".encode("utf-8", "replace")
    _ffi.lib.leptris_xslt_fn_fail(call, b"FOER0000", message)


class XSLT(_engine.CompiledSource):
    """A compiled XSLT 1.0 stylesheet (lxml's etree.XSLT equivalent)."""

    _parse = _ffi.lib.leptris_xslt_parse
    _free = _ffi.lib.leptris_xslt_free
    _label = "XSLT stylesheet"
    _error = XSLTError

    def __init__(self, source):
        super().__init__(source)
        # Registered function callbacks keyed by (ns_uri, local_name);
        # kept alive for as long as the engine registration exists.
        self._functions = {}

    def __call__(self, document, *, exslt: bool = True,
                 params=None, string_params=None):
        """Apply to a Document (or an Element via its document).

        ``params`` (libleptris 1.9.287+) binds top-level ``xsl:param``
        values before the stylesheet's globals run (XSLT §11.4) — a
        dict of ``{name: xpath-expression}``; each value is an XPath
        expression evaluated with the source document as context
        (pre-quote string literals: ``{"x": "'text'"}``, the libxslt
        convention). Functions registered with
        :meth:`register_function` are callable from these expressions.
        Returns a Document.

        ``string_params`` takes the same expression values but
        returns the SERIALIZED result (``str``) — the engine's
        string-apply contract (top-level text nodes preserved).
        ``params`` and ``string_params`` are mutually exclusive.
        """
        if params and string_params:
            raise TypeError(
                "params and string_params are mutually exclusive; "
                "pre-quote string literals in params instead"
            )
        document = self._document(document)
        if exslt:
            _ffi.lib.leptris_exslt_enable(document._cd())
        _push_document(document)
        try:
            return self._apply(document, params, string_params)
        finally:
            _ACTIVE_DOCUMENTS.stack.pop()

    def _apply(self, document, params, string_params):
        from .element import _accel

        ffi = _ffi.ffi
        if params or string_params:
            def pairs(d):
                flat = []
                for name, value in (d or {}).items():
                    if not isinstance(name, str) or not name:
                        raise ValueError(
                            "param names must be non-empty str"
                        )
                    flat.append(name.encode("utf-8"))
                    flat.append(str(value).encode("utf-8"))
                arr = ffi.new("char*[]", max(len(flat), 1))
                for i, item in enumerate(flat):
                    slot = ffi.new("char[]", item)
                    keepalive.append(slot)
                    arr[i] = slot
                return arr, len(flat) // 2
            keepalive = []
            if params:
                arr, count = pairs(params)
                keepalive.append(arr)
                result = _ffi.lib.leptris_xslt_apply_params(
                    self._handle, document._cd(), arr, count
                )
                if result == ffi.NULL:
                    raise _apply_failure()
                registry = _accel.new_registry()
                doc = Document._from_parts(
                    int(ffi.cast("uintptr_t", result)), registry
                )
                _ffi.lib.leptris_document_root(result)
                return doc
            arr, count = pairs(string_params)
            keepalive.append(arr)
            text = _ffi.lib.leptris_xslt_apply_string_params(
                self._handle, document._cd(), arr, count
            )
            if text == ffi.NULL:
                raise _apply_failure()
            out = ffi.string(text).decode("utf-8")
            _ffi.lib.leptris_free_string(text)
            return out
        result = _ffi.lib.leptris_xslt_apply(self._handle, document._cd())
        if result == _ffi.ffi.NULL:
            raise _apply_failure()
        registry = _accel.new_registry()
        doc = Document._from_parts(
            int(_ffi.ffi.cast("uintptr_t", result)), registry
        )
        _ffi.lib.leptris_document_root(result)
        return doc

    def register_function(self, ns_uri, local_name, min_arity, max_arity,
                          func):
        """Register a transform-scoped extension function on this
        compiled stylesheet (libleptris 1.10.37, #2686).

        ``ns_uri`` is the namespace URI the stylesheet prefix resolves
        to (``None`` or ``""`` registers an unprefixed function).
        ``local_name`` is the function's local name. ``min_arity`` /
        ``max_arity`` bound the argument count; ``max_arity=-1`` means
        unlimited.

        ``func`` receives the XPath arguments converted to Python
        values:

        =================================  =============================
        ``LEPTRIS_XSLT_FN_ARG_STRING``     ``str``
        ``LEPTRIS_XSLT_FN_ARG_NUMBER``     ``float``
        ``LEPTRIS_XSLT_FN_ARG_BOOLEAN``    ``bool``
        ``LEPTRIS_XSLT_FN_ARG_NODESET``    ``list`` of ``Element``/``Node``
        ``LEPTRIS_XSLT_FN_ARG_SEQUENCE``   ``list`` of ``str``
        other kinds                        ``str`` (XPath string value)
        =================================  =============================

        Its return value becomes the XPath result: ``str`` -> string,
        ``int``/``float`` -> number, ``bool`` -> boolean, ``None`` ->
        empty string, a list/tuple of nodes -> node-set, and a single
        ``Element``/``Node``/``Document`` -> a one-node node-set. Any
        other type, or an exception raised inside ``func``, fails the
        transform: the error is recorded on the engine's XPath error
        channel and the applying call raises :class:`XSLTError` whose
        message carries the exception class and message.

        The function is visible to transforms of THIS stylesheet handle
        only (other stylesheets and plain XPath on a document do not
        see it). It is callable from template select/match expressions,
        predicates, attribute value templates (``{...}``),
        ``xsl:value-of`` / ``xsl:if`` / ``xsl:when`` tests, and params
        expressions passed to ``__call__``:

            transform.register_function(
                "urn:my", "double", 1, 1, lambda n: n * 2
            )
            transform(doc, params={"n": "my:double(21)"})

        A prefixed call resolves the prefix through the calling
        instruction's in-scope stylesheet namespace bindings; an
        unprefixed call matches a ``None``/``""`` namespace
        registration. The registration wins over a document-scoped /
        built-in function of the same name, except unprefixed built-ins
        the bytecode VM inlines (count, position, concat, ...) — use a
        namespace for those. Registering the same (ns_uri, local_name)
        again replaces the earlier handler. Callbacks must be reentrant
        (concurrent transforms of one handle are safe).
        """
        if self._handle == _ffi.ffi.NULL:
            raise XSLTError("operation on a closed XSLT stylesheet")
        if ns_uri is None:
            uri = ""
        elif isinstance(ns_uri, str):
            uri = ns_uri
        else:
            raise TypeError("ns_uri must be str or None")
        if not isinstance(local_name, str) or not local_name:
            raise ValueError("local_name must be a non-empty str")
        if isinstance(min_arity, bool) or not isinstance(min_arity, int):
            raise TypeError("min_arity must be int")
        if isinstance(max_arity, bool) or not isinstance(max_arity, int):
            raise TypeError("max_arity must be int")
        if min_arity < 0 or max_arity < -1 or (
            max_arity >= 0 and max_arity < min_arity
        ):
            raise ValueError("invalid arity range")
        if not callable(func):
            raise TypeError("func must be callable")

        ffi = _ffi.ffi

        def trampoline(call, _user_data):
            try:
                args = _decode_call_args(call)
                _encode_result(call, func(*args))
                return 0
            except Exception as exc:  # noqa: BLE001
                _fail_call(call, exc)
                return 1

        callback = ffi.callback(
            "int(LeptrisXsltFnCall, void*)", trampoline, error=1
        )
        status = _ffi.lib.leptris_xslt_register_function(
            self._handle,
            uri.encode("utf-8"),
            local_name.encode("utf-8"),
            min_arity,
            max_arity,
            callback,
            ffi.NULL,
        )
        if status != 0:
            raise XSLTError(status_message(status))
        self._functions[(uri, local_name)] = callback

    def unregister_function(self, ns_uri, local_name):
        """Remove a registration added by :meth:`register_function`.

        Returns ``True`` when a registration was removed and ``False``
        when none existed for the pair.
        """
        if self._handle == _ffi.ffi.NULL:
            raise XSLTError("operation on a closed XSLT stylesheet")
        if ns_uri is None:
            uri = ""
        elif isinstance(ns_uri, str):
            uri = ns_uri
        else:
            raise TypeError("ns_uri must be str or None")
        if not isinstance(local_name, str) or not local_name:
            raise ValueError("local_name must be a non-empty str")
        status = _ffi.lib.leptris_xslt_unregister_function(
            self._handle, uri.encode("utf-8"), local_name.encode("utf-8")
        )
        if status == -6:  # LEPTRIS_ERROR_NOT_FOUND
            return False
        if status != 0:
            raise XSLTError(status_message(status))
        self._functions.pop((uri, local_name), None)
        return True

    def close(self) -> None:
        super().close()
        functions = getattr(self, "_functions", None)
        if functions is not None:
            functions.clear()

    def __repr__(self) -> str:
        return f"<XSLT {len(self._source)} bytes>"
