# Support Policy

This document describes how long leptris-py releases are supported,
how security fixes are delivered, and where to get help. It applies to
the `leptris` PyPI package, its Python API, and the bundled engine it
pins. The engine (`libleptris`) and the other lockstep bindings —
`leptris-ruby`, `leptris-ts`, `leptris-rs` — follow the same policy.

## Supported versions

The package version is `{engine-semver}.{binding-patch}` (for example
`1.10.32.0` pins engine `1.10.32`, declared in `leptris-runtime.toml`
`engine_version` and mirrored by `libleptris-version.txt`).

| Line / release | Status | Security updates |
|---|---|---|
| `1.x` — latest patch (e.g. the newest `1.10.z.w`) | **Current** | until at least **5 years** from the release date of the first release of the line, while it remains the current line |
| older patches of `1.x` | Superseded | no — upgrade to the latest patch |
| anything older than the current line | End of life | no — upgrade to the current line |

The line is **patch-only**: fixes ship as patch releases (`X.Y.Z.W →
X.Y.Z.W+1` or the next engine patch ride), there are no scheduled minor
or major churn releases, and security fixes are never held for a feature
release. Releases are listed in [CHANGELOG.md](CHANGELOG.md) and at
https://github.com/leptris/leptris-py/releases.

### Support window and security updates

- **Support period: at least 5 years** from the date each release line
  is first released (EU Cyber Resilience Act, Reg. (EU) 2024/2847,
  support-period expectation), and we intend to provide security
  updates for **up to 10 years where feasible**.
- **Security fixes** land on the latest patch of the current line and
  are released through the normal release workflow (see
  [SECURITY.md](SECURITY.md) for the vulnerability-reporting process and
  response targets).
- Because the wheels bundle the pinned engine, a fix is delivered when
  the release that carries the fixed engine is published — the lockstep
  rule shared by all leptris bindings.
- **End-of-life notice:** a release line is marked end-of-life in this
  file and in CHANGELOG.md when it stops receiving security updates; we
  aim to give at least one release cycle of notice before that.

## Release contents

Every release ships:

- wheels and sdist on PyPI (abi3 wheels + cp314t free-threaded wheels
  for the declared platform matrix, built by the shared
  `python-wheel-release` workflow from `leptris-runtime.toml`),
- a GitHub release with the wheel + sdist assets and generated notes,
- `CHANGELOG.md` notes for the line,
- `sbom.cdx.json` — the CycloneDX 1.5 software bill of materials
  (the package + the pinned engine version), generated deterministically
  and offline by `.github/scripts/sbom.py` via `.github/workflows/sbom.yml`.

The engine version pinned by each release is visible in
`leptris-runtime.toml` (`engine_version`) and `libleptris-version.txt`;
the engine's release notes and `build-manifest.json` live at
https://github.com/leptris/leptris/releases.

## Getting help

- **Bug reports and feature requests:** open an issue at
  https://github.com/leptris/leptris-py/issues (include package version,
  Python version, platform/wheel tag and a minimal reproducer).
- **Security vulnerabilities:** do **not** open a public issue — use
  GitHub private vulnerability reporting, as described in
  [SECURITY.md](SECURITY.md).
- **Engine behavior/questions:** the shared engine repository is
  https://github.com/leptris/leptris; include both the package version
  and the engine version it pins.

## Scope of support

Support covers the documented public Python API, the published wheels
and sdist, and the build scripts in this repository. Out of scope:
private or patched engine binaries, builds with sanitizers or assertions
disabled, and third-party Python dependencies (unless the binding's
handling of their output is unsafe — see [SECURITY.md](SECURITY.md)).

## Related documents

- [SECURITY.md](SECURITY.md) — reporting, response targets, hardening.
- [Engine SUPPORT.md](https://github.com/leptris/leptris/blob/main/SUPPORT.md) —
  engine support window and release contents.
- [Engine memory-safety statement](https://github.com/leptris/leptris/blob/main/docs/MEMORY-SAFETY.md).
