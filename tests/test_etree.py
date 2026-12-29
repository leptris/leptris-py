"""leptris.etree — lxml-compatible facade (leptris-py#446).

Pins every gap from the issue table: Element(tag) without a
document, SubElement, cross-document append/insert, XMLParser +
parse(file, parser=...), register_namespace, XMLSchema(file=...),
and the fastkml-shaped sequence end to end.
"""

import io

import pytest

from leptris import Document, Element as CoreElement
from leptris import LeptrisError, ParseError
from leptris import etree
from leptris import fromstring, tostring


@pytest.fixture(autouse=True)
def _restore_namespace_map():
    from leptris import _clark

    saved = dict(_clark._NAMESPACE_MAP)
    try:
        yield
    finally:
        _clark._NAMESPACE_MAP.clear()
        _clark._NAMESPACE_MAP.update(saved)


KML_NS = "http://www.opengis.net/kml/2.2"

KML_SCHEMA = """\
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           targetNamespace="http://www.opengis.net/kml/2.2"
           xmlns:kml="http://www.opengis.net/kml/2.2"
           elementFormDefault="qualified">
  <xs:element name="kml">
    <xs:complexType>
      <xs:sequence>
        <xs:element name="Document" type="kml:DocumentType"/>
      </xs:sequence>
    </xs:complexType>
  </xs:element>
  <xs:complexType name="DocumentType">
    <xs:sequence>
      <xs:element name="Placemark" type="kml:PlacemarkType"
                  maxOccurs="unbounded"/>
    </xs:sequence>
  </xs:complexType>
  <xs:complexType name="PlacemarkType">
    <xs:sequence>
      <xs:element name="name" type="xs:string"/>
    </xs:sequence>
  </xs:complexType>
</xs:schema>
"""


class TestModuleSurface:
    def test_etree_importable_from_package(self):
        import leptris

        assert leptris.etree is etree
        assert "etree" in leptris.__all__

    def test_expected_names(self):
        for name in (
            "Element",
            "SubElement",
            "XMLParser",
            "XMLSchema",
            "register_namespace",
            "fromstring",
            "parse",
            "tostring",
        ):
            assert hasattr(etree, name), name

    def test_iselement(self):
        assert etree.iselement(etree.Element("a"))
        assert etree.iselement(fromstring("<a/>"))
        assert not etree.iselement("a")
        assert not etree.iselement(None)


class TestElement:
    def test_element_without_document(self):
        el = etree.Element("root")
        assert el.tag == "root"
        assert tostring(el) == b"<root/>"
        assert isinstance(el, etree.Element)

    def test_element_attrib_and_extra(self):
        el = etree.Element("a", {"k": "v"}, id="7")
        assert el.get("k") == "v"
        assert el.get("id") == "7"
        assert tostring(el) == b'<a k="v" id="7"/>'

    def test_element_clark_tag_emits_declaration(self):
        el = etree.Element("{urn:x}a")
        assert el.tag == "{urn:x}a"
        assert tostring(el) == b'<ns0:a xmlns:ns0="urn:x"/>'
        assert fromstring(tostring(el)).tag == "{urn:x}a"

    def test_element_nsmap_prefixed(self):
        el = etree.Element("{urn:y}b", nsmap={"p": "urn:y"})
        assert el.prefix == "p"
        assert tostring(el) == b'<p:b xmlns:p="urn:y"/>'

    def test_element_nsmap_default(self):
        el = etree.Element("{urn:d}r", nsmap={None: "urn:d"})
        assert el.tag == "{urn:d}r"
        assert el.prefix is None
        assert tostring(el) == b'<r xmlns="urn:d"/>'

    def test_element_clark_attrib(self):
        el = etree.Element("a", {"{urn:q}attr": "v"})
        assert el.get("{urn:q}attr") == "v"
        assert fromstring(tostring(el)).get("{urn:q}attr") == "v"

    def test_element_malformed_clark_rejected(self):
        with pytest.raises(ValueError):
            etree.Element("{urn:x")
        with pytest.raises(ValueError):
            etree.Element("{urn:x}")
        with pytest.raises(ValueError):
            etree.Element("")

    def test_element_type_still_the_core_type(self):
        el = etree.Element("a")
        assert isinstance(el, CoreElement)


class TestSubElement:
    def test_sub_element(self):
        root = etree.Element("root")
        child = etree.SubElement(root, "child", {"a": "1"})
        assert child.tag == "child"
        assert child.getparent().tag == "root"
        assert tostring(root) == b'<root><child a="1"/></root>'

    def test_sub_element_extra_kwargs(self):
        root = etree.Element("root")
        child = etree.SubElement(root, "child", id="9")
        assert child.get("id") == "9"

    def test_sub_element_clark_reuses_parent_namespace(self):
        root = etree.Element("{urn:k}kml")
        pm = etree.SubElement(root, "{urn:k}Placemark", id="p1")
        assert pm.tag == "{urn:k}Placemark"
        out = tostring(root)
        # both elements share the one ns0 declaration
        assert out == (
            b'<ns0:kml xmlns:ns0="urn:k">'
            b'<ns0:Placemark id="p1"/></ns0:kml>'
        )
        reparsed = fromstring(out)
        assert reparsed[0].tag == "{urn:k}Placemark"
        assert reparsed[0].get("id") == "p1"

    def test_sub_element_parent_type_check(self):
        with pytest.raises(TypeError):
            etree.SubElement("not-an-element", "child")


class TestCrossDocumentAppend:
    def test_append_adopts_separately_built_element(self):
        parent = etree.Element("parent")
        child = etree.Element("child")
        child.text = "hi"
        parent.append(child)
        assert tostring(parent) == b"<parent><child>hi</child></parent>"
        assert child.getparent().tag == "parent"
        assert child.document is parent.document

    def test_append_moves_out_of_source_tree(self):
        source = fromstring("<tree><a/><b><c/></b></tree>").document
        target = Document.create()
        root = target.set_root(target.create_element("root"))
        b = source.root[1]
        root.append(b)
        assert tostring(target) == b"<root><b><c/></b></root>"
        assert tostring(source) == b"<tree><a/></tree>"
        assert b.document is target

    def test_append_source_root_moves(self):
        source = fromstring("<tree><a/></tree>").document
        target = Document.create()
        root = target.set_root(target.create_element("root"))
        root.append(source.root)
        assert tostring(target) == b"<root><tree><a/></tree></root>"
        assert source.root is None

    def test_append_closed_source_rejected(self):
        parent = etree.Element("parent")
        other = Document.create()
        stray = other.create_element("c")
        other.close()
        with pytest.raises(LeptrisError):
            parent.append(stray)

    def test_append_type_check(self):
        parent = etree.Element("parent")
        with pytest.raises(TypeError):
            parent.append("text")

    def test_insert_adopts_and_orders(self):
        parent = etree.Element("p")
        etree.SubElement(parent, "a")
        etree.SubElement(parent, "c")
        b = etree.Element("b")
        parent.insert(1, b)
        assert [x.tag for x in parent] == ["a", "b", "c"]
        assert b.getparent().tag == "p"
        assert b.document is parent.document

    def test_insert_boundaries_and_negative_index(self):
        parent = etree.Element("p")
        etree.SubElement(parent, "a")
        etree.SubElement(parent, "b")
        etree.SubElement(parent, "c")
        z = etree.Element("z")
        parent.insert(0, z)
        assert [x.tag for x in parent] == ["z", "a", "b", "c"]
        tail = etree.Element("t")
        parent.insert(99, tail)
        assert parent[-1].tag == "t"
        n = etree.Element("n")
        parent.insert(-1, n)  # list.insert(-1) → before the last
        assert [x.tag for x in parent] == ["z", "a", "b", "c", "n", "t"]

    def test_insert_same_document_moves_child(self):
        parent = etree.Element("p")
        a = etree.SubElement(parent, "a")
        etree.SubElement(parent, "b")
        parent.insert(0, a)
        assert [x.tag for x in parent] == ["a", "b"]
        with pytest.raises(TypeError):
            parent.insert("0", etree.Element("x"))


class TestXMLParser:
    def test_parser_attributes(self):
        parser = etree.XMLParser(
            recover=True, huge_tree=True, remove_blank_text=True
        )
        assert parser.recover is True
        assert parser.huge_tree is True
        assert parser.remove_blank_text is True

    def test_accepts_lxml_tuning_kwargs(self):
        # lxml keywords that libleptris has no knob for are accepted
        parser = etree.XMLParser(
            encoding="utf-8",
            resolve_entities=False,
            no_network=True,
            collect_ids=False,
            dtd_validation=False,
            load_dtd=False,
            ns_clean=True,
            remove_comments=True,
            remove_pis=True,
            strip_cdata=True,
            compact=True,
            schema=None,
            target=None,
            huge_tree=True,
        )
        assert parser.huge_tree is True

    def test_fromstring_with_recover_parser(self):
        malformed = "<a><b></a>"
        with pytest.raises(ParseError):
            etree.fromstring(malformed)
        root = etree.fromstring(
            malformed, parser=etree.XMLParser(recover=True)
        )
        assert root.tag == "a"
        assert root[0].tag == "b"

    def test_fromstring_remove_blank_text(self):
        parser = etree.XMLParser(remove_blank_text=True)
        root = etree.fromstring("<a>  <b/>  </a>", parser=parser)
        assert root.text is None
        assert root[0].tail is None

    def test_fromstring_rejects_non_parser(self):
        with pytest.raises(TypeError):
            etree.fromstring("<a/>", parser=object())

    def test_parse_file_default_parser(self, tmp_path):
        path = tmp_path / "doc.xml"
        path.write_text("<a><b/></a>", encoding="utf-8")
        tree = etree.parse(path)
        assert tree.getroot().tag == "a"
        assert tostring(tree) == b"<a><b/></a>"

    def test_parse_file_with_parser(self, tmp_path):
        path = tmp_path / "doc.xml"
        path.write_text("<a><b></a>", encoding="utf-8")
        tree = etree.parse(path, parser=etree.XMLParser(recover=True))
        assert tree.getroot().tag == "a"
        assert tree.getroot()[0].tag == "b"

    def test_parse_filelike(self):
        data = io.BytesIO(b"<a><b/></a>")
        tree = etree.parse(data)
        assert tree.getroot().tag == "a"

    def test_parse_filelike_with_parser(self):
        data = io.StringIO("<a><b></a>")
        tree = etree.parse(data, parser=etree.XMLParser(recover=True))
        assert tree.getroot()[0].tag == "b"

    def test_parse_base_url_accepted(self, tmp_path):
        path = tmp_path / "doc.xml"
        path.write_text("<a/>", encoding="utf-8")
        tree = etree.parse(path, base_url=str(tmp_path))
        assert tree.getroot().tag == "a"


class TestTostring:
    def test_tostring_bytes_and_unicode(self):
        el = etree.Element("a")
        assert etree.tostring(el) == b"<a/>"
        assert etree.tostring(el, encoding="unicode") == "<a/>"

    def test_tostring_pretty_print(self):
        root = etree.Element("a")
        etree.SubElement(root, "b")
        out = etree.tostring(root, pretty_print=True)
        assert b"\n" in out

    def test_tostring_html_method(self):
        el = etree.Element("br")
        out = etree.tostring(el, method="html")
        assert out == b"<br>"

    def test_tostring_unknown_method(self):
        with pytest.raises(ValueError):
            etree.tostring(etree.Element("a"), method="bogus")

    def test_tostring_document(self):
        doc = Document.parse("<a><b/></a>")
        assert etree.tostring(doc) == b"<a><b/></a>"


class TestRegisterNamespace:
    def test_register_namespace_used_by_element(self):
        etree.register_namespace("r446", "urn:r446")
        el = etree.Element("{urn:r446}e")
        assert el.prefix == "r446"
        assert tostring(el) == b'<r446:e xmlns:r446="urn:r446"/>'

    def test_register_default_namespace(self):
        etree.register_namespace("", "urn:r446d")
        el = etree.Element("{urn:r446d}e")
        assert tostring(el) == b'<e xmlns="urn:r446d"/>'

    def test_register_namespace_also_rides_core_writes(self):
        import leptris

        etree.register_namespace("r447", "urn:r447")
        doc = Document.create()
        root = doc.set_root(doc.create_element("{urn:r447}a"))
        assert tostring(root) == b'<r447:a xmlns:r447="urn:r447"/>'

    def test_register_namespace_type_checks(self):
        with pytest.raises(TypeError):
            etree.register_namespace(None, "urn:x")
        with pytest.raises(TypeError):
            etree.register_namespace("p", 7)

    def test_reserved_prefix_rejected(self):
        with pytest.raises(ValueError):
            etree.register_namespace("ns0", "urn:x")

    def test_reregistering_replaces_old_prefix(self):
        etree.register_namespace("old", "urn:same")
        etree.register_namespace("new", "urn:same")
        el = etree.Element("{urn:same}e")
        assert el.prefix == "new"


class TestXMLSchema:
    def test_xmlschema_file(self, tmp_path):
        schema_path = tmp_path / "schema.xsd"
        schema_path.write_text(KML_SCHEMA, encoding="utf-8")
        schema = etree.XMLSchema(file=schema_path)
        good = fromstring(
            f'<kml xmlns="{KML_NS}"><Document><Placemark>'
            "<name>P</name></Placemark></Document></kml>"
        )
        assert schema.validate(good) is True
        assert schema.error_log == []
        bad = fromstring(f'<kml xmlns="{KML_NS}"><Document/></kml>')
        assert schema.validate(bad) is False
        assert schema.error_log

    def test_xmlschema_assert_valid_raises(self, tmp_path):
        schema_path = tmp_path / "schema.xsd"
        schema_path.write_text(KML_SCHEMA, encoding="utf-8")
        schema = etree.XMLSchema(file=schema_path)
        bad = fromstring(f'<kml xmlns="{KML_NS}"><Document/></kml>')
        with pytest.raises(etree.DocumentInvalid):
            schema.assertValid(bad)

    def test_xmlschema_from_element(self):
        schema = etree.XMLSchema(etree.fromstring(KML_SCHEMA))
        good = fromstring(
            f'<kml xmlns="{KML_NS}"><Document><Placemark>'
            "<name>P</name></Placemark></Document></kml>"
        )
        assert schema.validate(good) is True

    def test_xmlschema_from_text(self):
        schema = etree.XMLSchema(KML_SCHEMA)
        good = fromstring(
            f'<kml xmlns="{KML_NS}"><Document><Placemark>'
            "<name>P</name></Placemark></Document></kml>"
        )
        assert schema.validate(good) is True

    def test_xmlschema_invalid_schema_raises(self):
        with pytest.raises(etree.XMLSchemaError):
            etree.XMLSchema("<not-a-schema/>")

    def test_xmlschema_requires_source(self):
        with pytest.raises(ValueError):
            etree.XMLSchema()


class TestQName:
    def test_clark_and_pair_forms(self):
        qn = etree.QName("{urn:x}local")
        assert qn.localname == "local"
        assert qn.namespace == "urn:x"
        assert str(qn) == "{urn:x}local"
        assert etree.QName("urn:x", "local") == qn
        plain = etree.QName("local")
        assert plain.namespace is None
        assert str(plain) == "local"
        assert qn == "{urn:x}local"
        assert hash(qn) == hash("{urn:x}local")


class TestElementTree:
    def test_wrap_element_and_write(self):
        root = etree.Element("a")
        etree.SubElement(root, "b")
        tree = etree.ElementTree(root)
        assert tree.getroot().tag == "a"
        out = io.BytesIO()
        tree.write(out)
        assert out.getvalue() == b"<a><b/></a>"

    def test_from_file(self, tmp_path):
        path = tmp_path / "doc.xml"
        path.write_text("<a><b/></a>", encoding="utf-8")
        tree = etree.ElementTree(file=path)
        assert tree.getroot().tag == "a"


class TestFastkmlSequence:
    """The fastkml-shaped flow from the issue: Element(tag) without a
    document, SubElement, cross-document append, parse with
    XMLParser(recover=True), XMLSchema(file=...)."""

    def test_fastkml_sequence(self, tmp_path):
        schema_path = tmp_path / "kml.xsd"
        schema_path.write_text(KML_SCHEMA, encoding="utf-8")

        # 1. Element(tag) without a document, Clark tag + nsmap
        kml = etree.Element(f"{{{KML_NS}}}kml", nsmap={None: KML_NS})
        # 2. SubElement in the same namespace
        document = etree.SubElement(kml, f"{{{KML_NS}}}Document")
        # 3. a separately built element, appended across documents
        placemark = etree.Element(f"{{{KML_NS}}}Placemark")
        name = etree.SubElement(placemark, f"{{{KML_NS}}}name")
        name.text = "P"
        document.append(placemark)
        assert placemark.getparent() is not None
        assert placemark.getparent().tag == f"{{{KML_NS}}}Document"

        payload = etree.tostring(kml)
        # the serialized tree is well-formed and namespace-correct
        reparsed = etree.fromstring(payload)
        assert reparsed.tag == f"{{{KML_NS}}}kml"
        assert reparsed[0].tag == f"{{{KML_NS}}}Document"
        assert reparsed[0][0].tag == f"{{{KML_NS}}}Placemark"
        assert reparsed[0][0][0].text == "P"

        # 4. parse with XMLParser(recover=True)
        parser = etree.XMLParser(recover=True, huge_tree=True)
        recovered = etree.fromstring(payload, parser=parser)
        assert recovered.tag == f"{{{KML_NS}}}kml"
        assert recovered[0][0][0].text == "P"

        # 5. XMLSchema(file=...)
        schema = etree.XMLSchema(file=schema_path)
        assert schema.validate(recovered) is True
        assert schema.error_log == []

    def test_fastkml_sequence_recover_repairs_broken_payload(self):
        # a truncated tree is recovered by XMLParser(recover=True)
        parser = etree.XMLParser(recover=True, huge_tree=True)
        root = etree.fromstring("<kml><Document><Placemark>", parser=parser)
        assert root.tag == "kml"
        assert root[0].tag == "Document"
        assert root[0][0].tag == "Placemark"


SIMPLE_XSD = (
    '<schema xmlns="http://www.w3.org/2001/XMLSchema">'
    '<element name="a" type="string"/></schema>'
)


class TestIssue454Gaps:
    """The remaining lxml gaps reported in leptris-py#454 (the
    fastkml backend test: schema.validate(Element), element
    equality/remove, XPathEvalError, structured error_log entries,
    strict undeclared-prefix rejection)."""

    @pytest.fixture
    def schema(self, tmp_path):
        path = tmp_path / "s.xsd"
        path.write_text(SIMPLE_XSD, encoding="utf-8")
        return etree.XMLSchema(file=path)

    def test_validate_element_object(self, schema):
        # the issue's first snippet: validating an Element, not just
        # fromstring, must work like lxml
        assert schema.validate(etree.Element("a")) is True
        assert schema.validate(etree.fromstring(b"<a/>")) is True
        assert schema.validate(etree.Element("b")) is False

    def test_validate_child_element_as_root(self, schema):
        # lxml validates the element's subtree, not its document
        root = etree.fromstring(b"<p><a/><b/></p>")
        assert schema.validate(root[0]) is True
        assert schema.validate(root[1]) is False

    def test_element_equality_and_hash(self):
        parent = etree.Element("p")
        child = etree.SubElement(parent, "c")
        assert parent[0] == child
        assert not (parent[0] != child)
        assert hash(parent[0]) == hash(child)
        assert child == child
        assert child != None  # noqa: E711 — lxml comparison shape
        assert child != "c"
        # distinct parses are distinct nodes, never equal
        assert etree.fromstring(b"<a/>") != etree.fromstring(b"<a/>")

    def test_remove_child(self):
        parent = etree.Element("p")
        child = etree.SubElement(parent, "c")
        parent.remove(child)
        assert len(parent) == 0
        assert list(parent) == []
        assert child.getparent() is None
        assert etree.tostring(parent) == b"<p/>"
        assert etree.tostring(child) == b"<c/>"
        # the detached child can be re-attached
        parent.append(child)
        assert parent[0] == child
        assert etree.tostring(parent) == b"<p><c/></p>"

    def test_remove_non_child_raises_value_error(self):
        parent = etree.Element("p")
        child = etree.SubElement(parent, "c")
        parent.remove(child)
        with pytest.raises(ValueError):
            parent.remove(child)
        with pytest.raises(ValueError):
            parent.remove(etree.Element("x"))

    def test_xpath_eval_error_is_exposed_and_raised(self):
        from leptris.error import XPathError

        assert issubclass(etree.XPathEvalError, XPathError)
        with pytest.raises(etree.XPathEvalError):
            etree.fromstring(b"<a/>").xpath("///")
        with pytest.raises(etree.XPathEvalError):
            etree.fromstring(b"<a/>").xpath("a[")

    def test_error_log_entries_carry_lxml_attributes(self, schema):
        assert schema.validate(etree.fromstring(b"<b/>")) is False
        entry = list(schema.error_log)[0]
        # str-compatible message (existing tests) plus lxml's fields
        assert isinstance(entry, str)
        assert entry.message
        assert entry.message == str(entry)
        assert entry.line == 1
        assert entry.column >= 0
        assert entry.level == 2
        assert entry.type
        assert entry.kind == entry.type

    def test_strict_parse_rejects_undeclared_prefix(self):
        with pytest.raises(etree.XMLSyntaxError):
            etree.fromstring(
                b"<a><x:b/></a>", etree.XMLParser(recover=False)
            )
        with pytest.raises(etree.XMLSyntaxError):
            etree.fromstring(b"<a><x:b/></a>")
        with pytest.raises(etree.XMLSyntaxError):
            etree.fromstring(b'<a x:y="1"/>')

    def test_strict_parse_file_rejects_undeclared_prefix(self, tmp_path):
        path = tmp_path / "doc.xml"
        path.write_bytes(b"<a><x:b/></a>")
        with pytest.raises(etree.XMLSyntaxError):
            etree.parse(path)

    def test_recover_accepts_undeclared_prefix(self):
        root = etree.fromstring(
            b"<a><x:b/></a>", etree.XMLParser(recover=True)
        )
        assert root.tag == "a"
        assert root[0].prefix == "x"

    def test_declared_and_xml_prefixes_still_parse(self):
        root = etree.fromstring(
            b'<a xmlns:x="urn:x" xml:lang="en"><x:b x:y="1"/></a>'
        )
        assert root[0].tag == "{urn:x}b"
        assert root[0].get("x:y") == "1"
        assert root[0].get("{urn:x}y") == "1"
