<div align="center">

# rocq-ledger

[Français](README.fr.md) · **English**

**Rebuild only what a Rocq edit really touches.**<br/>
Stale `.vo` files, build costs, load paths, and incremental builds with early cutoff.

[![CI](https://github.com/aizelin/rocq-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/aizelin/rocq-ledger/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/aizelin/rocq-ledger?color=283272)](https://github.com/aizelin/rocq-ledger/releases)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-283272)](pyproject.toml)
![Python dependencies: none](https://img.shields.io/badge/python%20dependencies-none-2e7d32)

[At a glance](#at-a-glance) · [Installation](#installation) · [Quick start](#quick-start) · [Commands](#commands) · [Tests](#tests) · [Contributing](#contributing)

</div>

---

## At a glance

`rocq-ledger` does the bookkeeping of [Rocq](https://rocq-prover.org) (Coq) builds. It never produces proofs: it decides
what needs rebuilding and tells you what a build cost.

| Command | What it gives |
|---|---|
| `fresh` | which `.vo` files are stale or inconsistent with their sources and dependencies |
| `cost` | build duration per module, dependents, critical path, and the mean cost of one edit |
| `build` | an incremental build that skips the dependents of a module whose interface did not change (early cutoff) |
| `env` | `-Q` flags, a `_CoqProject` or a shell variable from one TOML file with profiles |

<p align="center">
  <img alt="After an edit of A.v, rocq-ledger rebuilds A and compares its interface digest: if unchanged, the modules that depend on it are spared, otherwise they are rebuilt; this is tested, not proved" src="docs/img/how-it-works.en.svg" width="640">
</p>

Not every proof edit keeps the digest: an edit that shifts the position of a later declaration changes it. See
[docs/early-cutoff.md](docs/early-cutoff.md).

## Requirements

- Python 3.9 or later; the `env` command needs Python 3.11 or later (`tomllib`).
- Rocq (the `rocq` command; tested with Rocq 9.2) for `c` and `build`. `fresh`, `cost`, `env` and `digest` read
  files only.

## Installation

```sh
pipx install git+https://github.com/aizelin/rocq-ledger@v0.1.0
# or, in a virtual environment:
python -m pip install git+https://github.com/aizelin/rocq-ledger@v0.1.0
```

This installs the `rocq-ledger` command. The tool is also usable without installation:
`python3 -I rocq_ledger.py ...`.

## Quick start

A chain `A <- B <- C`, built once, then an edit of a proof body in `A`:

```console
$ rocq-ledger build demo
BUILD A  [no .vo]
BUILD B  [no .vo]
BUILD C  [no .vo]
built 3, up to date 0, failed 0; interface unchanged after rebuild (dependents spared): 0

$ sed -i 's/Proof. reflexivity. Qed./Proof. unfold a. reflexivity. Qed./' demo/A.v
$ rocq-ledger fresh demo
demo: 3 .v, 3 .vo  (checked by registry: 3)
  inconsistent (would fail to load): 0
  source changed since build: 1
    A  (source hash differs from the one recorded at build time)
  outdated through a dependency: 2
    B  <- A
    C  <- A
  no .vo yet: 0   .vo without .v: 0

$ rocq-ledger build demo
BUILD A  [source changed]
built 1, up to date 2, failed 0; interface unchanged after rebuild (dependents spared): 1 [A]
```

`A` was rebuilt; its interface digest did not change, so `B` and `C` were kept as they are. `rocq-ledger cost demo`
then reports the critical path and the modules whose rebuilds cost the most over all possible edits.

## Commands

| Command | Purpose |
|---|---|
| `fresh DIR` | list `.vo` files that are stale or inconsistent with their sources and dependencies (registry hashes; file dates as a fallback) |
| `cost DIR` | build duration per module (logs, `-time-file` output or registry), dependents, critical path, mean cost of one edit |
| `env PROFILE` | emit `-Q` flags, a `_CoqProject` or a shell variable from one TOML file with profiles, `extends` and `${vars}` |
| `c FLAGS... F.v` | run `rocq c` on one file and record the result in the registry |
| `build DIR` | incremental build with early cutoff on the interface digest (`--rocq` accepts a wrapper; `--flags`, `--only`, `-n`, `--time`) |
| `digest F.vo` | print the interface digest of a `.vo` |

`rocq-ledger COMMAND --help` lists the options of each command. Modules are keyed by their path relative to `DIR`
(`--recursive` scans sub-directories). Dependencies come from `Require` and `From ... Require` commands, with
comments and strings removed.

Exit status: **0** success; **1** stale modules found (`fresh`), a module failed (`build`), or the status of `rocq`
(`c`); **2** usage or input error.

### The registry

The registry `.rocq-ledger.json` lives in the project directory and stores, per module, the SHA-256 of the source,
the flags, the Rocq version, the digests of every transitive dependency and the build duration. Without a registry,
`fresh` falls back to file dates.

### Early cutoff

See [docs/early-cutoff.md](docs/early-cutoff.md): which edits keep the interface digest, why skipping the
dependents is safe, and its limits. The measurements behind it can be re-run with
`experiments/early_cutoff.py`.

### Environment file

```toml
[vars]
root = "~/work"

[profile.base]
paths = [{ dir = "${root}/lib", logical = "Lib" }]
args  = ["-w", "-notation-overridden"]

[profile.proofs]
extends = "base"
paths = [{ dir = ".", logical = "" }]
```

`rocq-ledger env proofs -c rocq-paths.toml` prints `-Q ... -Q ... -w ...`; `-f coqproject` and `-f sh` give the
other formats; `-D root=/other` overrides a variable.

## Tests

```sh
python -I tests/test_ledger.py
```

These tests use a fake `rocq` that writes synthetic `.vo` files in the documented layout; they need no Rocq.
`tests/test_real_rocq.py` runs the same `build` scenario against a real `rocq` when one is on `PATH`.
Continuous integration runs both, the second in the `rocq/rocq-prover:9.2` container.

## See also

[rocq-buildspeed](https://github.com/aizelin/rocq-buildspeed) shows where the time of a build goes, and
[qed-bisect](https://github.com/aizelin/qed-bisect) finds the proof step behind a slow `Qed`.

## Contributing

Bug reports, test cases and patches are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately, as described in [SECURITY.md](SECURITY.md).

## Citation

If you use this tool in academic work, please cite it with the metadata in [CITATION.cff](CITATION.cff).

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE).
