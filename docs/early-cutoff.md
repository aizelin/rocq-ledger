# Early cutoff on the interface digest

`rocq-ledger build` skips the dependents of a module whose rebuild left its *interface digest*
unchanged. This note records what that digest is, why the skip is safe, and where it helps little.
Everything below was measured with Rocq 9.2.0 (`experiments/early_cutoff.py`, output in
`experiments/early_cutoff.out`).

## What Rocq compares

A `.vo` file is a list of named segments with an MD5 each (`lib/objFile.ml`). When a module is
required, the loader compares, for each dependency, the digest it recorded at compile time with the
digest of the `library` segment of the dependency's current `.vo` (`vernac/library.ml`,
`intern_mandatory_library`). A mismatch is the familiar "Compiled library ... makes inconsistent
assumptions over library ..." error.

The table of opaque proofs is a separate segment, **outside** that digest. `Print Assumptions` reads
it on demand, so it is not affected either.

`rocq-ledger digest F.vo` prints exactly this value.

## Why the cutoff is sound

A dependent `B` of `A` is loadable against a new `A.vo` if and only if the digest of `A`'s `library`
segment equals the one `B` recorded. The ledger stores, for every module it builds, the digests of
**all** transitive dependencies at build time, and rebuilds a module as soon as any of them differs
from the current file. So the decision to skip is the loader's own test, evaluated ahead of time:
a module is never skipped when Rocq would refuse to load it. The experiment asserts this
equivalence (loads if and only if digests are equal) on every variant.

A module's own digest also changes when a dependency's digest changes (it records it), which is why
the check must cover the transitive closure and not only direct dependencies.

## What keeps or changes the digest

Edits of `A.v`, with a dependent chain `A <- B <- C`:

| edit | digest of `A.vo` | old `B.vo` loads |
|---|---|---|
| body of a `Qed` proof, nothing declared after it that moves | same | yes |
| comment appended at the end | same | yes |
| `Opaque` added after the lemma | same | yes |
| body of a `Qed` proof, longer, with a declaration after it | different | no |
| comment inserted before the lemma | different | no |
| lemma statement | different | no |
| `Qed` to `Defined` or `Admitted` | different | no |
| new definition or axiom | different | no |
| body of a transparent `Definition` | different | no |

Absolute source offsets are part of the `library` segment, so an edit that shifts the position of a
later declaration changes the digest even if the proof is irrelevant to it. In practice the cutoff
pays off for proof-body edits in the **last** declaration of a file, or edits that keep the length
of the text. Files edited in the middle still rebuild all their dependents.

## Limits

- `.vos` and `.vok` (quick and "check only" modes) are not handled.
- The ledger trusts the registry `.rocq-ledger.json`. Delete it to force a full rebuild.
- Final validation of a result should still be a build from a clean tree without any cache
  (and `rocqchk` if the project uses it): the cutoff is an accelerator, not a certificate.
