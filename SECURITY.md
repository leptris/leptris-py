# Security Policy

leptris-py is a Python binding for the libleptris engine: it parses
untrusted documents through a cffi ABI-mode wrapper, a required C
accelerator and the compiled C engine bundled into every wheel. Memory
safety and predictable resource behavior on hostile input are part of the
product, not an afterthought.

## Supported versions

The package follows the lockstep runtime rule — the version is
`{engine-semver}.{binding-patch}` — and pins the engine in
`leptris-runtime.toml` (`engine_version`, mirrored by
`libleptris-version.txt`). Security fixes land on the latest release of
the current `1.x` line and ship in the next patch release; a fix is
delivered only when the release carrying the fixed engine is published.

| Version | Supported |
|---|---|
| latest `1.x` release (e.g. the newest `1.10.z.w`) | yes |
| any earlier release/tag | no (upgrade to the latest patch) |

The support window and the patch cadence are documented in
[SUPPORT.md](SUPPORT.md): each release line receives security updates for
at least 5 years from its release date while it is the current line. The
supported-version policy is shared with the
[engine](https://github.com/leptris/leptris/blob/main/SECURITY.md) and the
lockstep bindings (`leptris-ruby`, `leptris-ts`, `leptris-rs`), which pin
the engine by version.

## Reporting a vulnerability

**Do not open a public issue for a security report.**

Use GitHub's private vulnerability reporting on this repository:
**Security → Advisories → Report a vulnerability** (direct link:
<https://github.com/leptris/leptris-py/security/advisories/new>).

Please include, when available:

- the package version (`leptris.__version__`), the pinned engine version
  (`leptris-runtime.toml` `engine_version` / `libleptris-version.txt`)
  and the wheel/sdist flavour (CPython version, ABI3 vs free-threaded,
  platform tag),
- the input document/expression that triggers the problem,
- the build configuration (sanitizer output, compiler, whether the
  engine came from the bundled wheel or a local `LEPTRIS_LIB_PATH`, and
  the C accelerator state),
- the observed impact (crash, out-of-bounds access, infinite loop,
  excessive memory, code execution, information disclosure).

Most defects live in the shared C engine: if the report affects the
engine's parsing/query semantics it belongs there first (see the
[engine security policy](https://github.com/leptris/leptris/blob/main/SECURITY.md)).
Include both versions either way — the engine fix rides to this package
through the lockstep patch release.

## What to expect

These targets align with the EU Cyber Resilience Act reporting timelines
(Reg. (EU) 2024/2847, Art. 14: 24-hour early warning, 72-hour
notification, 1-month final report) for the cases where they apply:

| Situation | Target |
|---|---|
| Report of an **actively exploited** vulnerability, or a severe memory-safety issue | **acknowledge within 24 hours** |
| Same — initial triage, severity assessment and mitigation advice | **within 72 hours** |
| Same — fixed patch release and published advisory | **within 1 month** of confirmation |
| Any other report | acknowledgment within 5 business days |

- **Triage and reproduction** in the private advisory thread. We may
  ask for the exact input, Python/platform details and a minimized
  reproducer.
- **Fix and coordinated disclosure.** The fix lands on a private or
  public branch as circumstances require, is released through the normal
  release workflow (PyPI Trusted Publishing + GitHub release), and the
  advisory is published with credit (unless you prefer to remain
  anonymous). Engine fixes ride through the lockstep patch release.
- **CVE assignment** is requested through the GitHub advisory when the
  issue warrants one.

Please give us a reasonable window to ship a patch before public
disclosure. We will keep you informed of the timeline in the advisory
thread.

See also: [SUPPORT.md](SUPPORT.md) (support window and patch cadence),
the engine's [memory-safety statement](https://github.com/leptris/leptris/blob/main/docs/MEMORY-SAFETY.md)
and [reproducible-builds / SBOM procedure](https://github.com/leptris/leptris/blob/main/docs/REPRODUCIBLE-BUILDS.md).

## In scope

- The Python package (`leptris/`), the required C accelerator
  (`leptris/_leptrisaccel.c`), cffi ABI-mode wrappers and memory
  ownership of returned buffers/handles.
- Wheel/sdist build scripts (`scripts/`), the bundled engine (compiled
  into each wheel from the pinned release tarball) and its Python-side
  runtime smoke tests.
- Behavior on untrusted input reachable through the public Python API
  (unbounded recursion, allocation amplification, algorithmic
  complexity) when it is not caused by an explicitly disabled limit.
- The engine's C surface is covered by this policy too, because the
  wheels ship it; see the [engine security policy](https://github.com/leptris/leptris/blob/main/SECURITY.md).

## Out of scope

- Vulnerabilities in third-party Python dependencies (e.g. `cffi`),
  unless the binding's handling of their output is unsafe.
- Builds with sanitizers or assertions disabled by the reporter.
- Reports that require a modified package or a modified engine binary.
- Denial of service by simply feeding a very large document when the
  configured limits are explicitly disabled by the caller.

## Hardening in the repository

- **Lockstep engine pin**: `leptris-runtime.toml` is the single source
  of truth for the engine tag and package version; every wheel cell and
  sdist build derives the engine from it.
- **ABI3 / free-threaded wheels**: the published matrix includes the
  abi3 wheels and the cp314t free-threaded wheels, each with a
  pre-publish runtime smoke.
- **Sanitizers and fuzzing in the engine**: AddressSanitizer/leak checks,
  TSan, and nightly libFuzzer runs live in the
  [engine CI](https://github.com/leptris/leptris) on the shared C code.
- **Conformance suites** (W3C XPath, libxslt, WHATWG html5lib, XSD, DTD)
  run on every engine change, so hardening fixes cannot regress silently.

## Recognition

We are happy to credit reporters in the published advisory and in the
release notes. Thank you for helping keep document parsing safe.
