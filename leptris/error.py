"""Exception types for leptris."""

from __future__ import annotations

from . import _ffi


class LeptrisError(Exception):
    """Base error for leptris operations."""


class ParseError(LeptrisError):
    """XML parsing failed (lxml's etree.XMLSyntaxError equivalent)."""


class XPathError(LeptrisError):
    """XPath evaluation failed."""


class XPathEvalError(XPathError):
    """XPath evaluation failed (lxml's etree.XPathEvalError)."""


class XSLTError(LeptrisError):
    """XSLT compilation or transformation failed
    (lxml's etree.XSLTError equivalent)."""


class XQueryError(LeptrisError):
    """XQuery compilation or evaluation failed."""


class DTDError(LeptrisError):
    """DTD parsing or validation failure."""


class XSDError(LeptrisError):
    """XSD schema compilation or lexical-validation failure."""


class RelaxNGError(LeptrisError):
    """RELAX NG schema compilation or validation failed
    (lxml's etree.RelaxNGError equivalent)."""


class SchematronError(LeptrisError):
    """Schematron schema compilation or validation failed."""


def status_message(status: int) -> str:
    """Human-readable text for a LeptrisStatus code, plus the
    thread-local last error when one is recorded."""
    ffi = _ffi.ffi
    text = None
    msg = _ffi.lib.leptris_error_message(status)
    if msg != ffi.NULL:
        text = ffi.string(msg).decode("utf-8", "replace")
    if not text:
        text = f"status {status}"
    last = _ffi.lib.leptris_last_error()
    if last != ffi.NULL:
        detail = ffi.string(last).decode("utf-8", "replace")
        if detail:
            # the thread-local detail often starts with the generic
            # status text; return it alone rather than doubling
            if detail == text or detail.startswith(text + " "):
                return detail
            return f"{text}: {detail}"
    return text
