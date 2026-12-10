# Copyright 2026 The rocq-ledger Authors
# SPDX-License-Identifier: Apache-2.0
"""Stand-in for `rocq`: `fake_rocq.py c [flags] F.v` writes a synthetic F.vo.

The 'interface' of a module is its non-indented lines (indented lines are proof bodies);
the .vo records the interface digest plus the digests of the .vo files of the modules it requires.
"""
import hashlib
import os
import re
import struct
import sys


def make_vo(path, iface_bytes, deps_bytes):
    segs = [("library", iface_bytes + deps_bytes), ("opaques", b"proofs")]
    body, table, pos = b"", [], 16
    for name, data in segs:
        table.append((name, pos + len(body), len(data), hashlib.md5(data).digest()))
        body += data
    spos = 16 + len(body)
    out = struct.pack(">iiq", 0x436F7121, 1, spos) + body + struct.pack(">i", len(table))
    for name, p, ln, md in table:
        out += struct.pack(">i", len(name)) + name.encode() + struct.pack(">qq", p, ln) + md
    with open(path, "wb") as f:
        f.write(out)


def main():
    if sys.argv[1:2] == ["--version"]:
        print("The Rocq Prover, version 9.2.0 (fake)")
        return 0
    args = sys.argv[2:]
    if "FAIL" in open(args[-1], encoding="utf8").read():
        print("Error: synthetic failure")
        return 1
    v = args[-1]
    text = open(v, encoding="utf8").read()
    iface = "\n".join(l for l in text.splitlines() if l and not l.startswith(" ")).encode()
    deps = b""
    for m in re.finditer(r"Require Import ([A-Za-z0-9_ ]+)\.", text):
        for d in m.group(1).split():
            dv = os.path.join(os.path.dirname(os.path.abspath(v)), d + ".vo")
            if not os.path.exists(dv):
                print("Error: cannot find %s" % d)
                return 1
            deps += hashlib.md5(open(dv, "rb").read()).digest()
    make_vo(v[:-2] + ".vo", iface, b"")
    return 0


sys.exit(main())
