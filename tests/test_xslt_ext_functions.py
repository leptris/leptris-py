"""Transform-scoped XSLT extension functions (libleptris 1.10.37,
leptris#2686): Python callables registered on a compiled stylesheet
handle, callable from select/match expressions, predicates, AVTs and
params expressions, with typed argument conversion and node-set
return values."""

import gc

import pytest

from leptris import Document, XSLT, tostring
from leptris import _ffi
from leptris.element import Element
from leptris.error import XSLTError
from leptris.node import Node

SOURCE = """<catalog>
  <item price="30">alpha</item>
  <item price="50">beta</item>
  <item price="10">gamma</item>
</catalog>"""


def sheet(body, ns='xmlns:my="urn:test:ext"', exclude="my"):
    return XSLT(
        '<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" '
        f'{ns} exclude-result-prefixes="{exclude}" version="1.0">'
        f"{body}</xsl:stylesheet>"
    )


def apply_unicode(transform, **kwargs):
    with Document.parse(SOURCE) as source:
        result = transform(source, **kwargs)
        try:
            return tostring(result, encoding="unicode")
        finally:
            result.close()


class TestXSLTExtensionFunctions:
    def test_calls_function_from_value_of_select(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="my:double-it(21)"/></out></xsl:template>'
        )
        t.register_function(
            "urn:test:ext", "double-it", 1, 1, lambda n: n * 2
        )
        assert apply_unicode(t) == "<out>42</out>"

    def test_resolves_namespace_uri_through_any_prefix(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="zz:double-it(5)"/></out></xsl:template>',
            ns='xmlns:zz="urn:test:ext"',
            exclude="zz",
        )
        t.register_function(
            "urn:test:ext", "double-it", 1, 1, lambda n: n * 10
        )
        assert apply_unicode(t) == "<out>50</out>"

    def test_callable_from_predicate_with_context_node_set(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="count(//item[my:keep(.)])"/>'
            "</out></xsl:template>"
        )
        seen = []

        def keep(nodes):
            seen.append(nodes)
            return any(n.text == "beta" for n in nodes)

        t.register_function("urn:test:ext", "keep", 1, 1, keep)
        with Document.parse(SOURCE) as source:
            result = t(source)
            assert result.getroot().text == "1"
            result.close()
            assert seen
            assert all(
                isinstance(node, Element) and node.tag == "item"
                for nodes in seen
                for node in nodes
            )
            assert seen[0][0].get("price") == "30"

    def test_callable_from_attribute_value_template(self):
        t = sheet(
            '<xsl:template match="/">'
            "<out tag=\"{my:upper('abc')}\"/></xsl:template>"
        )
        t.register_function(
            "urn:test:ext", "upper", 1, 1, lambda s: s.upper()
        )
        with Document.parse(SOURCE) as source:
            result = t(source)
            assert result.getroot().get("tag") == "ABC"
            result.close()

    def test_converts_string_number_boolean_and_node_set_arguments(self):
        t = sheet(
            '<xsl:template match="/"><out><xsl:value-of '
            "select=\"my:summary(1.5, true(), 'hi', //item)\"/>"
            "</out></xsl:template>"
        )
        got = {}

        def summary(n, b, s, nodes):
            got.update(n=n, b=b, s=s, nodes=nodes)
            return (
                f"{type(n).__name__}|{type(b).__name__}|"
                f"{type(s).__name__}|{type(nodes).__name__}|{len(nodes)}"
            )

        t.register_function("urn:test:ext", "summary", 4, 4, summary)
        with Document.parse(SOURCE) as source:
            result = t(source)
            assert result.getroot().text == "float|bool|str|list|3"
            result.close()
            assert isinstance(got["n"], float) and got["n"] == 1.5
            assert got["b"] is True
            assert got["s"] == "hi"
            assert [n.tag for n in got["nodes"]] == ["item"] * 3
            assert [n.text for n in got["nodes"]] == [
                "alpha", "beta", "gamma"
            ]

    def test_converts_boolean_number_integer_and_none_returns(self):
        t = sheet(
            '<xsl:template match="/"><out half="{my:half(9)}" '
            'inc="{my:inc(4)}" empty="{my:none()}">'
            "<xsl:if test=\"my:is-yes('yes')\">Y</xsl:if>"
            '<xsl:value-of select="my:none()"/></out></xsl:template>'
        )
        t.register_function("urn:test:ext", "half", 1, 1, lambda n: n / 2.0)
        t.register_function("urn:test:ext", "inc", 1, 1, lambda n: n + 1)
        t.register_function("urn:test:ext", "none", 0, 0, lambda: None)
        t.register_function(
            "urn:test:ext", "is-yes", 1, 1, lambda s: s == "yes"
        )
        with Document.parse(SOURCE) as source:
            result = t(source)
            root = result.getroot()
            assert root.get("half") == "4.5"
            assert root.get("inc") == "5"
            assert root.get("empty") == ""
            assert root.text == "Y"
            result.close()

    def test_returns_node_sets_from_callbacks(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<copy><xsl:copy-of select="my:identity(//item)"/></copy>'
            '<first><xsl:copy-of select="my:first(//item)"/></first>'
            '<arr><xsl:copy-of select="my:reversed(//item)"/></arr>'
            '<none><xsl:value-of select="count(my:none(//item))"/></none>'
            "</out></xsl:template>"
        )
        t.register_function("urn:test:ext", "identity", 1, 1, lambda nodes: nodes)
        t.register_function(
            "urn:test:ext", "first", 1, 1, lambda nodes: nodes[0]
        )
        t.register_function(
            "urn:test:ext",
            "reversed",
            1,
            1,
            lambda nodes: list(reversed(nodes)),
        )
        t.register_function(
            "urn:test:ext", "none", 1, 1, lambda nodes: []
        )
        with Document.parse(SOURCE) as source:
            result = t(source)
            root = result.getroot()
            copy = root.find("copy")
            assert [e.text for e in copy] == ["alpha", "beta", "gamma"]
            first = root.find("first")
            assert [e.text for e in first] == ["alpha"]
            arr = root.find("arr")
            assert [e.text for e in arr] == ["gamma", "beta", "alpha"]
            assert root.find("none").text == "0"
            result.close()

    def test_passes_node_set_attribute_arguments_from_predicates(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="count(//item[my:over(@price)])"/>'
            "</out></xsl:template>"
        )
        seen = []

        def over(nodes):
            node = nodes[0]
            seen.append(node)
            return float(node.content) > 20

        t.register_function("urn:test:ext", "over", 1, 1, over)
        with Document.parse(SOURCE) as source:
            result = t(source)
            assert result.getroot().text == "2"
            result.close()
            assert len(seen) == 3
            assert all(isinstance(n, Node) for n in seen)
            assert all(n.type == _ffi.NODE_ATTRIBUTE for n in seen)
            assert [n.content for n in seen] == ["30", "50", "10"]

    def test_rejects_out_of_range_calls_and_bad_registrations(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="my:double-it(1, 2)"/></out></xsl:template>'
        )
        t.register_function(
            "urn:test:ext", "double-it", 1, 1, lambda n: n * 2
        )
        with Document.parse(SOURCE) as source:
            with pytest.raises(XSLTError):
                t(source)
            with pytest.raises(XSLTError):
                t(source, string_params={"unused": "1"})

        fresh = sheet("<xsl:template match='/'/>")
        with pytest.raises(ValueError):
            fresh.register_function(
                "urn:test:ext", "f", 2, 1, lambda a: a
            )
        with pytest.raises(ValueError):
            fresh.register_function(
                "urn:test:ext", "f", -1, 1, lambda a: a
            )
        with pytest.raises(ValueError):
            fresh.register_function(
                "urn:test:ext", "f", 0, -2, lambda a: a
            )
        with pytest.raises(ValueError):
            fresh.register_function("urn:test:ext", "", 0, 0, lambda: None)
        with pytest.raises(TypeError):
            fresh.register_function("urn:test:ext", "f", 0, 0, 42)
        with pytest.raises(TypeError):
            fresh.register_function(
                "urn:test:ext", "f", True, 1, lambda: None
            )
        with pytest.raises(TypeError):
            fresh.register_function(123, "f", 0, 0, lambda: None)

    def test_unregisters_functions(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="my:double-it(4)"/></out></xsl:template>'
        )
        t.register_function(
            "urn:test:ext", "double-it", 1, 1, lambda n: n * 2
        )
        assert apply_unicode(t) == "<out>8</out>"
        assert t.unregister_function("urn:test:ext", "double-it") is True
        assert t.unregister_function("urn:test:ext", "double-it") is False
        with Document.parse(SOURCE) as source:
            with pytest.raises(XSLTError):
                t(source)

    def test_multiple_registrations_replacement_and_isolation(self):
        body = (
            '<xsl:template match="/">'
            "<out a=\"{my:tag('x')}\" b=\"{my:double-it(3)}\"/>"
            "</xsl:template>"
        )
        one = sheet(body)
        two = sheet(body)
        one.register_function(
            "urn:test:ext", "tag", 1, 1, lambda s: f"one:{s}"
        )
        one.register_function(
            "urn:test:ext", "double-it", 1, 1, lambda n: n * 2
        )
        two.register_function(
            "urn:test:ext", "tag", 1, 1, lambda s: f"two:{s}"
        )
        two.register_function(
            "urn:test:ext", "double-it", 1, 1, lambda n: n * 3
        )
        with Document.parse(SOURCE) as source:
            r1 = one(source)
            r2 = two(source)
            assert r1.getroot().get("a") == "one:x"
            assert r1.getroot().get("b") == "6"
            assert r2.getroot().get("a") == "two:x"
            assert r2.getroot().get("b") == "9"
            r1.close()
            r2.close()

        one.register_function(
            "urn:test:ext", "tag", 1, 1, lambda s: f"re:{s}"
        )
        with Document.parse(SOURCE) as source:
            r3 = one(source)
            assert r3.getroot().get("a") == "re:x"
            r3.close()

    def test_unprefixed_functions_and_params(self):
        t = XSLT(
            '<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" '
            'version="1.0">'
            '<xsl:param name="n" select="hostinc(20)"/>'
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="hostinc($n)"/></out></xsl:template>'
            "</xsl:stylesheet>"
        )
        t.register_function(None, "hostinc", 1, 1, lambda n: n + 1)
        with Document.parse(SOURCE) as source:
            result = t(source)
            assert result.getroot().text == "22"
            result.close()
            out = t(source, string_params={"n": "hostinc(30)"})
            assert "<out>32</out>" in out

    def test_surfaces_callback_exceptions_as_transform_errors(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="my:boom()"/></out></xsl:template>'
        )

        def boom():
            raise ValueError("kaboom 42")

        t.register_function("urn:test:ext", "boom", 0, 0, boom)
        with Document.parse(SOURCE) as source:
            with pytest.raises(XSLTError, match="kaboom 42"):
                t(source)
            with pytest.raises(XSLTError, match="kaboom 42"):
                t(source, string_params={"unused": "1"})

        bad = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="my:bad()"/></out></xsl:template>'
        )
        bad.register_function(
            "urn:test:ext", "bad", 0, 0, lambda: {"not": "nodes"}
        )
        with Document.parse(SOURCE) as source:
            with pytest.raises(
                XSLTError,
                match="unsupported extension function return type",
            ):
                bad(source)

    def test_keeps_callbacks_alive_across_gc(self):
        t = sheet(
            '<xsl:template match="/"><out>'
            '<xsl:value-of select="my:double-it(5)"/></out></xsl:template>'
        )
        t.register_function(
            "urn:test:ext", "double-it", 1, 1, lambda n: n * 2
        )
        gc.collect()
        gc.collect()
        assert apply_unicode(t) == "<out>10</out>"

    def test_register_and_unregister_guard_closed_stylesheet(self):
        t = sheet("<xsl:template match='/'/>")
        t.close()
        with pytest.raises(XSLTError):
            t.register_function("urn:test:ext", "f", 0, 0, lambda: None)
        with pytest.raises(XSLTError):
            t.unregister_function("urn:test:ext", "f")
