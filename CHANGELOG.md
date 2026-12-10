# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-10

First public release.

### Added

- `fresh`: stale or inconsistent `.vo` files, from registry hashes with file dates as a fallback.
- `cost`: build duration per module, dependents, critical path and mean cost of one edit.
- `env`: `-Q` flags, `_CoqProject` or a shell variable from one TOML file with profiles, `extends` and `${vars}` (Python 3.11+).
- `c` and `build`: compile and record in the registry; incremental build with early cutoff on the interface digest of `.vo` files.
- `digest`: interface digest of a `.vo` file.
- Packaging (`pyproject.toml`, `rocq-ledger` console command, `--version`), continuous integration, contribution guide,
  code of conduct, security policy and citation metadata.

[Unreleased]: https://github.com/aizelin/rocq-ledger/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/aizelin/rocq-ledger/releases/tag/v0.1.0
