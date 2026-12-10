# rocq-ledger

Bookkeeping for [Rocq](https://rocq-prover.org) (Coq) builds. One file, Python 3 standard library only
(`env` needs 3.11+ for `tomllib`). It never produces proofs: it only decides what needs rebuilding and
tells you what a build cost.

```
python3 -I rocq_ledger.py <command> ...
```

| command | purpose |
|---|---|
| `fresh DIR` | list `.vo` files that are stale or inconsistent with their sources and dependencies (registry hashes; file dates as a fallback) |
| `cost DIR` | build duration per module (logs, `-time-file` output or registry), dependents, critical path, mean cost of one edit |
| `env PROFILE` | emit `-Q` flags, a `_CoqProject` or a shell variable from one TOML file with profiles, `extends` and `${vars}` |
| `c FLAGS... F.v` | run `rocq c` on one file and record the result in the registry |
| `build DIR` | incremental build with early cutoff on the interface digest (`--rocq` accepts a wrapper, `--only`, `-n`, `--time`) |
| `digest F.vo` | print the interface digest of a `.vo` |

The registry `.rocq-ledger.json` lives in the project directory and stores, per module, the SHA-256 of
the source, the flags, the Rocq version, the digests of every transitive dependency and the duration.

Modules are keyed by their path relative to `DIR` (`--recursive` scans sub-directories).
Dependencies come from `Require` / `From ... Require` commands, with comments and strings removed.

## Early cutoff

See [docs/early-cutoff.md](docs/early-cutoff.md): which edits keep the digest, why skipping dependents
is safe, and its limits.

## Environment file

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

`rocq-ledger env proofs -c rocq-paths.toml` prints `-Q ... -Q ... -w ...`; `-f coqproject` and `-f sh` give
the other formats; `-D root=/other` overrides a variable.

## Tests

```
python3 -I tests/test_ledger.py
```

The tests use a fake `rocq` that writes synthetic `.vo` files in the documented layout; they need no Rocq.
`tests/test_real_rocq.py` runs the same `build` scenario against a real `rocq` when one is on `PATH`
(checked with Rocq 9.2).

## Licence

MIT, see [LICENSE](LICENSE).
