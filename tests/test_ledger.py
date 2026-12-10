# Copyright 2026 The rocq-ledger Authors
# SPDX-License-Identifier: Apache-2.0
import contextlib
import importlib.util
import io
import os
import shlex
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rocq_ledger", os.path.join(HERE, "..", "rocq_ledger.py"))
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)
FAKE = "%s %s" % (shlex.quote(sys.executable), shlex.quote(os.path.join(HERE, "fake_rocq.py")))


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            rc = rl.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 2
    return rc or 0, out.getvalue()


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.write("A", "Definition a := 1.\nLemma la : a = 1.\n  Proof. reflexivity. Qed.\n")
        self.write("B", "Require Import A.\nDefinition b := a.\n")
        self.write("C", "Require Import A B.\nDefinition c := b.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, m, text):
        with open(os.path.join(self.d, m + ".v"), "w", encoding="utf8", newline="\n") as f:
            f.write(text)

    def build(self, *extra):
        return run("build", self.d, "--rocq", FAKE, *extra)


class Deps(unittest.TestCase):
    def test_require_forms(self):
        t = ("(* Require Import Hidden. *)\nFrom Coq Require Import List.\n"
             "Require Import a.b c.\nRequire Export X Y.\nRequire Z.\nDefinition d := 1.\n")
        self.assertEqual(rl.required_names(t), ["Coq.List", "a.b", "c", "X", "Y", "Z"])

    def test_dotted_names_do_not_swallow_following_lines(self):
        t = "Require Import p.Q r.S T.\nRequire Import U.\n"
        self.assertEqual(rl.required_names(t), ["p.Q", "r.S", "T", "U"])

    def test_nested_comments_and_strings(self):
        t = '(* a (* Require Import N. *) "*)" Require Import M. *)\nRequire Import K.\n'
        self.assertEqual(rl.required_names(t), ["K"])


class Env(unittest.TestCase):
    CFG = {
        "vars": {"root": "/r", "lib": "${root}/lib"},
        "profile": {
            "base": {"paths": [{"dir": "${lib}", "logical": "Lib"}], "args": ["-w", "-foo"]},
            "top": {"extends": "base", "paths": [{"dir": "/x y", "logical": ""}]},
        },
    }

    def test_extends_and_vars(self):
        qs, args = rl.resolve_profile(self.CFG, "top")
        self.assertEqual(qs, [("/r/lib", "Lib"), ("/x y", "")])
        self.assertEqual(args, ["-w", "-foo"])
        self.assertEqual(rl.render_env(qs, args, "flags"), "-Q /r/lib Lib -Q '/x y' '' -w -foo")

    def test_override_and_coqproject(self):
        qs, args = rl.resolve_profile(self.CFG, "top", {"root": "/z"})
        self.assertEqual(rl.render_env(qs, args, "coqproject").splitlines()[0], "-Q /z/lib Lib")

    def test_unknown_profile(self):
        with self.assertRaises(KeyError):
            rl.resolve_profile(self.CFG, "nope")


class Build(Project):
    def test_first_build_then_nothing(self):
        rc, out = self.build()
        self.assertEqual(rc, 0, out)
        self.assertIn("built 3", out)
        rc, out = self.build()
        self.assertIn("built 0, up to date 3", out)

    def test_digest_matches_library_segment(self):
        self.build()
        d = run("digest", os.path.join(self.d, "A.vo"))[1].strip()
        self.assertEqual(d, rl.vo_digest(os.path.join(self.d, "A.vo")))

    def test_proof_body_change_cuts_off(self):
        self.build()
        self.write("A", "Definition a := 1.\nLemma la : a = 1.\n  Proof. auto. Qed.\n")
        rc, out = self.build()
        self.assertIn("built 1", out)
        self.assertIn("interface unchanged after rebuild (dependents spared): 1", out)

    def test_statement_change_rebuilds_dependents(self):
        self.build()
        self.write("A", "Definition a := 2.\nLemma la : a = 2.\n  Proof. reflexivity. Qed.\n")
        rc, out = self.build()
        self.assertIn("built 3", out)

    def test_dry_run_writes_nothing(self):
        rc, out = self.build("-n")
        self.assertIn("WOULD A", out)
        self.assertFalse(os.path.exists(os.path.join(self.d, "A.vo")))

    def test_failure_skips_dependents(self):
        self.write("A", "Definition a := 1. FAIL\n")
        rc, out = self.build()
        self.assertEqual(rc, 1)
        self.assertIn("FAIL   A", out)
        self.assertIn("SKIP   B", out)

    def test_only_builds_closure(self):
        rc, out = self.build("--only", "B")
        self.assertIn("built 2", out)
        self.assertFalse(os.path.exists(os.path.join(self.d, "C.vo")))


class FreshCost(Project):
    def test_fresh_detects_stale_after_edit(self):
        self.build()
        rc, out = run("fresh", self.d)
        self.assertEqual(rc, 0, out)
        self.write("A", "Definition a := 3.\n")
        rc, out = run("fresh", self.d)
        self.assertIn("A", out)

    def test_cost_counts_dependents(self):
        self.build("--time")
        rc, out = run("cost", self.d, "--source", "registry")
        self.assertEqual(rc, 0, out)
        self.assertIn("critical path", out)



class CommandLine(unittest.TestCase):
    def test_version(self):
        rc, out = run("--version")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"^rocq-ledger \d+\.\d+\.\d+")

    def test_missing_directory_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            for cmd in ("fresh", "cost", "build"):
                with self.subTest(cmd=cmd):
                    self.assertEqual(run(cmd, os.path.join(d, "none"))[0], 2)

    def test_unreadable_vo_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run("digest", os.path.join(d, "none.vo"))[0], 2)


if __name__ == "__main__":
    unittest.main()
