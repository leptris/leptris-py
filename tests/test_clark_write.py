"""Clark-notation write path (leptris-py#446).

The issue: ``create_element("{urn:x}a")`` used to emit
``<{urn:x}a/>`` — not well-formed XML.  Now ``create_element``,
``create_child`` and ``set`` accept the ``{uri}local`` form parsed
tags report and emit the namespace declaration the serialized output
needs, so every tree round-trips through a parser.
"""

import pytest

from leptris import Document, fromstring, tostring


@pytest.fixture(autouse=True)
def _restore_namespace_map():
    from leptris import _clark

    saved = dict(_clark._NAMESPACE_MAP)
    try:
        yield
    finally:
        _clark._NAMESPACE_MAP.clear()
        _clark._NAMESPACE_MAP.update(saved)


class TestCreateElementClark:
    def test_issue_reproduction_is_well_formed(self):
        # the exact sequence from the issue: previously emitted
        # b'<{urn:x}a/>' which no XML parser accepts
        doc = Document.create()
        root = doc.set_root(doc.create_element("{urn:x}a"))
        out = tostring(root)
        assert out == b'<ns0:a xmlns:ns0="urn:x"/>'
        assert fromstring(out).tag == "{urn:x}a"
        assert root.tag == "{urn:x}a"

    def test_whole_document_serializes(self):
        doc = Document.create()
        doc.set_root(doc.create_element("{urn:x}a"))
        out = tostring(doc)
        assert out == b'<ns0:a xmlns:ns0="urn:x"/>'
        assert fromstring(out).tag == "{urn:x}a"

    def test_uses_registered_prefix(self):
        from leptris import etree

        etree.register_namespace("ex", "urn:ex")
        doc = Document.create()
        root = doc.set_root(doc.create_element("{urn:ex}root"))
        assert root.prefix == "ex"
        assert tostring(root) == b'<ex:root xmlns:ex="urn:ex"/>'

    def test_uses_registered_default_namespace(self):
        from leptris import etree

        etree.register_namespace("", "urn:def")
        doc = Document.create()
        root = doc.set_root(doc.create_element("{urn:def}root"))
        assert tostring(root) == b'<root xmlns="urn:def"/>'
        assert root.tag == "{urn:def}root"

    def test_empty_uri_is_no_namespace(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("{}a"))
        assert root.tag == "a"
        assert tostring(root) == b"<a/>"

    def test_plain_name_unchanged(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("a"))
        assert tostring(root) == b"<a/>"

    @pytest.mark.parametrize(
        "bad",
        ["{urn:x", "{urn:x}", "{urn:x}a:b", "{}", "{a{b}c}d"],
    )
    def test_malformed_clark_name_raises_value_error(self, bad):
        doc = Document.create()
        with pytest.raises(ValueError):
            doc.create_element(bad)

    def test_multiple_namespaces_get_distinct_prefixes(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("{urn:one}a"))
        first = root.create_child("{urn:two}b")
        second = root.create_child("{urn:one}c")
        out = tostring(doc)
        reparsed = fromstring(out)
        assert reparsed.tag == "{urn:one}a"
        assert reparsed[0].tag == "{urn:two}b"
        assert reparsed[1].tag == "{urn:one}c"
        assert first.prefix != second.prefix
        # the root reuses its own declaration for a same-ns child
        assert second.prefix == root.prefix

    def test_clark_element_with_clark_attrs(self):
        doc = Document.create()
        el = doc.create_element(
            "{urn:x}item", {"{urn:q}attr": "v", "plain": "1"}
        )
        assert el.tag == "{urn:x}item"
        assert el.get("{urn:q}attr") == "v"
        assert el.get("plain") == "1"
        doc.set_root(el)
        out = tostring(doc)
        reparsed = fromstring(out)
        assert reparsed.tag == "{urn:x}item"
        assert reparsed.get("{urn:q}attr") == "v"
        assert reparsed.get("plain") == "1"


class TestCreateChildClark:
    def test_create_child_with_clark_name(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("root"))
        child = root.create_child("{urn:x}child")
        assert child.tag == "{urn:x}child"
        out = tostring(doc)
        reparsed = fromstring(out)
        assert reparsed[0].tag == "{urn:x}child"

    def test_reuses_in_scope_prefix_from_parsed_ancestor(self):
        root = fromstring("<root xmlns:x='urn:x'/>")
        child = root.create_child("{urn:x}kid")
        assert child.tag == "{urn:x}kid"
        assert child.prefix == "x"
        # no redundant declaration: the parent's xmlns:x is reused
        assert tostring(root) == b'<root xmlns:x="urn:x"><x:kid/></root>'

    def test_reuses_in_scope_default_namespace(self):
        root = fromstring("<root xmlns='urn:d'/>")
        child = root.create_child("{urn:d}kid")
        assert child.tag == "{urn:d}kid"
        assert tostring(root) == b'<root xmlns="urn:d"><kid/></root>'

    def test_empty_uri_detaches_from_default_namespace(self):
        root = fromstring("<root xmlns='urn:d'/>")
        child = root.create_child("{}plain")
        assert child.tag == "plain"
        out = tostring(root)
        assert fromstring(out)[0].tag == "plain"

    def test_create_child_with_attrs_and_clark(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("root"))
        child = root.create_child(
            "{urn:x}kid", {"{urn:q}a": "v", "id": "7"}
        )
        assert child.tag == "{urn:x}kid"
        assert child.get("{urn:q}a") == "v"
        assert child.get("id") == "7"
        out = tostring(doc)
        reparsed = fromstring(out)
        assert reparsed[0].tag == "{urn:x}kid"
        assert reparsed[0].get("{urn:q}a") == "v"
        assert reparsed[0].get("id") == "7"

    def test_malformed_clark_child_name_raises(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("r"))
        with pytest.raises(ValueError):
            root.create_child("{urn:x")


class TestSetClarkAttribute:
    def test_set_clark_attribute_is_well_formed(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("a"))
        root.set("{urn:q}attr", "v")
        assert root.get("{urn:q}attr") == "v"
        out = tostring(doc)
        assert b"{urn:q}" not in out  # no literal brace name
        reparsed = fromstring(out)
        assert reparsed.get("{urn:q}attr") == "v"

    def test_set_clark_attribute_reuses_in_scope_prefix(self):
        root = fromstring("<root xmlns:x='urn:x'><kid/></root>")
        kid = root[0]
        kid.set("{urn:x}attr", "v")
        assert kid.get("{urn:x}attr") == "v"
        assert (
            tostring(root)
            == b'<root xmlns:x="urn:x"><kid x:attr="v"/></root>'
        )

    def test_set_clark_attribute_declares_prefix_when_needed(self):
        root = fromstring("<root><kid/></root>")
        kid = root[0]
        kid.set("{urn:q}attr", "v")
        out = tostring(root)
        # the new declaration rides the element that carries the attr
        assert b'xmlns:ns0="urn:q"' in out
        assert fromstring(out)[0].get("{urn:q}attr") == "v"

    def test_set_clark_attribute_against_default_namespace(self):
        # attributes never ride the default namespace: a prefix is
        # declared even when the default binding carries the URI
        root = fromstring("<root xmlns='urn:d'><kid/></root>")
        kid = root[0]
        kid.set("{urn:d}attr", "v")
        out = tostring(root)
        assert b"xmlns:ns0=" in out
        assert fromstring(out)[0].get("{urn:d}attr") == "v"

    def test_xml_namespace_uses_reserved_prefix(self):
        xml_ns = "http://www.w3.org/XML/1998/namespace"
        doc = Document.create()
        root = doc.set_root(doc.create_element("a"))
        root.set(f"{{{xml_ns}}}lang", "en")
        assert root.get(f"{{{xml_ns}}}lang") == "en"
        out = tostring(doc)
        assert out == b'<a xml:lang="en"/>'
        assert fromstring(out).get(f"{{{xml_ns}}}lang") == "en"

    def test_plain_set_still_works(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("r"))
        root.set("a", "1")
        assert root.get("a") == "1"
        assert tostring(doc) == b'<r a="1"/>'

    def test_set_empty_clark_attribute_name(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("r"))
        root.set("{urn:q}k", "v")
        # an empty-URI Clark attribute is a plain attribute
        root.set("{}plain", "p")
        assert root.get("plain") == "p"
        assert root.get("{urn:q}k") == "v"

    def test_malformed_clark_attribute_name_raises(self):
        doc = Document.create()
        root = doc.set_root(doc.create_element("r"))
        with pytest.raises(ValueError):
            root.set("{urn:x", "v")
