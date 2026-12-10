# Copyright 2026 The rocq-ledger Authors
# SPDX-License-Identifier: Apache-2.0
"""End-to-end check against a real `rocq` binary (skipped when none is on PATH).

Chain A <- B <- C: an edit that keeps A's interface digest spares B and C; a changed
statement rebuilds them; a broken B fails and C is skipped."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "..", "rocq_ledger.py")


def build(d):
    p = subprocess.run([sys.executable, LEDGER, "build", d], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


@unittest.skipUnless(shutil.which("rocq"), "rocq not on PATH")
class RealRocq(unittest.TestCase):
    def test_chain(self):
        with tempfile.TemporaryDirectory() as d:
            def put(name, text, mode="w"):
                with open(os.path.join(d, name), mode, encoding="utf8", newline="\n") as f:
                    f.write(text)
            put("A.v", "Definition a := 1.\nLemma la : a = 1. Proof. reflexivity. Qed.\n")
            put("B.v", "Require Import A.\nDefinition b := a + 1.\n")
            put("C.v", "Require Import B.\nDefinition c := b + 1.\n")
            rc, out = build(d)
            self.assertEqual(rc, 0, out)
            self.assertIn("built 3", out)
            rc, out = build(d)
            self.assertIn("built 0, up to date 3", out)
            put("A.v", "(* end *)\n", "a")                     # interface digest unchanged
            rc, out = build(d)
            self.assertIn("built 1, up to date 2", out)
            self.assertIn("dependents spared): 1 [A]", out)
            with open(os.path.join(d, "A.v"), encoding="utf8") as f:
                src = f.read()
            put("A.v", src.replace("a = 1", "1 = a"))           # statement changed
            rc, out = build(d)
            self.assertIn("built 3", out)
            put("B.v", "Definition z := nope.\n", "a")          # B broken
            rc, out = build(d)
            self.assertEqual(rc, 1, out)
            self.assertIn("FAIL   B", out)
            self.assertIn("SKIP   C", out)


if __name__ == "__main__":
    unittest.main()
