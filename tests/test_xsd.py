"""XSD tier 1 (libleptris 1.9.319+, #1075): schema compilation and
lexical validation of built-in and user simple types."""

import pytest

from leptris import Document, XSD
from leptris.error import XSDError

SCHEMA = """\
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:element name="root"/>
  <xs:simpleType name="score">
    <xs:restriction base="xs:integer">
      <xs:minInclusive value="0"/>
      <xs:maxInclusive value="100"/>
    </xs:restriction>
  </xs:simpleType>
  <xs:simpleType name="code">
    <xs:restriction base="xs:string">
      <xs:pattern value="[A-Z]{3}"/>
    </xs:restriction>
  </xs:simpleType>
</xs:schema>
"""


class TestCompile:
    def test_valid_schema(self):
        xsd = XSD(SCHEMA)
        assert xsd.declaration_count >= 3
        assert xsd.error() is None
        xsd.close()

    def test_invalid_schema_raises(self):
        with pytest.raises(XSDError):
            XSD("<not-a-schema/>")

    def test_error_carrying_handle_message(self):
        # xsd_compile returns an error-carrying handle; the error
        # detail surfaces in the raised message
        with pytest.raises(XSDError) as exc:
            XSD("<not-a-schema/>")
        assert str(exc.value)


class TestBuiltinValid:
    def test_integers(self):
        xsd = XSD(SCHEMA)
        assert xsd.valid_builtin("xs:integer", "42") is True
        assert xsd.valid_builtin("xs:integer", "-7") is True
        assert xsd.valid_builtin("xs:integer", "4.5") is False
        assert xsd.valid_builtin("xs:integer", "nope") is False

    def test_other_builtins(self):
        xsd = XSD(SCHEMA)
        assert xsd.valid_builtin("xs:boolean", "true") is True
        assert xsd.valid_builtin("xs:boolean", "1") is True
        assert xsd.valid_builtin("xs:boolean", "yes") is False
        assert xsd.valid_builtin("xs:date", "2026-10-08") is True

    def test_unknown_builtin_returns_none(self):
        xsd = XSD(SCHEMA)
        assert xsd.valid_builtin("xs:not-a-type", "1") is None

    def test_reference_spelling_required(self):
        xsd = XSD(SCHEMA)
        # the "xs:NAME" reference spelling is the documented form;
        # a bare name is not in the tier-1 table
        assert xsd.valid_builtin("integer", "42") is None


class TestSimpleValid:
    def test_facet_range(self):
        xsd = XSD(SCHEMA)
        assert xsd.valid("score", "0") is True
        assert xsd.valid("score", "100") is True
        assert xsd.valid("score", "-1") is False
        assert xsd.valid("score", "101") is False

    def test_facet_pattern(self):
        xsd = XSD(SCHEMA)
        assert xsd.valid("code", "ABC") is True
        assert xsd.valid("code", "AB") is False
        assert xsd.valid("code", "abcd") is False

    def test_unknown_type_returns_none(self):
        xsd = XSD(SCHEMA)
        assert xsd.valid("no-such-type", "1") is None

    def test_context_manager(self):
        with XSD(SCHEMA) as xsd:
            assert xsd.valid("score", "50") is True


SCHEMA2 = """\
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:complexType name="itemType">
    <xs:attribute name="id" type="xs:integer" use="required"/>
  </xs:complexType>
  <xs:complexType name="orderType">
    <xs:sequence>
      <xs:element name="item" type="itemType" maxOccurs="unbounded"/>
    </xs:sequence>
    <xs:attribute name="ref" type="xs:integer" use="required"/>
  </xs:complexType>
  <xs:element name="order" type="orderType"/>
</xs:schema>
"""


class TestInstanceValidation:
    def test_valid_document(self):
        xsd = XSD(SCHEMA2)
        with Document.parse(
            '<order ref="1"><item id="1"/><item id="2"/></order>'
        ) as doc:
            assert xsd.validate(doc) is True
        assert xsd.error_log == []

    def test_missing_required_attr_enumerates(self):
        # structural enumeration: the required ref absent
        xsd = XSD(SCHEMA2)
        with Document.parse('<order><item id="1"/></order>') as doc:
            assert xsd.validate(doc) is False
        errors = xsd.error_log
        assert len(errors) >= 1
        assert all(isinstance(e, str) and e for e in errors)
        assert any("ref" in e for e in errors)

    def test_root_attr_lexical_enumerates(self):
        # the ROOT element's own typed attributes check lexically
        xsd = XSD(SCHEMA2)
        with Document.parse('<order ref="oops"><item id="1"/></order>') as doc:
            assert xsd.validate(doc) is False
        # 1.9.337 (leptris-ruby#419): errors carry the owning
        # element and position
        assert any("ref" in e and "@1:" in e for e in xsd.error_log)

    def test_inline_anonymous_content_models_participate(self):
        # leptris/leptris#1592 fixed (1.9.323): inline anonymous
        # complexTypes wire into the instance walk — CONTENT MODEL
        # violations enumerate (they did not participate before)
        INLINE = """\
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:element name="book">
    <xs:complexType>
      <xs:sequence>
        <xs:element name="title" type="xs:token"/>
        <xs:element name="author" type="xs:token"/>
      </xs:sequence>
    </xs:complexType>
  </xs:element>
</xs:schema>
"""
        xsd = XSD(INLINE)
        with Document.parse(
            '<book><title>t</title><author>a</author></book>'
        ) as doc:
            assert xsd.validate(doc) is True
        errors = []
        for bad in ('<book><author>a</author></book>',
                    '<book><title>t</title><author>a</author><isbn/></book>'):
            with Document.parse(bad) as doc:
                assert xsd.validate(doc) is False
                # read the structured report while the validated doc
                # is alive: a content-model error's `component` borrows
                # the instance element's name (dangling once the doc
                # closes; 32-bit musl segfaults reading it — engine
                # contract says component is schema-owned). error_log
                # copies every field into Python strs, so the list
                # stays valid after the with-block.
                errors = list(xsd.error_log)
        assert any(
            "content model" in e for e in errors
        )

    def test_inline_anonymous_attr_participates(self):
        # the #1592-adjacent boundary CLOSED (1.9.331): attribute
        # rows on inline anonymous types participate — required-use
        # and lexical checks both fire
        INLINE = """\
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:element name="order"><xs:complexType>
    <xs:attribute name="ref" type="xs:integer" use="required"/>
  </xs:complexType></xs:element>
</xs:schema>
"""
        xsd = XSD(INLINE)
        with Document.parse('<order ref="1"/>') as doc:
            assert xsd.validate(doc) is True
        with Document.parse('<order/>') as doc:
            assert xsd.validate(doc) is False
            assert any("required" in e for e in xsd.error_log)
        with Document.parse('<order ref="oops"/>') as doc:
            assert xsd.validate(doc) is False
            assert any("lexical" in e for e in xsd.error_log)

    def test_nested_attr_lexical_checked(self):
        # the slice-4 boundary CLOSED (1.9.331, leptris/leptris
        # #1075): nested element attributes lexical-check now
        xsd = XSD(SCHEMA2)
        with Document.parse('<order ref="3"><item id="oops"/></order>') as doc:
            assert xsd.validate(doc) is False
            assert any("lexical" in e for e in xsd.error_log)

    def test_error_log_resets_between_runs(self):
        xsd = XSD(SCHEMA2)
        with Document.parse('<order><item id="oops"/></order>') as doc:
            assert xsd.validate(doc) is False
            assert len(xsd.error_log) >= 1
            # the next validate replaces the accumulated errors
            with Document.parse(
                '<order ref="3"><item id="3"/></order>'
            ) as good:
                assert xsd.validate(good) is True
            assert xsd.error_log == []

    def test_element_target(self):
        xsd = XSD(SCHEMA2)
        with Document.parse(
            '<order ref="2"><item id="9"/></order>'
        ) as doc:
            assert xsd.validate(doc.root) is True

    def test_detached_element_target(self):
        # leptris-py#454: an Element that is no document's root is
        # validated as the validation root (lxml semantics)
        from leptris import etree

        xsd = XSD(SCHEMA2)
        order = etree.Element("order", {"ref": "2"})
        etree.SubElement(order, "item", {"id": "9"})
        assert xsd.validate(order) is True
        bad = etree.Element("order")
        etree.SubElement(bad, "item", {"id": "9"})
        assert xsd.validate(bad) is False

    def test_error_log_entries_carry_attributes(self):
        # entries stay str-compatible and expose lxml's .message
        xsd = XSD(SCHEMA2)
        with Document.parse('<order><item id="1"/></order>') as doc:
            assert xsd.validate(doc) is False
        entry = xsd.error_log[0]
        assert isinstance(entry, str)
        assert entry.message == str(entry)
        assert "ref" in entry.message
        assert entry.line == 1
        assert entry.level == 2
        assert entry.type == entry.kind

    def test_closed_document_raises(self):
        from leptris.error import XSDError

        xsd = XSD(SCHEMA2)
        doc = Document.parse('<order ref="3"><item id="1"/></order>')
        doc.close()
        with pytest.raises(XSDError, match="closed"):
            xsd.validate(doc)


IC_SCHEMA = """\
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:element name="catalog">
    <xs:complexType>
      <xs:sequence>
        <xs:element name="product" maxOccurs="unbounded">
          <xs:complexType>
            <xs:sequence>
              <xs:element name="partNum" type="xs:string"/>
            </xs:sequence>
            <xs:attribute name="id" type="xs:string"/>
          </xs:complexType>
        </xs:element>
      </xs:sequence>
      <xs:key name="productId">
        <xs:selector xpath="product"/>
        <xs:field xpath="@id"/>
      </xs:key>
      <xs:keyref name="productRef" refer="productId">
        <xs:selector xpath="product"/>
        <xs:field xpath="partNum"/>
      </xs:keyref>
    </xs:complexType>
  </xs:element>
</xs:schema>
"""


class TestIdentityConstraints:
    # tier-1 slice 6 (1.9.324+): xs:key / xs:keyref flow through
    # XSD.validate with enumerated errors — no API change. The
    # constraints bind within inline anonymous complexTypes (the
    # engine's own fixture shape); named-type wiring is a boundary.

    def test_unique_keys_and_keyref_valid(self):
        xsd = XSD(IC_SCHEMA)
        with Document.parse(
            '<catalog>'
            '<product id="A1"><partNum>A1</partNum></product>'
            '<product id="B2"><partNum>B2</partNum></product>'
            '</catalog>'
        ) as doc:
            assert xsd.validate(doc) is True
            assert xsd.error_log == []

    def test_duplicate_key_fails(self):
        xsd = XSD(IC_SCHEMA)
        with Document.parse(
            '<catalog>'
            '<product id="A1"><partNum>A1</partNum></product>'
            '<product id="A1"><partNum>A1</partNum></product>'
            '</catalog>'
        ) as doc:
            assert xsd.validate(doc) is False
            assert any("duplicate key" in e for e in xsd.error_log)

    def test_keyref_mismatch_fails(self):
        xsd = XSD(IC_SCHEMA)
        with Document.parse(
            '<catalog>'
            '<product id="A1"><partNum>ZZ</partNum></product>'
            '</catalog>'
        ) as doc:
            assert xsd.validate(doc) is False
            assert xsd.error_log


class TestFromFile:
    # leptris_xsd_compile_file (1.9.331+): relative
    # xs:include/xs:import/xs:redefine schemaLocations resolve
    # against the schema's own directory

    def test_compile_file_with_include(self, tmp_path):
        included = tmp_path / "types.xsd"
        included.write_text(
            '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
            '<xs:complexType name="t">'
            '<xs:attribute name="n" type="xs:integer" use="required"/>'
            "</xs:complexType></xs:schema>"
        )
        main = tmp_path / "main.xsd"
        main.write_text(
            '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
            '<xs:include schemaLocation="types.xsd"/>'
            '<xs:element name="r" type="t"/>'
            "</xs:schema>"
        )
        xsd = XSD.from_file(str(main))
        with Document.parse("<r n=\"5\"/>") as doc:
            assert xsd.validate(doc) is True
        with Document.parse("<r/>") as doc:
            assert xsd.validate(doc) is False
        with Document.parse("<r n=\"oops\"/>") as doc:
            assert xsd.validate(doc) is False

    def test_missing_file_raises(self):
        from leptris.error import XSDError

        with pytest.raises(XSDError, match="could not be read"):
            XSD.from_file("/nonexistent/schema.xsd")
