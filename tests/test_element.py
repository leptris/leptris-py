"""Element: lxml-compatible navigation, attributes, text model."""

import pytest

from leptris import Document, LeptrisError, fromstring

MIXED = "<p>Hello <b>world</b>!</p><!-- after -->"


@pytest.fixture()
def catalog():
    return fromstring(
        "<library><book id='1' lang='en'>Ulysses</book>"
        "<book id='2' lang='fr'>L'Etranger</book></library>"
    )


class TestTag:
    def test_plain(self, catalog):
        assert catalog.tag == "library"

    def test_clark_notation(self):
        root = fromstring("<x:root xmlns:x='urn:ex'><x:kid/></x:root>")
        assert root.tag == "{urn:ex}root"
        assert root[0].tag == "{urn:ex}kid"

    def test_default_namespace(self):
        root = fromstring("<r xmlns='urn:d'><k/></r>")
        assert root.tag == "{urn:d}r"
        assert root[0].tag == "{urn:d}k"
        assert root.prefix is None

    def test_prefix_and_namespace(self):
        root = fromstring("<x:root xmlns:x='urn:ex'/>")
        assert root.prefix == "x"
        assert root.namespace == "urn:ex"

    def test_no_namespace(self, catalog):
        assert catalog.namespace is None
        assert catalog.prefix is None


class TestAttributes:
    def test_get(self, catalog):
        book = catalog[0]
        assert book.get("id") == "1"
        assert book.get("missing") is None
        assert book.get("missing", "x") == "x"

    def test_attrib_is_dict_view(self, catalog):
        assert catalog[0].attrib == {"id": "1", "lang": "en"}
        assert dict(catalog[0].attrib) == {"id": "1", "lang": "en"}

    def test_attrib_protocol(self, catalog):
        attrib = catalog[0].attrib
        assert "id" in attrib
        assert "zzz" not in attrib
        assert attrib["id"] == "1"
        assert len(attrib) == 2
        assert sorted(attrib) == ["id", "lang"]
        assert sorted(attrib.keys()) == ["id", "lang"]
        assert sorted(attrib.values()) == ["1", "en"]
        with pytest.raises(KeyError):
            attrib["zzz"]

    def test_attrib_is_read_only(self, catalog):
        with pytest.raises(TypeError):
            catalog[0].attrib["id"] = "9"

    def test_keys_items_document_order(self, catalog):
        assert catalog[0].keys() == ["id", "lang"]
        assert catalog[0].items() == [("id", "1"), ("lang", "en")]

    def test_entity_expansion(self):
        root = fromstring("<e t='a &amp; b'/>")
        assert root.get("t") == "a & b"
        assert root.attrib == {"t": "a & b"}

    def test_no_attributes(self):
        root = fromstring("<e/>")
        assert root.attrib == {}
        assert len(root.attrib) == 0


class TestChildren:
    def test_indexing(self, catalog):
        assert catalog[0].get("id") == "1"
        assert catalog[1].get("id") == "2"

    def test_negative_index(self, catalog):
        assert catalog[-1].get("id") == "2"
        assert catalog[-2].get("id") == "1"

    def test_out_of_range(self, catalog):
        with pytest.raises(IndexError):
            catalog[5]
        with pytest.raises(IndexError):
            catalog[-3]

    def test_slicing(self, catalog):
        assert [b.get("id") for b in catalog[0:2]] == ["1", "2"]
        assert [b.get("id") for b in catalog[1:]] == ["2"]

    def test_len_counts_elements_not_text(self):
        root = fromstring("<r>text<a/>more<b/></r>")
        assert len(root) == 2

    def test_iteration_skips_text(self):
        root = fromstring("<r>text<a/>more<b/></r>")
        assert [child.tag for child in root] == ["a", "b"]

    def test_iteration_wide_element(self):
        # >3 children takes the bulk element_children path.
        root = fromstring("<r>" + "".join(f"<c{i}/>" for i in range(6)) + "</r>")
        assert [child.tag for child in root] == [f"c{i}" for i in range(6)]

    def test_iteration_wide_skips_text(self):
        root = fromstring(
            "<r>" + "".join(f"t{i}<c{i}/>" for i in range(5)) + "</r>"
        )
        assert [child.tag for child in root] == [f"c{i}" for i in range(5)]

    def test_sourceline(self):
        root = fromstring("<r>\n  <a/>\n  <b>\n    <c/>\n  </b>\n</r>\n")
        assert root.sourceline == 1
        assert root[0].sourceline == 2
        assert root[1].sourceline == 3
        assert root[1][0].sourceline == 4


class TestSiblings:
    def test_getnext_getprevious(self, catalog):
        first, second = catalog[0], catalog[1]
        assert first.getnext().get("id") == "2"
        assert second.getprevious().get("id") == "1"

    def test_getnext_skips_text(self):
        root = fromstring("<r><a/>between<b/></r>")
        assert root[0].getnext().tag == "b"

    def test_boundaries(self, catalog):
        assert catalog.getparent() is None
        assert catalog[1].getnext() is None
        assert catalog[0].getprevious() is None

    def test_getparent(self, catalog):
        assert catalog[0].getparent().tag == "library"


class TestTextModel:
    def test_simple_text(self, catalog):
        assert catalog[0].text == "Ulysses"

    def test_no_text_is_none(self):
        assert fromstring("<r/>").text is None
        assert fromstring("<r><b/></r>").text is None

    def test_text_stops_at_first_child(self):
        p = fromstring(MIXED)
        assert p.text == "Hello "
        assert p[0].text == "world"
        assert p[0].tail == "!"

    def test_tail_none_outside(self):
        root = fromstring("<r><a/></r>")
        assert root[0].tail is None

    def test_cdata_merges_into_text(self):
        root = fromstring("<a>x<![CDATA[y]]>z<b/>t</a>")
        assert root.text == "xyz"
        assert root[0].tail == "t"

    def test_cdata_only(self):
        assert fromstring("<a><![CDATA[raw <b>]]></a>").text == "raw <b>"

    def test_itertext(self):
        p = fromstring(MIXED)
        assert "".join(p.itertext()) == "Hello world!"

    def test_itertext_merges_cdata_runs(self):
        root = fromstring("<a>x<![CDATA[y]]>z<b/>t</a>")
        assert list(root.itertext()) == ["xyz", "t"]

    def test_itertext_skips_comments(self):
        root = fromstring("<r>a<!--c-->b</r>")
        assert "".join(root.itertext()) == "ab"

    def test_entity_in_text(self):
        assert fromstring("<r>a &amp; b</r>").text == "a & b"


class TestIterators:
    def test_iter_includes_self(self):
        root = fromstring("<x><y><z/></y><w/></x>")
        assert [e.tag for e in root.iter()] == ["x", "y", "z", "w"]

    def test_iter_from_mid_tree_context(self):
        root = fromstring("<x><y><z1/><w/></y><z2/></x>")
        y = root[0]
        assert [e.tag for e in y.iter()] == ["y", "z1", "w"]
        assert [e.tag for e in y.iterdescendants()] == ["z1", "w"]

    def test_iter_tag_filter(self):
        root = fromstring("<x><y><z/></y><w/></x>")
        assert [e.tag for e in root.iter("z")] == ["z"]
        assert list(root.iter("none")) == []

    def test_iter_wildcard(self):
        root = fromstring("<x><y/></x>")
        assert [e.tag for e in root.iter("*")] == ["x", "y"]

    def test_iter_clark_filter(self):
        root = fromstring("<x:root xmlns:x='urn:x'><x:a/><b/></x:root>")
        assert [e.tag for e in root.iter("{urn:x}a")] == ["{urn:x}a"]
        assert list(root.iterdescendants("{urn:x}root")) == []

    def test_iter_non_qname_tag_matches_nothing(self):
        root = fromstring("<x><y/></x>")
        assert list(root.iter("not a name")) == []
        assert list(root.iterdescendants("not a name")) == []

    def test_iterdescendants_excludes_self(self):
        root = fromstring("<x><y><z/></y><w/></x>")
        assert [e.tag for e in root.iterdescendants()] == ["y", "z", "w"]


class TestNodeLayer:
    def test_node_types_and_content(self):
        doc = fromstring("<r>text<!--c--></r>")
        node = doc.to_node()
        kinds = [child.type for child in _walk(node)]
        assert 1 in kinds  # text
        assert 2 in kinds  # comment
        assert node.child_count == 0  # counts elements only

    def test_comment_content_exact(self):
        root = fromstring("<r><!-- c --></r>")
        assert root.to_node().first_child.content == " c "

    def test_as_element_round_trip(self, catalog):
        node = catalog.to_node()
        assert node.is_element()
        assert node.as_element().tag == "library"

    def test_non_element_node_has_no_element_view(self):
        root = fromstring("<r>text</r>")
        assert root.to_node().first_child.as_element() is None

    def test_repr(self, catalog):
        assert repr(catalog).startswith("<Element 'library' at ")


def _walk(node):
    child = node.first_child
    while child is not None:
        yield child
        child = child.next_sibling

class TestIterNamespacedRoot:
    # leptris/leptris#557: descendant-or-self omits a namespaced root
    # for prefixed name tests — iter() matches self in Python and
    # walks descendant:: instead.

    def test_iter_clark_includes_namespaced_self(self):
        root = fromstring("<x:r xmlns:x='urn:x'><x:a/></x:r>")
        assert [e.tag for e in root.iter("{urn:x}r")] == ["{urn:x}r"]

    def test_iter_plain_includes_self(self):
        root = fromstring("<r><a/></r>")
        assert [e.tag for e in root.iter("r")] == ["r"]

class TestSubtreeCursor:
    def test_iter_raises_after_document_close(self):
        root = fromstring("<r><a><b/></a><c/></r>")
        walk = root.iter()
        assert next(walk).tag == "r"
        root.document.close()
        with pytest.raises(LeptrisError):
            next(walk)

    def test_iterdescendants_raises_after_document_close(self):
        root = fromstring("<r><a/></r>")
        walk = root.iterdescendants()
        assert next(walk).tag == "a"
        root.document.close()
        with pytest.raises(LeptrisError):
            next(walk)

    def test_cursor_document_order_deep_tree(self):
        xml = "<r><a><b><c/></b><d/></a><e><f/></e><g/></r>"
        assert [e.tag for e in fromstring(xml).iter()] == [
            "r", "a", "b", "c", "d", "e", "f", "g",
        ]

    def test_iterdescendants_wildcard(self):
        root = fromstring("<x:root xmlns:x='urn:x'><x:a/><b/></x:root>")
        assert len(list(root.iterdescendants("*"))) == 2

    def test_iter_broken_clark_yields_nothing(self):
        # "{broken" has no closing brace: not a Clark name, not a
        # QName — lxml compares for equality and never matches.
        root = fromstring("<r><a/></r>")
        assert list(root.iter("{broken")) == []


class TestSubtreeCursorCache:
    # The accelerator caches a subtree walk per (root, filter) and
    # hands later iter() calls a cursor over the cached array. Every
    # structural mutator clears that cache.

    def test_cache_sees_create_child(self):
        root = fromstring("<r><a/></r>")
        assert [e.tag for e in root.iter()] == ["r", "a"]
        root.create_child("b")
        assert [e.tag for e in root.iter()] == ["r", "a", "b"]

    def test_cache_sees_append(self):
        root = fromstring("<r><a/></r>")
        doc = root.document
        assert [e.tag for e in root.iterdescendants()] == ["a"]
        root.append(doc.create_element("b"))
        assert [e.tag for e in root.iterdescendants()] == ["a", "b"]

    def test_filtered_walk_sees_mutation(self):
        root = fromstring("<r><a><b/></a></r>")
        assert [e.tag for e in root.iter("b")] == ["b"]
        root.create_child("b")
        assert [e.tag for e in root.iter("b")] == ["b", "b"]

    def test_cache_sees_set_root(self):
        doc = Document.create()
        first = doc.create_element("a")
        doc.set_root(first)
        assert [e.tag for e in first.iter()] == ["a"]
        second = doc.create_element("z")
        doc.set_root(second)
        assert [e.tag for e in second.iter()] == ["z"]

    def test_set_invalidates_cached_attrib(self):
        root = fromstring("<r><a k='1'/></r>")
        a = list(root.iter())[1]
        assert dict(a.attrib) == {"k": "1"}
        a.set("k", "2")
        assert dict(a.attrib) == {"k": "2"}
        assert dict(list(root.iter())[1].attrib) == {"k": "2"}

    def test_traversal_does_not_leak_type_references(self):
        # PyType_GenericAlloc takes one reference on the heap type via
        # _PyObject_Init; element_dealloc / cursor_dealloc must give
        # it back. Free-threaded builds count type references in a
        # per-thread deferred table, so sys.getrefcount is not exact
        # there and the assertion is skipped.
        import re
        import sys
        import sysconfig
        from leptris._leptrisaccel import Element, SubtreeIterator

        if (sysconfig.get_config_var("Py_GIL_DISABLED") in (1, "1", True)
                or "t" in (getattr(sys, "abiflags", "") or "")
                or re.search(r"3\d+t",
                             sysconfig.get_config_var("EXT_SUFFIX") or "")):
            pytest.skip("free-threaded build: type refcounts are deferred")

        root = fromstring("<r><a><b/></a></r>")
        for _ in range(50):
            for _element in root.iter():
                pass
            root.iter()
        element_refs = sys.getrefcount(Element)
        cursor_refs = sys.getrefcount(SubtreeIterator)
        for _ in range(200):
            for _element in root.iter():
                pass
            root.iter()
        assert sys.getrefcount(Element) == element_refs
        assert sys.getrefcount(SubtreeIterator) == cursor_refs

    def test_large_subtree_walk_streams(self):
        # Larger than the cache cap: the streaming cursor must return
        # the same walk.
        body = "<a/>" * 9000
        root = fromstring(f"<r>{body}</r>")
        assert len(list(root.iter())) == 9001
        assert len(list(root.iterdescendants())) == 9000

    def test_cached_walk_poisoned_after_close(self):
        root = fromstring("<r><a/><b/></r>")
        assert len(list(root.iter())) == 3
        walk = root.iter()
        assert next(walk).tag == "r"
        root.document.close()
        with pytest.raises(LeptrisError):
            next(walk)

    def test_dropped_document_with_cache_is_collected(self):
        # document -> cache dict -> wrappers -> document is a cycle;
        # it must stay visible to the cycle collector.
        import gc
        from leptris.document import Document

        def live_docs():
            gc.collect()
            return sum(1 for o in gc.get_objects() if isinstance(o, Document))

        before = live_docs()

        def build():
            root = fromstring("<r><a><b/></a></r>")
            list(root.iter())

        build()
        assert live_docs() == before

class TestNodeAsElementRegistry:
    def test_as_element_element_is_poisoned_at_close(self):
        # as_element() once constructed Element directly, bypassing
        # the registry: such an element read freed memory after
        # close() instead of raising LeptrisError.
        root = fromstring("<r><a/></r>")
        elem = root.to_node().as_element()
        root.document.close()
        with pytest.raises(LeptrisError):
            elem.tag

    def test_as_element_matches_regular_element(self):
        root = fromstring("<r x='1'><a/></r>")
        via_node = root.to_node().as_element()
        assert via_node.tag == root.tag
        assert via_node.get("x") == "1"
        assert [c.tag for c in via_node] == ["a"]

class TestFindNamespaceSemantics:
    def test_find_plain_name_requires_no_namespace(self):
        # find() and findall() must agree: a plain name test matches
        # only elements in no namespace (ElementTree/lxml semantics).
        root = fromstring("<x:r xmlns:x='urn:x'><x:book/><plain/></x:r>")
        assert root.find("book") is None
        assert root.find("plain") is not None
        assert root.findall("book") == []

    def test_find_multi_step_matches_findall_first(self):
        root = fromstring("<r><a><b id='1'>x</b><b id='2'>y</b></a></r>")
        found = root.find("a/b")
        assert found is not None and found.get("id") == "1"

    def test_find_multi_step_namespace_agreement(self):
        root = fromstring(
            "<x:r xmlns:x='urn:x'><x:book/><plain><q/></plain></x:r>"
        )
        assert root.find("book/q") is None   # book is namespaced: no match
        found = root.find("plain/q")         # both un-namespaced: match
        assert found is not None and found.tag == "q"


class TestSubtreeDigest:
    # libleptris 1.9.99 (leptris/leptris#869): on-demand Merkle
    # content digest — the binding-side sign-off pinned.

    def test_content_defined(self):
        a = fromstring("<r><a x='1'>t</a><b/></r>")
        assert a.digest() == fromstring(
            "<r><a x='1'>t</a><b/></r>"
        ).digest()
        assert a.digest() != fromstring(
            "<r><a x='2'>t</a><b/></r>"
        ).digest()

    def test_drop_whitespace_flag(self):
        compact = fromstring("<r><a>t</a></r>")
        pretty = fromstring("<r>\n  <a>t</a>\n</r>")
        assert compact.digest() != pretty.digest()
        assert compact.digest(True) == pretty.digest(True)

    def test_closed_document_raises(self):
        from leptris import Document
        from leptris.error import LeptrisError

        with Document.parse("<r/>") as d:
            root = d.getroot()
        with pytest.raises(LeptrisError):
            root.digest()


class TestClosedDocumentContract:
    # The closed-contract sweep (TODO.restructure/10): every public
    # entry point RAISES on a closed document. find/get used to
    # SEGFAULT (use-after-free through the fast paths) — fixed with
    # the poison guard / _check_alive respectively.

    def test_accessors_raise_not_crash(self):
        from leptris import Document, tostring, c14n
        from leptris.error import LeptrisError

        with Document.parse("<r><a x='1'>t</a></r>") as d:
            root, child = d.getroot(), d.getroot()[0]
        for op in (
            lambda: tostring(child),
            lambda: c14n(child),
            lambda: root.find("a"),
            lambda: child.get("x"),
            lambda: child.text,
            lambda: list(root.iter()),
            lambda: root.xpath("count(//a)"),
        ):
            with pytest.raises(LeptrisError):
                op()


class TestAttribMapMappingConformance:
    # TODO.restructure/17: _AttribMap claims Mapping — pin the
    # protocol conformance (collections.abc registration, derived
    # methods, read-only contract).

    def test_is_a_mapping(self):
        from collections.abc import Mapping

        e = fromstring("<e a='1' b='2'/>")
        assert isinstance(e.attrib, Mapping)

    def test_protocol_methods(self):
        e = fromstring("<e a='1' b='2'/>")
        m = e.attrib
        assert len(m) == 2
        assert set(iter(m)) == {"a", "b"}
        assert m["a"] == "1"
        assert sorted(m.keys()) == ["a", "b"]
        assert sorted(m.values()) == ["1", "2"]
        assert sorted(m.items()) == [("a", "1"), ("b", "2")]
        assert "a" in m and "z" not in m
        assert m.get("z") is None and m.get("z", "d") == "d"

    def test_read_only(self):
        e = fromstring("<e a='1'/>")
        with pytest.raises(TypeError):
            e.attrib["b"] = "2"
        with pytest.raises(TypeError):
            del e.attrib["a"]

class TestSourceLine:
    """Element.sourceline (lxml parity, libleptris 1.9.180+)."""

    def test_lines_track_source(self):
        xml = "<a>\n  <b/>\n  <c><d/></c>\n</a>"
        with Document.parse(xml) as doc:
            lines = {e.tag: e.sourceline for e in doc.xpath("//*")}
        assert lines == {"a": 1, "b": 2, "c": 3, "d": 3}

    def test_single_line_document(self):
        with Document.parse("<a><b/><c/></a>") as doc:
            assert all(e.sourceline == 1 for e in doc.xpath("//*"))

    def test_engine_created_document_reports_zero(self):
        # programmatically created nodes carry no recorded position
        from leptris import XSLT

        style = XSLT(
            "<xsl:stylesheet "
            "xmlns:xsl='http://www.w3.org/1999/XSL/Transform' "
            "version='1.0'><xsl:template match='/'><out><k/></out>"
            "</xsl:template></xsl:stylesheet>"
        )
        with Document.parse("<a/>") as doc:
            result = style(doc)
            assert result.getroot()[0].sourceline == 0


class TestDigestAttrOrder:
    def test_attr_order_flag_changes_identity(self):
        a = fromstring('<r x="1" y="2"/>')
        b = fromstring('<r y="2" x="1"/>')
        assert a.digest() == b.digest()          # canonical order
        assert a.digest(attr_order=True) != b.digest(attr_order=True)

    def test_flags_compose(self):
        r = fromstring('<r x="1"><c> </c></r>')
        pretty = fromstring('<r x="1">\n  <c> </c>\n</r>')
        assert r.digest(drop_whitespace=True, attr_order=True) == \
            pretty.digest(drop_whitespace=True, attr_order=True)
