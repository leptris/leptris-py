# leptris (Python) — lxml-shaped bindings for libleptris

`leptris` wraps the [libleptris](https://github.com/leptris/leptris)
C API (XML 1.0 parsing, XPath 1.0) using `cffi` in ABI mode, with a
required C accelerator for Element allocation and the hot accessors
(`tag`, `text`, `attrib`, `get`, indexing, sibling navigation and
plain-path XPath evaluation). Wheels ship it compiled; sdist builds
require a C compiler.

The pinned libleptris version lives in `libleptris-version.txt`
(lockstep releases); CI builds it from the release tarball.
**Platform wheels bundle the compiled engine** — `pip install
leptris` works with no extra setup on macOS (x86_64/arm64), Linux
(manylinux + musllinux, x86_64/aarch64) and Windows (amd64/arm64).

## Requirements

- Python 3.9+
- `cffi` (installed automatically)
- nothing else for wheel installs — the pinned libleptris is
  vendored into `leptris/_vendor/` by the wheel build
  (`scripts/vendor_libleptris.sh`). Wheels carry the compiled
  library AND its exact source (`_vendor/engine/`, with rebuild
  instructions in `_vendor/README.md`)
- source installs (`pip install --no-binary leptris`) need a C
  toolchain + cmake; the sdist bundles the pinned engine source
  and compiles it at install time — no `LEPTRIS_LIB_PATH`

### Supported runtimes

- **CPython 3.9+** (abi3 wheels; one wheel per platform covers every
  supported CPython, including future 3.x releases)
- **Free-threaded CPython (3.13t/3.14t)**: supported — cp314t wheels
  ship for every platform, built with `Py_GIL_DISABLED` (version-
  specific; the accelerator's Fns table is write-once at import).
  Contract: **one document per thread** (documents may migrate
  between threads between calls); the shared SAX recorder is
  internally serialized
- **PyPy / GraalPy**: unsupported — the accelerator is required
  (single-mode by design); a pure-cffi fallback would contradict
  the binding's purpose. Revisit only on real demand.

### Wheel platforms

Every release ships a universal wheel per platform (abi3, covering
all CPython 3.9+) plus the matching free-threaded cp314t wheel and
a source distribution. Each wheel runs the full test suite on its
platform as part of the release build.

| Platform | Wheels | Notes |
|---|---|---|
| Linux x86_64 (glibc ≥ 2.17) | abi3 + cp314t | manylinux |
| Linux x86_64 (musl) | abi3 + cp314t | musllinux (Alpine) |
| Linux aarch64 (glibc / musl) | abi3 + cp314t | native runners |
| Linux ppc64le | abi3 | full suite under qemu |
| Linux s390x | abi3 | big-endian; full suite under qemu |
| Linux riscv64 | abi3 | full suite under qemu (glibc + musl) |
| Linux i686 (glibc + musl) | abi3 | manylinux2014 tags; full suite (musl under qemu) |
| Linux armv7l (glibc + musl) | abi3 | manylinux2014 tags (glibc-2.17 libm compat); full suite under qemu |
| macOS x86_64 + arm64 | abi3 + cp314t | universal2; x86_64 slice Rosetta-tested |
| Windows x64 + ARM64 | abi3 + cp314t | suite runs on both architectures |
| Windows x86 (32-bit) | abi3 | first wheel in 1.9.280.0 (engine #1456) |

Every leg is required: a red leg fails the release before publish.

For a **development checkout** (or to use your own libleptris
build), the loader also accepts a shared library
(`libleptris.dylib` / `.so` / `.dll`) on the loader path, or one
named by `LEPTRIS_LIB_PATH` (which must name the library
**file** — the loader `dlopen`s it verbatim; it takes precedence
over the vendored copy):

```bash
cmake -B build -S /path/to/leptris -DLEPTRIS_BUILD_SHARED=ON
cmake --build build --target leptris_shared
export LEPTRIS_LIB_PATH=/path/to/leptris/build/src/libleptris.dylib
```

## Quick start

```python
from leptris import fromstring, tostring

root = fromstring("<library><book id='1' lang='en'>Ulysses</book></library>")

root.tag                                # "library"
root[0].get("id")                       # "1"
root[0].attrib                          # {"id": "1", "lang": "en"}
root[0].text                            # "Ulysses"

root.xpath("count(//book)")             # 1.0
[b.text for b in root.findall("book")]  # ["Ulysses"]

tostring(root[0], encoding="unicode")   # "<book id=\"1\" lang=\"en\">Ulysses</book>"
```

Documents own the tree; use the context manager or `close()`:

```python
from leptris import parse

with parse("catalog.xml") as doc:
    doc.xpath("//book[@lang='en']")
```

Namespaces, variables, canonical XML and streaming:

```python
root.xpath("//x:item", namespaces={"x": "urn:ex"})
root.xpath("//book[@id=$id]", variables={"id": "2"})
c14n(root, exclusive=True)

from leptris import sax
sax.parse(xml, handler)                       # one-shot
with sax.StreamingParser(handler) as parser:  # push, constant memory
    parser.feed(chunk, final=last)

for rec in sax.records(xml):                  # one-crossing records tape
    ...                                       # (leptris 1.9.237.1+)
```

## XSLT and XPath version support

`leptris.XSLT(stylesheet)` compiles once, applies to any Document, and
returns a Document; `leptris.XPath(expression)` compiles an XPath for
repeated evaluation. Which language constructs work is decided by the
engine — the matrix below is **measured against libleptris 1.9.32**
(audited through this binding; the upstream gap ledger is
[leptris/leptris#685](https://github.com/leptris/leptris/issues/685)).

| language | status | notes |
|---|---|---|
| XSLT 1.0 | **full** | libxslt conformance suite 205/205 upstream; EXSLT math/set/str/date included |
| XSLT 2.0 | partial | ✓ `for-each-group`, `analyze-string` + `regex-group()`, `xsl:number` formats, `xsl:assert`, `xsl:sequence` (multi-item), `xsl:perform-sort` · ✗ `xsl:function`, tunnel parameters, shadow attributes, `xsl:result-document`, `@separator` |
| XSLT 3.0 | increments | ✓ `try`/`catch` (with `$err:description`), `accumulator` (gated by `xsl:mode use-accumulators`), `iterate` + `break` + `on-completion`, `on-empty`, `evaluate`, grouping, modes, `where-populated`, `on-non-empty`, `next-match`, `fork`, `@start-at`, composite keys, tunnel params, `copy/@select`, `xsl:namespace`, `xsl:document`, `@default`, `merge`, `result-document` (writes the href target), character maps · ✗ `package`, `xsl:map`, `xsl:evaluate` with-params, `next-iteration` chaining |
| XPath 1.0 | **full** | complete core function library |
| XPath 2.0 | **grammar complete** | ✓ quantified (`some`/`every`), set algebra (`union`/`intersect`/`except`), node comparisons (`is`, `<<`, `>>`), `()`, `ends-with`, `deep-equal`, value comparisons, `cast`/`castable`/`treat`/`instance of`, function items + HOFs (1.9.73+) · function slices by group (sequences, regex, `math:`, strings/QNames/URIs, dates, `xs:` constructors); remaining: `format-date`/`format-time`, JSON, `map:`/`array:` constructors · `format-number` works in plain XPath since 1.9.80 |
| XPath 3.1 | lane 0 | ✓ `let`, simple map `!`, arrow `=>`, string concat `\|\|` — through both `XPath()` and XSLT · ✗ function items, inline functions, maps, arrays, string constructors |
| DTD | **validation** | `leptris.DTD(text)` / `.from_file(path)` / `.from_document(doc)` (the DOCTYPE internal subset, doc-owned) — compile once, `.validate(doc)` → bool with `.error_log` (message/element/line/column); `.parse_external_subset(text)` merges external declarations (first-decl-wins), `.set_pe_loader(fn)` resolves external parameter entities with application-owned I/O — libleptris 1.9.202+ |
| XSD (W3C XML Schema) | **tier 1** | `leptris.XSD(text)` — schema compilation + lexical validation: `valid_builtin("xs:integer", "42")` and `valid(type_name, lexical)` over user simpleTypes with restriction facets — libleptris 1.9.319+; **instance validation** `xsd.validate(doc)` (or an Element as the validation root — a document-less `etree.Element`/`create_element` element validates as the root of a copy) → bool with enumerated `error_log` (str-compatible entries with lxml's `.message`/`.line`/`.column`/`.level`/`.type`, plus the engine's `.kind`/`.component`); `XSD.from_file(path)` resolves relative xs:include/xs:import schemaLocations (#1075 complete — content models, instance validation, identity constraints) — libleptris 1.9.321+ |
| RELAX NG | **core subset** | `leptris.RelaxNG(schema)` / `.from_file(path)` — compile once, `.validate(doc)` → bool with Jing-shaped `.error_log`; element/attribute/text/data/value/choice/group/interleave/repeats/ref — libleptris 1.9.115+ ([#878](https://github.com/leptris/leptris/issues/878)) |
| XML diff | **native** | `leptris.diff(a, b[, ignore_ws_text])` — digest-pruned ordered edit script (iterate `DiffOp(type, path, name, before, after)`; `serialize()` line-per-op) — libleptris 1.9.144+ |
| XQuery | **1.0 core + 3.x increments** | `leptris.XQuery(query)` — FLWOR (`for`/`let`/`where`/`order by`/`return`/`group by`, positional `at`, tumbling/sliding windows), prolog (`declare variable`/`namespace`/`function local:*` incl. **external variables** with QT3-style select bindings via `variables=`),, constructors, `doc()`/`collection()`, try/catch, typeswitch — libleptris 1.9.68+; 3.1 remainder (maps/arrays, modules) tracked in [#684](https://github.com/leptris/leptris/issues/684) |

XQuery 1.0 core is a first-class API since libleptris 1.9.64:

```python
from leptris import Document, XQuery

with Document.parse("<r><item v='1'>alpha</item><item v='5'>beta</item></r>") as doc:
    XQuery("for $i in //item where $i/@v > 1 return string($i)")(doc)  # ['beta']
    XQuery("declare variable $n := 3; <out>{$n * 2}</out>")(doc)       # [<Element 'out'>] — real nodes (1.9.314+); tostring() for markup
    XQuery("declare function local:dbl($x) { $x * 2 }; local:dbl(4)")(doc)  # 8.0
```

### Schema-descriptor materialization (`Plan`, libleptris 1.9.162+)

Compile a descriptor once, materialize whole documents in one native
pass — the tree-shaped ABI lutaml-model hosts consume (leptris/leptris#1039):

```python
from leptris import Document, Plan

catalog = Plan({
    "element_name": "catalog",
    "children": [
        {"name": "item", "kind": "collection", "plan": {
            "element_name": "item",
            "attributes": {"id": {}, "price": {}},
            "children": [{"name": "title"}],
        }},
        {"name": "note", "kind": "raw"},
    ],
})
with Document.parse(xml) as doc:
    data = catalog(doc)   # {"attributes": {...}, "children": {...}}
```

Row kinds: `scalar`, `collection` (list), `nested` (element plan),
`raw` (serialized subtree), `content` (mixed-content text runs, name
may be `""`), `callback` (`PlanCallback(value, position, type_tag)`
— the escape hatch for host-side procs). Results are shape-stable
(absent rows yield `None` / `[]`); namespace forms via
`ns={"form": "none"|"exact"|"any", "uri": ...}`, flags via
`{"mixed_content", "ordered", "cdata", "ns_lenient"}`.

Serialize a walk (`serialize`) or a host-assembled flat op program
(`serialize_ops`) back to XML; `indent`/`indent_unit` pretty-print
element boundaries (1.9.341+, #425). `document_ops(ops)` and
`to_document(element_or_document)` materialize the same results as
native `Document` trees — attributes verbatim, root namespace
declarations riding as `xmlns` attributes — with no string round
trip (1.9.341+, #426):

```python
doc = catalog.document_ops([
    ("element", 0, None), ("attr", "id", "c1"),
    ("element", 0, 0), ("attr", "id", "i1"),
    ("scalar", "first"), ("end",), ("end",),
])
doc.getroot()[0].tag   # "item"
```

The default surface is the full XPath 3.1 grammar. To pin the
strict XPath 1.0 surface (3.x-only syntax raises `XPathError`),
pass `version="1.0"` — on `Document.xpath`, `Element.xpath`, and
the compiled `XPath` class (`XPath(expr, version="1.0")`):

```python
root.xpath("count(//book)", version="1.0")          # works — 1.0 grammar
root.xpath("//book ! @id", version="1.0")           # XPathError: 3.x syntax
XPath("//book[1]/@id", version="1.0")(root)         # compiled + strict
```

XPath 3.1 composition and XSLT 3.0 instructions flow through the
existing API with zero binding change:

```python
from leptris import Document, XPath, XSLT, tostring

with Document.parse("<r><item v='1'>alpha</item><item v='5'>beta</item></r>") as doc:
    doc.getroot().xpath("let $n := //item[2] return $n/@v")      # ['5']
    doc.getroot().xpath("(//item ! string(.)) => count()")        # 2.0

    style = XSLT("""<xsl:stylesheet version="3.0"
        xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
      <xsl:mode use-accumulators="depth"/>
      <xsl:accumulator name="depth" initial-value="0">
        <xsl:accumulator-rule match="*" phase="start" select="$value + 1"/>
        <xsl:accumulator-rule match="*" phase="end" select="$value - 1"/>
      </xsl:accumulator>
      <xsl:template match="/"><o>
        <xsl:iterate select="//item">
          <i d="{accumulator-before('depth')}"/>
        </xsl:iterate>
      </o></xsl:template>
    </xsl:stylesheet>""")
    print(tostring(style(doc), encoding="unicode"))
    # <o><i d="2"/><i d="2"/></o>   # items sit at depth 2 (r → item)
```

Unsupported constructs fail at `XSLT()` compile time or at evaluation
with `LeptrisError` — except two instructions that still produce
empty output instead of an error (`xsl:map`/`xsl:map-entry`, and
`xsl:value-of/@separator` is ignored); tracked in the
#685/#690 ledgers above.

Transform-scoped extension functions (libleptris 1.10.37) register a
Python callable on a compiled stylesheet; it is callable only from
transforms of that handle — `select`/`match` expressions, predicates,
attribute value templates (`{...}`), `xsl:value-of`/`xsl:if` tests, and
top-level param expressions:

```python
transform = XSLT(stylesheet_xml)
transform.register_function("urn:my", "double", 1, 1, lambda n: n * 2)
transform(doc, params={"n": "my:double(21)"})
transform.unregister_function("urn:my", "double")
```

Arguments arrive as Python values (`str`, `float`, `bool`, and a list
of `Element`/`Node` wrappers for node-sets); return a `str`, `int`,
`float`, `bool`, `None` (empty string), a list of nodes, or a single
`Element`/`Node`/`Document`. A Python exception or unsupported return
type fails the transform with `XSLTError` carrying the message.

## HTML parsing

`leptris.html` (libleptris 1.9.75+) — tolerant HTML in the shape of
lxml's `etree.HTMLParser`: implied end tags, void elements,
case-insensitive names, unquoted attributes, the named-entity
table, and a synthesized `<html>/<head>/<body>` wrapper:

```python
from leptris import html

r = html.fromstring("<p>hello <b>world")   # <html><head/><body><p>hello <b>world</b></p></body></html>
with html.document("<td>c") as doc:
    doc.xpath("count(//td)")               # 1.0
```

Since libleptris 1.9.76 the output is byte-exact with lxml's
`etree.HTMLParser` (minimized attributes are empty strings; no
empty `<head/>` is emitted) — leptris/leptris#813. The one
deliberate `html4` divergence: a leading `script`/`style` run
stays in `body` (the fragment shape), where lxml's libxml2 lifts
it to `head`.

Two modes (libleptris 1.9.104+): the default `html4` keeps this
compatibility shape; `mode="whatwg"` selects the WHATWG-conformant
engine — with libleptris 1.9.196 the WHATWG conformance corpus is
at zero divergences (leptris/leptris#659 complete): tree
construction, foster parenting, adoption agency, in-select/table
scope, and the foreign-content rules all match the specification.
**leptris fully provides HTML.**

Building HTML works like building XML, on an HTML-mode document —
serialization emits void elements without closing tags and keeps
`<br>`-style names un-XHTML-ed (libleptris 1.9.225+):

```python
from leptris import html
import io

doc = html.create()
p = doc.create_element("p", {"class": "intro"})
doc.set_root(p)
p.text = "hello"
buf = io.BytesIO(); doc.save_html(buf)   # <p class="intro">hello</p>
```

`tostring(node, method="html")` forces HTML output for any tree;
HTML-parsed and `html.create()` documents serialize as HTML by
default.

## Migrating from lxml

`leptris.etree` is an lxml-compatible facade for libraries that
already switch between etree implementations: `etree.Element(tag,
attrib=None, nsmap=None, **extra)` builds an element without a
Document, `etree.SubElement(parent, tag)`, `etree.XMLParser(recover=True,
huge_tree=True, remove_blank_text=True, ...)`, `etree.parse(source,
parser=...)`, `etree.fromstring`, `etree.tostring`,
`etree.register_namespace(prefix, uri)` and `etree.XMLSchema(file=...)`
(`XSD.from_file`). `Element.append` / `Element.insert` move an
element built in another document into the target tree (one-pass
re-home), and Clark-notation names (`"{uri}local"`) written through
`create_element` / `create_child` / `set` emit the namespace
declaration the output needs (`register_namespace` picks the prefix),
so the serialized tree is always well-formed. `Element.remove(child)`
detaches a child (lxml semantics: `ValueError` for a non-child; the
detached element stays usable and re-attachable), elements compare
equal and hash equal when they denote the same node of the same
document (`parent[0] == child`), `etree.XPathEvalError` is the etree
spelling of `leptris.XPathError`, `schema.validate(element)` validates
an element subtree — detached and document-less elements included — as
the validation root (the caller's tree untouched), and
`XMLSchema.error_log` entries carry lxml's `.message` / `.line` /
`.column` / `.level` / `.type` fields. Strict parses (`recover=False`)
reject undeclared namespace prefixes like lxml.

| lxml | leptris | Notes |
|---|---|---|
| `etree.fromstring` / `etree.XML` | `fromstring` / `XML` | |
| `etree.parse` | `parse` | paths and file-likes; **no URLs** |
| `etree.tostring(elem, …)` | `tostring(elem, …)` | bytes by default, `encoding="unicode"` for str |
| `elem.tag` / `.text` / `.tail` | same | `tag` uses `{uri}local` Clark notation; CDATA merges into text (lxml's default parser behavior) |
| `elem.attrib` / `.get()` / `.keys()` / `.items()` | same | `attrib` is a **read-only** Mapping |
| `elem.getparent/getnext/getprevious` | same | |
| `elem[i]`, `len(elem)`, iteration, slices | same | indexing is child indexing, never attribute lookup |
| `elem.iter()` / `.iterdescendants()` / `.itertext()` | same | elements only (ElementTree semantics); lxml's `iter()` also yields comments/PIs |
| `elem.find/findall/findtext` | same | accepts full XPath 1.0 — a superset of ElementPath — including `{uri}local` names |
| `elem.xpath(expr, namespaces=…)` | same | plus `variables={…}` (leptris extension) |
| `etree.c14n` / `etree.XInclude` | `c14n(…)` / `doc.process_xinclude()` | |
| `etree.XMLSyntaxError` | `ParseError` | XPath failures raise `XPathError` (also reachable as `etree.XPathEvalError` / `etree.XPathError`); XSLT raises `XSLTError`, XQuery `XQueryError` — all subclass `LeptrisError` |
| `etree.Element`/`SubElement`/`append`/`set` | `leptris.etree` or the **create path** | `etree.Element(tag)`/`etree.SubElement(parent, tag)` build without a Document; `Element.append`/`insert`/`remove` (append/insert adopt a child from another document; `remove` detaches a direct child); otherwise `Document.create()` + `create_element(name)` + `set_root()` (returns the installed element; foreign parentless elements adopt by copy, 1.9.298+), `Element.create_child(name)`/`append(el)`/`set(name, value)` + the `.text` setter — libleptris 1.9.216+; `remove` via `Document.remove_*` (doctype/child); Clark `"{uri}local"` names write namespace declarations |
| document-level comments / PIs | `doc.toplevel_comments()` / `doc.toplevel_pis()` | prolog then epilog; requires libleptris 1.9.3+ |
| `etree.iterparse` | `leptris.iterparse(source, full_document=False)` | bounded by the largest subtree; yields `("end", element)`; elements borrowed until the next yield; tags resolve namespaces (Clark notation, libleptris 1.9.4+). **Truncated or malformed input raises ParseError** (both modes, libleptris 1.9.15+). `full_document=True` yields every element in completion order. Perf opt-outs: `skip_dup_detection=True` / `skip_source_positions=True` (libleptris 1.9.284+, ~48% faster on diagnostics-free streams) |
| smart strings | plain `str` | XPath string/attribute results |
| `elem.nsmap` | **absent** | use `elem.namespace` / `elem.prefix` and `xpath(namespaces=…)` |
| `etree.XPath` compiled objects | `leptris.XPath(expression)` | compile once, evaluate many; contexts, namespaces, and variables supported |
| `etree.XSLT` | `leptris.XSLT(stylesheet)` | compile once, apply to any Document — see the [version support matrix](#xslt-and-xpath-version-support) above; apply-time top-level params: `transform(doc, params={"n": "//v"})` (XPath-expression values, libleptris 1.9.287+) or `string_params` for the serialized result |
| `elem.sourceline` | same | requires libleptris 1.3.0+ |
| undeclared XPath prefix | raises in lxml | evaluates to an empty nodeset here |
| ATTLIST default attributes | applied by lxml's default parser | excluded by default (ElementTree-like; XML 1.0 §5 permits either) — `Document.parse(xml, attribute_defaults=True)` opts in |
| declared non-UTF-8 bytes (UTF-16, latin-1, …) | auto-detected | auto-detected — declared encodings route through the converter, others retry on failure (libleptris 1.9.15+) |
| parser options (`remove_blank_text`, …) | `etree.XMLParser(remove_blank_text=True)` | `Document.parse(xml, remove_blank_text=True)` — ~35% faster on pretty-printed input; also `attribute_defaults=True`, `recover=True` (XML_PARSE_RECOVER parity — structural errors keep the best-effort tree with per-recovery diagnostics on `Document.parse_diagnostics`, 1.9.344+), and the perf opt-outs `skip_dup_detection=True` / `skip_source_positions=True` (1.9.273+, ~13% faster on diagnostics-free workloads); the streaming twins on `iterparse`/`sax.parse`/`StreamingParser` (1.9.284+, ~48% on streams) |
| nested HTML indent | — | `tostring(..., method="html", pretty_print=True, indent_html=True)` / `save_html(..., indent_html=True)` — block children nest; default stays §16.2 newline-only (1.9.340+) |
| bulk attribute read | — | `elem.attribute_pairs()` — all attributes as `(name, value)` pairs in one C pass (1.9.216+) |
| typed attribute read | — | `elem.get_int/get_float/get_bool(name, default)` — conversion engine-side, one crossing (1.9.280.1+); strict: unparseable or missing -> `default` |
| bulk attribute read (ns) | — | `elem.attribute_pairs(ns=True)` — `(name, value, prefix, uri)` 4-tuples in one crossing; URI resolved through in-scope declarations, reserved `xml:` binding included (1.9.353+) |
| subtree walk | `elem.iter()` | `elem.visit_entering(fn)` — one callback per node entered, document order, no re-visit after the subtree (1.9.232+) |
| host-assembled results | — | `Plan.serialize_ops(ops)` — serialize a flat op program (element/attr/scalar/end tuples) guided by the plan, no DOM needed (1.9.334+); `indent`/`indent_unit` pretty-print (1.9.341+) |
| result -> native tree | — | `Plan.document_ops(ops)` / `Plan.to_document(doc)` — build a `Document` from an op program or a walk, attributes verbatim, `xmlns` declarations on the root, no string round trip (1.9.341+) |
| catch-all child rows | — | plan child rows take `{"kind": "wildcard"}` — the unbound remainder as RAW subtrees (or walked via a nested `"plan"`); `Plan.serialize(doc)` serializes a walk back to XML with `ns_prefix` declarations (1.9.312+) |
| content digest | — | `elem.digest([drop_whitespace][, attr_order])` — Merkle hash of the subtree; stable across processes (`attr_order`: 1.9.208+) |

## Layout

- `leptris/_ffi.py` — cdef mirror of the public headers + loader
  (the only place libleptris is declared)
- `leptris/_engine.py` — the compile-once lifecycle base shared by
  the compiled language objects (`XSLT`, `XQuery`, future `RelaxNG`)
- `leptris/_results.py` — the result model: engine results to
  Python values (nodeset wrapping, scalar conversion), shared by
  every evaluation surface
- `leptris/_leptrisaccel.c` — the C accelerator (abi3): allocates
  Elements and runs the hot accessors, subtree iteration, the parse
  and serialization seams, and the per-document element registry;
  bound to libleptris by the positional protocol in `element.py`
- `leptris/element.py`, `document.py`, `node.py`, `xpath.py` —
  the Python surface: queries, walks, documents; `node.py` exposes
  the full DOM (comments, CDATA, PIs) beneath the ElementTree shape
- `leptris/api.py` — `fromstring`/`parse`/`tostring`/`c14n`/
  `iterparse`
- `leptris/sax.py` — SAX one-shot and streaming
- `leptris/etree.py` — lxml-compatible facade (`Element` /
  `SubElement`, `XMLParser`, `XMLSchema(file=...)`,
  `register_namespace`); `leptris/_clark.py` — the Clark-notation
  write helpers that emit namespace declarations
- `tests/` — pytest suite (`pytest` with `LEPTRIS_LIB_PATH` set)
- `benchmarks/` — matrix vs lxml/ElementTree/minidom (`pip install
  .[bench]`, then `python -m benchmarks.matrix`)

## Memory model

The `Document` owns the whole tree and its pool. Accessor strings
are copied into Python `str` at the boundary, so nothing depends on
document lifetime after a call returns. Elements keep a reference to
their `Document`, so the pool cannot be freed while any wrapper is
alive. Prefer explicit `close()` / the context manager; `__del__` is
a refcounting safety net, not a contract. Using an element after its
document is closed raises `LeptrisError`.

## Versioning

`libleptris-version.txt` pins the library release the binding is
built and tested against. Since 1.9.76.0 the package version is
**`{c-full-semver}.{patch}`** — the pinned libleptris version plus
a binding-local patch counter: lib 1.9.76 → `1.9.76.0`, then
`1.9.76.1` for binding-only fixes against the same pin, resetting
the patch whenever the pin moves. (1.2.0–1.27.1 were the interim
own-semver line.) `pyproject.toml` and `leptris/__init__.py` must
agree at release time.

## Publishing

Releases publish to PyPI via `.github/workflows/release.yml`, using
PyPI **trusted publishing** (no stored credentials). The workflow
runs on manual dispatch (ships the version in `pyproject.toml`) and
is called by the libleptris release flow (`publish: true`), so every
libleptris release ships the wheel.

## Local development

```bash
python3 -m venv .venv
./.venv/bin/pip install --upgrade build pytest cffi
./.venv/bin/pip install -e .[test,bench]
LEPTRIS_LIB_PATH=/path/to/libleptris.dylib ./.venv/bin/python -m pytest tests/ -q
```

## Security, support and compliance

- [SECURITY.md](SECURITY.md) — how to report a vulnerability (GitHub
  private vulnerability reporting), the CRA-aligned response targets
  (24 h acknowledgement / 72 h triage / 1 month fix for severe or
  memory-safety reports) and the supported-version policy.
- [SUPPORT.md](SUPPORT.md) — support window (at least 5 years per
  release line), patch-only cadence, lockstep engine rides and the
  end-of-life policy.
- **SBOM**: every release attaches a CycloneDX 1.5 `sbom.cdx.json` (the
  package plus the pinned engine version), generated deterministically
  and offline by `.github/scripts/sbom.py` via `.github/workflows/sbom.yml`.
- Engine policy: [SECURITY.md](https://github.com/leptris/leptris/blob/main/SECURITY.md),
  [MEMORY-SAFETY.md](https://github.com/leptris/leptris/blob/main/docs/MEMORY-SAFETY.md)
  and [REPRODUCIBLE-BUILDS.md](https://github.com/leptris/leptris/blob/main/docs/REPRODUCIBLE-BUILDS.md)
  in the engine repository.

