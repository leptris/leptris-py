"""The 1.9.312 surface: WILDCARD catch-all child rows (#1552),
ns_prefix serialization (#1551), and Plan.serialize."""

import pytest

from leptris import Document, Plan
from leptris.error import LeptrisError

DOC = (
    "<mix><a>one</a><b x='1'/><a>two</a><c/><d>three</d></mix>"
)


class TestWildcard:
    def _plan(self, ns=None):
        row = {"name": "rest", "kind": "wildcard"}
        if ns is not None:
            row["ns"] = ns
        return Plan({
            "element_name": "mix",
            "children": [
                {"name": "a", "kind": "collection"},
                row,
            ],
        })

    def test_named_rows_win(self):
        with Document.parse(DOC) as doc:
            data = self._plan()(doc)
        assert data["children"]["a"] == ["one", "two"]
        # remainder members are RAW serialized subtrees, doc order
        assert data["children"]["rest"] == [
            '<b x="1"/>', "<c/>", "<d>three</d>"
        ]

    def test_empty_remainder_is_a_list(self):
        with Document.parse("<mix><a>only</a></mix>") as doc:
            data = self._plan()(doc)
        assert data["children"]["rest"] == []

    def test_wildcard_with_plan_walks_members(self):
        plan = Plan({
            "element_name": "mix",
            "children": [
                {"name": "a", "kind": "collection"},
                {"name": "rest", "kind": "wildcard",
                 "plan": {"element_name": "*",
                          "children": [{"name": "*", "kind": "scalar"}]}},
            ],
        })
        with Document.parse(DOC) as doc:
            data = plan(doc)
        # members walked through the plan; b carries its attribute
        rest = data["children"]["rest"]
        assert isinstance(rest, list) and len(rest) == 3

    def test_explicit_none_binds_no_namespace_only(self):
        XML = ('<m xmlns:n="urn:n"><n:x/><plain/></m>')
        plan = Plan({
            "element_name": "m",
            "children": [
                {"name": "rest", "kind": "wildcard",
                 "ns": {"form": "none"}},
            ],
        })
        with Document.parse(XML) as doc:
            data = plan(doc)
        assert len(data["children"]["rest"]) == 1

    def test_unset_ns_is_catch_all_any(self):
        XML = ('<m xmlns:n="urn:n"><n:x/><plain/></m>')
        plan = Plan({
            "element_name": "m",
            "children": [{"name": "rest", "kind": "wildcard"}],
        })
        with Document.parse(XML) as doc:
            data = plan(doc)
        assert len(data["children"]["rest"]) == 2


NS_DOC = ('<r xmlns:w="urn:w"><w:item w:id="7">text</w:item></r>')


class TestSerialize:
    def test_round_shape_with_prefixes(self):
        plan = Plan({
            "element_name": "r",
            "ns": {"form": "exact", "uri": "urn:w"},
            "ns_prefix": "w",
            "children": [
                {"name": "item",
                 "ns": {"form": "exact", "uri": "urn:w"},
                 "ns_prefix": "w",
                 "kind": "nested",
                 "plan": {
                     "element_name": "item",
                     "ns": {"form": "exact", "uri": "urn:w"},
                     "flags": {"mixed_content": True},
                     "attributes": {"id": {
                         "kind": "scalar",
                         "ns": {"form": "exact", "uri": "urn:w"},
                         "ns_prefix": "w",
                     }},
                     "children": [{"kind": "content"}],
                 }},
            ],
        })
        with Document.parse(NS_DOC) as doc:
            out = plan.serialize(doc)
        assert 'xmlns:w="urn:w"' in out
        assert "w:item" in out
        assert 'w:id="7"' in out
        assert "text" in out
        # leptris/leptris#1565 fixed (1.9.316): content-row text
        # emits inline at every nesting level
        assert "<>text</>" not in out
        assert '<w:item w:id="7">text</w:item>' in out

    def test_walk_still_dict(self):
        # plain (no-ns) rows bind no-namespace elements only — the
        # documented default; use a bare document
        with Document.parse("<r><item>text</item></r>") as doc:
            plan = Plan({
                "element_name": "r",
                "children": [
                    {"name": "item", "kind": "collection"}
                ],
            })
            data = plan(doc)
        assert data["children"]["item"] == ["text"]

    def test_serialize_rejects_bad_input(self):
        plan = Plan({"element_name": "r"})
        with pytest.raises(TypeError):
            plan.serialize(42)


class TestUnqualifiedNs:
    # leptris/leptris#1560 (1.9.317+): binds the UNPREFIXED spelling
    # regardless of the effective namespace URI; element rows only

    def _plan(self, ns, root_ns=None):
        spec = {
            "element_name": "m",
            "children": [
                {"name": "x", "kind": "collection",
                 "ns": {"form": "exact", "uri": "urn:n"}},
                # row wire_name = the LOCAL name the form matches
                {"name": "y", "kind": "collection", "ns": ns},
            ],
        }
        if root_ns:
            spec["ns"] = root_ns
        return Plan(spec)

    def test_unprefixed_binds_under_default_xmlns(self):
        # the default xmlns puts m ITSELF in urn:def — the root row
        # binds it (exact); the unprefixed <y/> hits the unqualified
        # row by local name; the prefixed <n:x/> (a declared prefix
        # bound elsewhere) matches neither row
        XML = '<m xmlns="urn:def" xmlns:n="urn:other"><n:x/><y/></m>'
        root = {"form": "exact", "uri": "urn:def"}
        with Document.parse(XML) as doc:
            data = self._plan({"form": "unqualified"}, root)(doc)
        assert data["children"]["x"] == []
        # the unprefixed <y/> binds; the empty element's string
        # value is the collection member
        assert data["children"]["y"] == [""]

    def test_prefixed_spellings_never_bind(self):
        XML = '<m xmlns:n="urn:n"><n:y/></m>'
        with Document.parse(XML) as doc:
            data = self._plan({"form": "unqualified"})(doc)
        assert data["children"]["y"] == []

    def test_binds_namespace_less_documents_too(self):
        with Document.parse('<m><y>hi</y></m>') as doc:
            data = self._plan({"form": "unqualified"})(doc)
        assert data["children"]["y"] == ["hi"]

    def test_attr_rows_reject_unqualified(self):
        with pytest.raises(ValueError, match="element rows only"):
            Plan({
                "element_name": "r",
                "attributes": {"a": {
                    "kind": "scalar",
                    "ns": {"form": "unqualified"},
                }},
            })


class TestSerializeOps:
    # leptris_plan_result_build (#408, 1.9.334+): host-assembled
    # results serialize with the plan — no DOM on the host side

    def _plan(self):
        return Plan({
            "element_name": "r",
            "children": [
                {"name": "item", "kind": "collection"},
            ],
        })

    def test_round_trip(self):
        # ("scalar", v) materializes the row's element (the
        # serializer wraps rows in their wire names)
        out = self._plan().serialize_ops([
            ("element", 0, None),
            ("attr", "lang", "en"),
            ("scalar", "alpha"),
            ("scalar", "beta"),
            ("end",),
        ])
        # leptris/leptris#1625 fixed (1.9.336): builder members
        # emit in op order on every platform — strict again
        assert out == '<r lang="en"><item>alpha</item><item>beta</item></r>'

    def test_prefixed_row(self):
        plan = Plan({
            "element_name": "r",
            "ns": {"form": "exact", "uri": "urn:w"},
            "ns_prefix": "w",
            "children": [
                {"name": "item", "ns": {"form": "exact", "uri": "urn:w"},
                 "ns_prefix": "w", "kind": "collection"},
            ],
        })
        out = plan.serialize_ops([
            ("element", 0, None),
            ("element", 0, 0),
            ("end",),
            ("end",),
        ])
        assert 'xmlns:w="urn:w"' in out and "<w:item" in out

    def test_unbalanced_program_raises(self):
        import pytest
        from leptris.error import LeptrisError

        with pytest.raises(LeptrisError):
            self._plan().serialize_ops([
                ("element", 0, None),
                ("scalar", "dangling"),
            ])

    def test_unknown_op_rejected(self):
        import pytest

        with pytest.raises(ValueError, match="unknown plan op"):
            self._plan().serialize_ops([("bogus",)])


class TestIndentHtml:
    # leptris/leptris#1635 (1.9.340+): nested HTML indent — block
    # children nest (libxml2 htmlNodeDumpFormatOutput format=1);
    # 0 keeps the historical §16.2 newline-only shape

    # the engine's #1635 fixture shape; the trailing script
    # sibling was a #1647 workaround (last block child lost
    # nesting) until the fix — kept as the historical shape
    XML = ('<html><head><title>T</title></head><body>'
           '<div id="a"><p>x</p><span>y</span></div>'
           '<script>if (a &lt; b) { c(); }</script></body></html>')

    def test_indent_html_nests(self):
        from leptris import Document, tostring

        with Document.parse(self.XML) as doc:
            out = tostring(
                doc, method="html", pretty_print=True, indent_html=True
            ).decode()
        assert out == (
            "<html>\n"
            "  <head><title>T</title></head>\n"
            "  <body>\n"
            "    <div id=\"a\">\n"
            "      <p>x</p>\n"
            "      <span>y</span>\n"
            "    </div>\n"
            "    <script>if (a < b) { c(); }</script>\n"
            "  </body>\n"
            "</html>"
        )

    def test_legacy_stays_newline_only(self):
        from leptris import Document, tostring

        with Document.parse(self.XML) as doc:
            out = tostring(
                doc, method="html", pretty_print=True
            ).decode()
        # the historical §16.2 shape: newlines, no leading spaces
        assert "\n  " not in out
        assert "<html>\n<head>" in out

    def test_save_html_indent(self):
        import os

        from leptris import Document

        with Document.parse(self.XML) as doc:
            doc.save_html(
                os.path.join(
                    __import__("tempfile").mkdtemp(), "x.html"
                ),
                pretty_print=True,
                indent_html=True,
            )

    def test_last_block_child_nests(self):
        # leptris/leptris#1647 (fixed 1.9.341): a LAST block child
        # used to glue to its parent and lose nesting (the pending
        # indent flush at close-parent didn't fire for trailing
        # blocks); the div is now the only body child on purpose
        from leptris import Document, tostring

        xml = ('<html><head><title>T</title></head><body>'
               '<div id="a"><p>x</p><span>y</span></div>'
               '</body></html>')
        with Document.parse(xml) as doc:
            out = tostring(
                doc, method="html", pretty_print=True, indent_html=True
            ).decode()
        assert out == (
            "<html>\n"
            "  <head><title>T</title></head>\n"
            "  <body>\n"
            "    <div id=\"a\">\n"
            "      <p>x</p>\n"
            "      <span>y</span>\n"
            "    </div>\n"
            "  </body>\n"
            "</html>"
        )
