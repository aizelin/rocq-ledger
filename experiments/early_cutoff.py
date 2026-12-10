#!/usr/bin/env python3
# Copyright 2026 The rocq-ledger Authors
# SPDX-License-Identifier: Apache-2.0
"""Experiment for docs/early-cutoff.md: which edits of A.v keep A's interface digest, and does an
old B.vo still load against the new A.vo?  Needs `rocq` on PATH (wrap with ROCQ_WRAP if desired).
Usage: python3 -I early_cutoff.py /path/to/rocq_ledger.py"""
import importlib.util, os, shutil, subprocess, sys, tempfile
spec = importlib.util.spec_from_file_location("rl", sys.argv[1]); rl = importlib.util.module_from_spec(spec); spec.loader.exec_module(rl)
WRAP = os.environ.get("ROCQ_WRAP", "").split()
def rc(w, *a):
    return subprocess.run(WRAP + ["rocq", "c", "-Q", ".", "T", *a], cwd=w, capture_output=True, text=True)
TAIL = "Definition z := 3.\n"
PRE = "Definition d := 1.\nDefinition e : nat := 2.\n"
# every variant changes only the LAST sentence, so source positions of earlier sentences stay equal
BASE_LAST = "Lemma l : d = 1. Proof. reflexivity. Qed.\n"
VARIANTS = [
  ("Qed body (same line, longer)",            "Lemma l : d = 1. Proof. unfold d; reflexivity. Qed.\n"),
  ("Qed body (same length, other tactic)",    "Lemma l : d = 1. Proof. trivial.     Qed.\n"),
  ("Qed body over several lines",             "Lemma l : d = 1.\nProof.\n  reflexivity.\nQed.\n"),
  ("statement of the lemma",                  "Lemma l : d = 1 /\\ True. Proof. split; [reflexivity|exact I]. Qed.\n"),
  ("Qed -> Defined (body becomes visible)",   "Lemma l : d = 1. Proof. reflexivity. Defined.\n"),
  ("Qed -> Admitted",                         "Lemma l : d = 1. Proof. Admitted.\n"),
  ("Opaque added after the lemma",            BASE_LAST + "Opaque d.\n"),
  ("new unrelated definition after",          BASE_LAST + "Definition z := 3.\n"),
  ("new axiom after",                         BASE_LAST + "Axiom ax : False.\n"),
  ("comment appended at the end",             BASE_LAST + "(* note *)\n"),
  ("comment inserted BEFORE the lemma",       "(* note *)\n" + BASE_LAST),
  ("transparent body (Definition e)",         None),
  ("Qed body longer, a declaration FOLLOWS",  "Lemma l : d = 1. Proof. unfold d; reflexivity. Qed.\n" + TAIL),
  ("Qed body, same length, a declaration FOLLOWS", "Lemma l : d = 1. Proof. trivial.     Qed.\n" + TAIL),
]
B = "Require Import T.A.\nLemma m : d = 1. Proof. exact l. Qed.\nLemma n : e = 2. Proof. reflexivity. Qed.\n"
Bdef = "Require Import T.A.\nLemma n : e = 2. Proof. vm_compute. reflexivity. Qed.\nLemma m : d = 1. Proof. exact l. Qed.\n"
C = "Require Import T.A T.B.\nCheck m.\nCheck l.\n"
def put(w, name, text): open(os.path.join(w, name), "w").write(text)
print("%-42s %-9s %-10s %s" % ("edit of A.v", "digest", "A.vo", "old B.vo + new A.vo loads in C"))
for name, last in VARIANTS:
    w = tempfile.mkdtemp()
    if last is None:   # change a transparent definition's body, keep everything else
        base_pre, new_pre = PRE, "Definition d := 1.\nDefinition e : nat := 1 + 1.\n"
        put(w, "A.v", base_pre + BASE_LAST); put(w, "B.v", B); put(w, "C.v", C)
    else:
        put(w, "A.v", PRE + BASE_LAST + (TAIL if "FOLLOWS" in name else "")); put(w, "B.v", B); put(w, "C.v", C)
    assert rc(w, "A.v").returncode == 0 and rc(w, "B.v").returncode == 0
    d0 = rl.vo_digest(os.path.join(w, "A.vo")); shutil.copy(os.path.join(w, "A.vo"), os.path.join(w, "A0.vo"))
    put(w, "A.v", (new_pre + BASE_LAST) if last is None else (PRE + last))
    r = rc(w, "A.v")
    if r.returncode:
        print("%-42s (A.v does not compile)" % name); continue
    d1 = rl.vo_digest(os.path.join(w, "A.vo"))
    same_file = open(os.path.join(w, "A.vo"), "rb").read() == open(os.path.join(w, "A0.vo"), "rb").read()
    r = rc(w, "C.v")
    ok = r.returncode == 0
    why = "" if ok else (" (inconsistent assumptions)" if "inconsistent assumptions" in r.stderr + r.stdout else " (other error)")
    print("%-42s %-9s %-10s %s%s" % (name, "same" if d0 == d1 else "DIFFERENT", "identical" if same_file else "differs", "yes" if ok else "NO", why))
    # soundness cross-check: loads  <=>  digest equal
    assert ok == (d0 == d1), "digest/loading mismatch for " + name
    shutil.rmtree(w)
# chain A <- B <- C <- D : does B's digest change when only A's interface changes?
w = tempfile.mkdtemp()
put(w, "A.v", "Definition d := 1.\nLemma l : d = 1. Proof. reflexivity. Qed.\n")
put(w, "B.v", "Require Import T.A.\nDefinition b := 2.\n")
put(w, "C.v", "Require Import T.B.\nDefinition c := b.\n")
put(w, "D.v", "Require Import T.A T.C.\nCheck l.\nCheck c.\n")
for f in "ABC": assert rc(w, f + ".v").returncode == 0
dB0 = rl.vo_digest(os.path.join(w, "B.vo")); dC0 = rl.vo_digest(os.path.join(w, "C.vo"))
put(w, "A.v", "Definition d := 1.\nDefinition extra := 5.\nLemma l : d = 1. Proof. reflexivity. Qed.\n")
assert rc(w, "A.v").returncode == 0
print("chain: A changed (new definition); B untouched, B.vo digest not recomputed.")
print("  old B.vo + new A.vo ->", "loads" if rc(w, "D.v").returncode == 0 else "inconsistent")
assert rc(w, "B.v").returncode == 0
print("  B rebuilt: digest", "unchanged" if rl.vo_digest(os.path.join(w, "B.vo")) == dB0 else "CHANGED", "(so B's digest reflects A's interface)")
