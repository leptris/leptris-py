"""strict_wf parse option — C-side strict XML/Namespaces validation
(leptris#2607)."""

import pytest

from leptris import Document, ParseError


def test_well_formed_namespaced_document_parses():
    with Document.parse(
        '<r xmlns:p="urn:y"><p:a p:k="1">t</p:a></r>',
        strict_wf=True,
    ) as doc:
        assert doc.root.tag == "r"
    # A default namespace still resolves under strict_wf.
    with Document.parse(
        '<r xmlns="urn:x"><a/></r>', strict_wf=True
    ) as doc:
        assert doc.root.tag == "{urn:x}r"


def test_duplicate_expanded_name_attributes_raise():
    xml = '<r xmlns:p="urn:x" xmlns:q="urn:x" p:a="1" q:a="2"/>'
    with pytest.raises(ParseError, match="duplicate attribute"):
        Document.parse(xml, strict_wf=True)


def test_reserved_xmlns_declaration_raises():
    with pytest.raises(ParseError, match="xmlns prefix cannot be declared"):
        Document.parse('<r xmlns:xmlns="urn:x"/>', strict_wf=True)


def test_namespace_value_character_reference_collision_raises():
    xml = '<r xmlns:p="urn:x" xmlns:q="&#117;rn:x" p:a="1" q:a="2"/>'
    with pytest.raises(ParseError, match="duplicate attribute"):
        Document.parse(xml, strict_wf=True)


def test_raises_even_with_recover():
    with pytest.raises(ParseError):
        Document.parse('<r xmlns:xmlns="urn:x"/>', strict_wf=True, recover=True)


def test_xml11_restricted_character_rules():
    with Document.parse('<?xml version="1.1"?><r>&#x1;</r>', strict_wf=True) as doc:
        assert doc.root.tag == "r"
    with pytest.raises(ParseError, match="restricted XML 1.1 character"):
        Document.parse('<?xml version="1.1"?><r>\x01</r>', strict_wf=True)


def test_default_lane_stays_lenient():
    # Without strict_wf the duplicate expanded-name attributes stay
    # admitted by the default lane.
    with Document.parse(
        '<r xmlns:p="urn:x" xmlns:q="urn:x" p:a="1" q:a="2"/>'
    ) as doc:
        assert doc.root.tag == "r"
