#!/usr/bin/env python3
# Copyright 2026 The rocq-ledger Authors
# SPDX-License-Identifier: Apache-2.0
"""rocq-ledger: bookkeeping for Rocq (Coq) builds, standard library only.

Subcommands:
  fresh DIR     list stale / inconsistent .vo files (registry + hashes, dates as fallback)
  cost DIR      build durations, dependents, critical path, mean cost of one edit
  env PROFILE   emit -Q flags / _CoqProject from a single TOML source
  c ...         run `rocq c` on one file and record it in the registry
  build DIR     incremental build with early cutoff on the interface digest
  digest FILE   print the interface digest of a .vo

Run it as:  python3 -I rocq_ledger.py <command> ...
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import statistics
import struct
import subprocess
import sys
import time

__version__ = "0.1.0"

REGISTRY = ".rocq-ledger.json"
REGISTRY_VERSION = 1


# --------------------------------------------------------------------------- .vo digest

def vo_segments(path):
    """Return {segment name: (pos, length, md5 hex)} read from the .vo summary.

    Layout (Rocq 9.x, lib/objFile.ml): int32 magic, int32 version, int64 summary position;
    summary = int32 count, then per segment: int32 name length, name, int64 pos, int64 length, 16-byte MD5.
    """
    with open(path, "rb") as f:
        head = f.read(16)
        if len(head) < 16:
            raise ValueError("%s: too short for a .vo" % path)
        magic, _version, spos = struct.unpack(">iiq", head)
        if magic != 0x436F7121:
            raise ValueError("%s: not a Rocq object file" % path)
        f.seek(spos)
        (n,) = struct.unpack(">i", f.read(4))
        segs = {}
        for _ in range(n):
            (nl,) = struct.unpack(">i", f.read(4))
            name = f.read(nl).decode("ascii")
            pos, ln = struct.unpack(">qq", f.read(16))
            segs[name] = (pos, ln, f.read(16).hex())
        return segs


def vo_digest(path):
    """Interface digest of a .vo: the MD5 of its `library` segment.

    This is exactly the value Rocq compares when it reports "inconsistent assumptions"
    (vernac/library.ml, intern_mandatory_library); the opaque proof table is not part of it.
    Returns None if the file is missing or unreadable.
    """
    try:
        return vo_segments(path)["library"][2]
    except (OSError, ValueError, KeyError, struct.error):
        return None


def sha256_file(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


# --------------------------------------------------------------------------- source scan

def strip_comments(text):
    """Remove (possibly nested) Rocq comments; string literals are respected."""
    out = []
    i, n, depth = 0, len(text), 0
    while i < n:
        two = text[i:i + 2]
        if two == "(*":
            depth += 1
            i += 2
        elif two == "*)" and depth:
            depth -= 1
            i += 2
        elif depth:
            if text[i] == '"':           # strings inside comments may hide delimiters
                j = text.find('"', i + 1)
                i = n if j < 0 else j + 1
            else:
                i += 1
        elif text[i] == '"':
            j = i + 1
            while j < n:
                if text[j] == '"':
                    if text[j + 1:j + 2] == '"':
                        j += 2
                        continue
                    break
                j += 1
            out.append(" ")
            i = j + 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


_NAME = r"[A-Za-z0-9_'@]+(?:\.[A-Za-z0-9_'@]+)*"
_REQ = re.compile(
    r"(?:\bFrom\s+(" + _NAME + r")\s+)?\bRequire\s+(?:(?:Import|Export)\s+)?((?:" + _NAME + r"\s+)*" + _NAME + r")\s*\.(?=\s|$)")


def required_names(text):
    """Dotted library names mentioned by Require / From..Require commands."""
    names = []
    for m in _REQ.finditer(strip_comments(text)):
        for tok in m.group(2).split():
            names.append((m.group(1) + "." + tok) if m.group(1) else tok)
    return names


def scan_modules(root, recursive=False):
    """{module key: path of .v}. Key = path relative to root without `.v` (flat dir: the stem)."""
    mods = {}
    if recursive:
        for dp, dn, fn in os.walk(root):
            dn[:] = sorted(d for d in dn if not d.startswith("."))
            for f in sorted(fn):
                if f.endswith(".v"):
                    p = os.path.join(dp, f)
                    mods[os.path.relpath(p, root).replace(os.sep, "/")[:-2]] = p
    else:
        for f in sorted(os.listdir(root)):
            if f.endswith(".v") and os.path.isfile(os.path.join(root, f)):
                mods[f[:-2]] = os.path.join(root, f)
    return mods


def resolve_deps(mods):
    """{module: set of direct dependencies among mods}. Match a dotted name by its trailing path."""
    by_last = {}
    for k in mods:
        by_last.setdefault(k.rsplit("/", 1)[-1], []).append(k)
    deps = {}
    for k, p in mods.items():
        try:
            with open(p, encoding="utf8", errors="replace") as f:
                names = required_names(f.read())
        except OSError:
            names = []
        ds = set()
        for nm in names:
            parts = nm.split(".")
            cands = by_last.get(parts[-1], [])
            if len(cands) > 1:
                good = [c for c in cands if c.split("/")[-len(parts):] == parts[-len(c.split("/")):]
                        or ("/".join(parts)).endswith(c)]
                cands = good or cands[:1]
            ds.update(cands[:1])
        ds.discard(k)
        deps[k] = ds
    return deps


def topo_order(mods, deps):
    order, state = [], {}

    def visit(m):
        if state.get(m) == 2:
            return
        if state.get(m) == 1:               # cycle: stop descending (Rocq would reject it anyway)
            return
        state[m] = 1
        for d in sorted(deps.get(m, ())):
            visit(d)
        state[m] = 2
        order.append(m)

    for m in sorted(mods):
        visit(m)
    return order


def closure(start, graph):
    seen, st = set(), list(graph.get(start, ()))
    while st:
        x = st.pop()
        if x in seen:
            continue
        seen.add(x)
        st.extend(graph.get(x, ()))
    return seen


def reverse(graph, nodes):
    rev = {m: set() for m in nodes}
    for m, ds in graph.items():
        for d in ds:
            if d in rev:
                rev[d].add(m)
    return rev


def vo_of(mods, key):
    return mods[key][:-2] + ".vo"


# --------------------------------------------------------------------------- registry

def load_registry(root):
    p = os.path.join(root, REGISTRY)
    try:
        with open(p, encoding="utf8") as f:
            data = json.load(f)
        if data.get("version") == REGISTRY_VERSION:
            return data
    except (OSError, ValueError):
        pass
    return {"version": REGISTRY_VERSION, "rocq": None, "modules": {}}


def save_registry(root, reg):
    p = os.path.join(root, REGISTRY)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf8") as f:
        json.dump(reg, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, p)


def rocq_version(rocq):
    try:
        out = subprocess.run(shlex.split(rocq) + ["--version"], capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"\d+\.\d+(?:\.\d+)?", out)
        return m.group(0) if m else out.strip()[:40]
    except (OSError, subprocess.SubprocessError):
        return None


def git_head(root):
    try:
        r = subprocess.run(["git", "-C", root, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=20)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def record_entry(root, reg, mods, deps, key, flags, seconds):
    ds = {d: vo_digest(vo_of(mods, d)) for d in sorted(closure(key, deps)) if d in mods}
    reg["modules"][key] = {
        "v_sha256": sha256_file(mods[key]),
        "vo_sha256": sha256_file(vo_of(mods, key)),
        "digest": vo_digest(vo_of(mods, key)),
        "deps": ds,
        "flags_sha256": hashlib.sha256(" ".join(flags).encode()).hexdigest(),
        "seconds": round(seconds, 3) if seconds is not None else None,
        "head": git_head(root),
    }


# --------------------------------------------------------------------------- fresh

def analyse_fresh(root, recursive=False):
    mods = scan_modules(root, recursive)
    deps = resolve_deps(mods)
    reg = load_registry(root)
    order = topo_order(mods, deps)
    rev = reverse(deps, mods)
    res = {"unbuilt": [], "source_changed": {}, "inconsistent": {}, "outdated": {}, "orphans": [],
           "mode": {}, "ok": []}
    have_vo = {m for m in mods if os.path.exists(vo_of(mods, m))}
    for m in order:
        if m not in have_vo:
            res["unbuilt"].append(m)
    for m in order:
        if m not in have_vo:
            continue
        e = reg["modules"].get(m)
        if e and e.get("v_sha256") and e.get("digest"):
            res["mode"][m] = "registry"
            if sha256_file(mods[m]) != e["v_sha256"]:
                res["source_changed"][m] = "source hash differs from the one recorded at build time"
            if sha256_file(vo_of(mods, m)) != e.get("vo_sha256") and vo_digest(vo_of(mods, m)) != e["digest"]:
                res["inconsistent"].setdefault(m, []).append("the .vo itself changed since it was recorded")
            for d, dig in e.get("deps", {}).items():
                if d not in mods:
                    continue
                cur = vo_digest(vo_of(mods, d)) if d in have_vo else None
                if cur != dig:
                    why = "%s: .vo missing" % d if cur is None else "%s: interface digest changed" % d
                    res["inconsistent"].setdefault(m, []).append(why)
        else:
            res["mode"][m] = "dates"
            tv = os.stat(mods[m]).st_mtime
            to = os.stat(vo_of(mods, m)).st_mtime
            if tv > to:
                res["source_changed"][m] = "source newer than .vo (dates only: may be a false alarm)"
            for d in sorted(deps[m]):
                if d in have_vo and os.stat(vo_of(mods, d)).st_mtime > to:
                    res["inconsistent"].setdefault(m, []).append("%s: .vo newer than this .vo (dates only)" % d)
    # outdated = depends (transitively) on a module whose source changed or that is unbuilt
    bad = set(res["source_changed"]) | set(res["unbuilt"])
    for b in sorted(bad):
        for x in closure(b, rev):
            if x in have_vo and x not in res["source_changed"]:
                res["outdated"].setdefault(x, b)
    res["orphans"] = sorted(
        os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/")[:-3]
        for dp, dn, fn in (os.walk(root) if recursive else [(root, [], os.listdir(root))])
        for f in fn if f.endswith(".vo") and
        os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/")[:-3] not in mods)
    res["n_modules"] = len(mods)
    res["n_vo"] = len(have_vo)
    res["bad"] = sorted(set(res["source_changed"]) | set(res["inconsistent"]) | set(res["outdated"]))
    return res


def cmd_fresh(a):
    res = analyse_fresh(a.dir, a.recursive)
    if a.json:
        print(json.dumps(res, indent=1, sort_keys=True))
    else:
        modes = {}
        for v in res["mode"].values():
            modes[v] = modes.get(v, 0) + 1
        print("%s: %d .v, %d .vo  (checked by %s)" % (a.dir, res["n_modules"], res["n_vo"],
              ", ".join("%s: %d" % kv for kv in sorted(modes.items())) or "-"))
        print("  inconsistent (would fail to load): %d" % len(res["inconsistent"]))
        for m, why in sorted(res["inconsistent"].items()):
            print("    %s  <- %s" % (m, "; ".join(why[:3])))
        print("  source changed since build: %d" % len(res["source_changed"]))
        for m, why in sorted(res["source_changed"].items()):
            print("    %s  (%s)" % (m, why))
        print("  outdated through a dependency: %d" % len(res["outdated"]))
        for m, b in sorted(res["outdated"].items())[:50]:
            print("    %s  <- %s" % (m, b))
        print("  no .vo yet: %d   .vo without .v: %d" % (len(res["unbuilt"]), len(res["orphans"])))
    return 1 if (res["inconsistent"] or res["source_changed"] or res["outdated"]) else 0


# --------------------------------------------------------------------------- cost

_SECS = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s+secs")


def birth_time(path):
    st = os.stat(path)
    b = getattr(st, "st_birthtime", None)
    if b:
        return b
    try:
        out = subprocess.run(["stat", "-c", "%W", path], capture_output=True, text=True).stdout.strip()
        v = int(out or 0)
        return float(v) if v > 0 else None
    except (OSError, ValueError):
        return None


def durations(root, mods, source="auto"):
    """{module: (seconds, origin)}; origins: time (-time-file), registry, log (birth -> last write)."""
    reg = load_registry(root)
    dur = {}
    for m, p in mods.items():
        base = p[:-2]
        got = None
        if source in ("auto", "time") and os.path.exists(base + ".time"):
            try:
                with open(base + ".time", encoding="utf8", errors="replace") as f:
                    tot = sum(float(x) for x in _SECS.findall(f.read()))
                if tot > 0:
                    got = (tot, "time")
            except OSError:
                pass
        if got is None and source in ("auto", "registry"):
            s = reg["modules"].get(m, {}).get("seconds")
            if s:
                got = (float(s), "registry")
        if got is None and source in ("auto", "log") and os.path.exists(base + ".log"):
            b = birth_time(base + ".log")
            if b:
                got = (max(0.0, os.stat(base + ".log").st_mtime - b), "log")
        if got:
            dur[m] = got
    return dur


def analyse_cost(root, recursive=False, source="auto", events=None):
    mods = scan_modules(root, recursive)
    deps = resolve_deps(mods)
    rev = reverse(deps, mods)
    d = durations(root, mods, source)
    sec = {m: d[m][0] if m in d else 0.0 for m in mods}
    total = sum(sec.values())
    nodes = list(mods)
    dependents = {m: closure(m, rev) for m in nodes}
    edit = {m: sec[m] + sum(sec[x] for x in dependents[m]) for m in nodes}
    order = topo_order(mods, deps)
    best, prev = {}, {}
    for m in order:
        top, pm = 0.0, None
        for x in deps[m]:
            if x in best and best[x] > top:
                top, pm = best[x], x
        best[m] = sec[m] + top
        prev[m] = pm
    end = max(best, key=best.get) if best else None
    path = []
    x = end
    while x:
        path.append(x)
        x = prev[x]
    path.reverse()
    vals = sorted(edit.values())
    out = {
        "modules": len(mods), "timed": len(d), "total_s": total,
        "critical_path_s": best[end] if end else 0.0, "critical_path": path,
        "edit_mean_s": statistics.mean(vals) if vals else 0.0,
        "edit_median_s": statistics.median(vals) if vals else 0.0,
        "edit_p90_s": vals[int(0.9 * (len(vals) - 1))] if vals else 0.0,
        "edit_max_s": vals[-1] if vals else 0.0,
        "origins": sorted({o for _, o in d.values()}),
    }
    # weight of a module in the mean edit cost: its duration times the number of modules whose edit rebuilds it
    weight = {m: sec[m] * (1 + len(closure(m, deps))) for m in nodes}
    wt = sum(weight.values()) or 1.0
    out["hot"] = [{"module": m, "seconds": round(sec[m], 1), "rebuilt_by": 1 + len(closure(m, deps)),
                   "share_of_mean_edit": round(weight[m] / wt, 4), "on_critical_path": m in path}
                  for m in sorted(nodes, key=lambda k: -weight[k])[:10]]
    out["costliest_edits"] = [{"module": m, "seconds": round(edit[m], 1), "rebuilt": 1 + len(dependents[m])}
                              for m in sorted(nodes, key=lambda k: -edit[k])[:5]]
    if events:
        ev = [e for e in events if e in edit]
        if ev:
            out["events"] = {"n": len(events), "known": len(ev), "mean_s": statistics.mean(edit[e] for e in ev)}
    out["lower_bounds"] = {"jobs=%d" % j: max(out["critical_path_s"], total / j) for j in (3, 6)}
    return out


def cmd_cost(a):
    ev = None
    if a.events:
        with open(a.events, encoding="utf8") as f:
            ev = [l.strip() for l in f if l.strip()]
    r = analyse_cost(a.dir, a.recursive, a.source, ev)
    if a.json:
        print(json.dumps(r, indent=1, sort_keys=True))
        return 0
    print("%s: %d modules, %d timed (%s)" % (a.dir, r["modules"], r["timed"], ", ".join(r["origins"]) or "no timings"))
    print("full build, summed:      %6.0f s" % r["total_s"])
    print("critical path:           %6.0f s  (%.0f%% of the sum; %d modules, ends at %s)" % (
        r["critical_path_s"], 100 * r["critical_path_s"] / (r["total_s"] or 1), len(r["critical_path"]),
        r["critical_path"][-1] if r["critical_path"] else "-"))
    print("one edit, mean/median/p90/max: %.0f / %.0f / %.0f / %.0f s" % (
        r["edit_mean_s"], r["edit_median_s"], r["edit_p90_s"], r["edit_max_s"]))
    if "events" in r:
        print("listed edits: %d (known %d), mean %.0f s" % (r["events"]["n"], r["events"]["known"], r["events"]["mean_s"]))
    print("wall-clock lower bound:  " + ", ".join("%s: %.0f s" % kv for kv in sorted(r["lower_bounds"].items())))
    print("files to optimise first (duration x number of edits that rebuild them):")
    for h in r["hot"]:
        print("  %-28s %7.1f s  rebuilt by %3d modules  %5.1f%% of mean edit%s" % (
            h["module"], h["seconds"], h["rebuilt_by"], 100 * h["share_of_mean_edit"],
            "  [critical path]" if h["on_critical_path"] else ""))
    print("costliest single edits:")
    for h in r["costliest_edits"]:
        print("  %-28s %7.1f s  (%d modules)" % (h["module"], h["seconds"], h["rebuilt"]))
    return 0


# --------------------------------------------------------------------------- env

def _load_toml(path):
    try:
        import tomllib
    except ImportError:                       # Python < 3.11
        sys.exit("rocq-ledger env needs Python 3.11+ (tomllib)")
    with open(path, "rb") as f:
        return tomllib.load(f)


def _expand(s, vars_):
    def sub(m):
        k = m.group(1)
        if k in vars_:
            return vars_[k]
        if k in os.environ:
            return os.environ[k]
        raise KeyError("undefined variable ${%s}" % k)
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", sub, s)
    if s.startswith("~"):
        s = os.path.expanduser(s)
    return s


def resolve_profile(cfg, name, overrides=None):
    """Return (list of (dir, logical), list of extra args). Profiles may `extends` another one."""
    profs = cfg.get("profile", {})
    if name not in profs:
        raise KeyError("unknown profile %r (known: %s)" % (name, ", ".join(sorted(profs)) or "none"))
    vars_ = {k: str(v) for k, v in cfg.get("vars", {}).items()}

    def collect(n, seen):
        if n in seen:
            raise KeyError("cyclic `extends` at %r" % n)
        p = profs[n]
        base = ([], [], {})
        if "extends" in p:
            base = collect(p["extends"], seen | {n})
        qs = list(base[0])
        for ent in p.get("paths", []):
            qs.append((ent["dir"], ent.get("logical", "")) if isinstance(ent, dict) else (ent[0], ent[1] if len(ent) > 1 else ""))
        args = list(base[1]) + list(p.get("args", []))
        pv = dict(base[2])
        pv.update({k: str(v) for k, v in p.get("vars", {}).items()})
        return qs, args, pv

    qs, args, pv = collect(name, set())
    vars_.update(pv)
    vars_.update(overrides or {})
    # variables may refer to one another
    for k in list(vars_):
        vars_[k] = _expand(vars_[k], vars_)
    return [(_expand(d, vars_), l) for d, l in qs], [_expand(x, vars_) for x in args]


def render_env(qs, args, fmt):
    if fmt == "flags":
        parts = []
        for d, l in qs:
            parts += ["-Q", shlex.quote(d), shlex.quote(l) if l else "''"]
        return " ".join(parts + [shlex.quote(x) for x in args])
    if fmt == "coqproject":
        lines = ['-Q %s %s' % (_cp(d), _cp(l) if l else '""') for d, l in qs]
        lines += [x for x in args]
        return "\n".join(lines) + "\n"
    if fmt == "sh":
        return "ROCQ_FLAGS=%s\n" % shlex.quote(render_env(qs, args, "flags"))
    raise ValueError(fmt)


def _cp(s):
    return '"%s"' % s if re.search(r"\s", s) else s


def cmd_env(a):
    cfg = _load_toml(a.config)
    ov = {}
    for kv in a.define or []:
        k, _, v = kv.partition("=")
        ov[k] = v
    try:
        qs, args = resolve_profile(cfg, a.profile, ov)
    except KeyError as e:
        sys.exit("rocq-ledger env: %s" % e.args[0])
    text = render_env(qs, args, a.format)
    if a.output:
        with open(a.output, "w", encoding="utf8", newline="\n") as f:
            f.write(text if text.endswith("\n") else text + "\n")
    else:
        sys.stdout.write(text if a.format != "flags" else text + "\n")
    return 0


# --------------------------------------------------------------------------- c / build

def _run_rocq(rocq, flags, vfile, cwd, logpath=None, time_file=None):
    cmd = shlex.split(rocq) + ["c"] + flags
    if time_file:
        cmd += ["-time-file", time_file]
    cmd.append(os.path.basename(vfile))
    t0 = time.time()
    with open(logpath, "w", encoding="utf8") if logpath else open(os.devnull, "w") as lf:
        rc = subprocess.run(cmd, cwd=cwd, stdout=lf, stderr=subprocess.STDOUT).returncode
    return rc, time.time() - t0


def cmd_c(a):
    vfile = os.path.abspath(a.args[-1])
    flags = a.args[:-1]
    root = os.path.abspath(a.dir or os.path.dirname(vfile))
    mods = scan_modules(root, a.recursive)
    key = next((k for k, p in mods.items() if os.path.abspath(p) == vfile), None)
    if key is None:
        sys.exit("rocq-ledger c: %s is not under %s" % (vfile, root))
    rc, secs = _run_rocq(a.rocq, flags, vfile, os.path.dirname(vfile))
    if rc == 0:
        reg = load_registry(root)
        reg["rocq"] = rocq_version(a.rocq)
        record_entry(root, reg, mods, resolve_deps(mods), key, flags, secs)
        save_registry(root, reg)
    return rc


def plan_build(root, mods, deps, reg, flags, order, targets=None):
    """Return {module: reason} for modules whose .vo must be (re)built right now, given current files.

    A module is rebuilt when its .vo is missing, its source hash differs from the registry, the flags
    differ, or the interface digest of any transitive dependency differs from the one it was built
    against. Dependents of a module whose rebuild left the digest unchanged are NOT rebuilt (early cutoff).
    """
    fh = hashlib.sha256(" ".join(flags).encode()).hexdigest()
    need = {}
    for m in order:
        if targets is not None and m not in targets:
            continue
        e = reg["modules"].get(m)
        vo = vo_of(mods, m)
        if not os.path.exists(vo):
            need[m] = "no .vo"
        elif not e or not e.get("digest"):
            need[m] = "not in registry"
        elif e.get("v_sha256") != sha256_file(mods[m]):
            need[m] = "source changed"
        elif e.get("flags_sha256") != fh:
            need[m] = "flags changed"
        elif vo_digest(vo) != e["digest"]:
            need[m] = ".vo differs from the recorded one"
        else:
            for d, dig in sorted(e.get("deps", {}).items()):
                if d in mods and vo_digest(vo_of(mods, d)) != dig:
                    need[m] = "interface of %s changed" % d
                    break
    return need


def cmd_build(a):
    root = os.path.abspath(a.dir)
    flags = shlex.split(a.flags) if a.flags else []
    mods = scan_modules(root, a.recursive)
    deps = resolve_deps(mods)
    order = topo_order(mods, deps)
    reg = load_registry(root)
    reg["rocq"] = rocq_version(a.rocq) or reg.get("rocq")
    targets = None
    if a.only:
        targets = set(a.only)
        for t in list(targets):
            targets |= closure(t, deps)
    failed, built, skipped, cutoff = set(), [], 0, []
    for m in order:
        if targets is not None and m not in targets:
            continue
        if any(d in failed for d in closure(m, deps)):
            failed.add(m)
            print("SKIP   %s (a dependency failed)" % m)
            continue
        need = plan_build(root, mods, deps, reg, flags, [m])
        if m not in need:
            skipped += 1
            continue
        print("%s %s  [%s]" % ("WOULD" if a.dry_run else "BUILD", m, need[m]))
        if a.dry_run:
            # a dry run cannot know whether the interface would stay the same: assume it changes
            reg_view = reg["modules"].get(m)
            if reg_view:
                reg_view["digest"] = None
            built.append(m)
            continue
        old = reg["modules"].get(m, {}).get("digest")
        base = mods[m][:-2]
        rc, secs = _run_rocq(a.rocq, flags, mods[m], os.path.dirname(mods[m]), base + ".log",
                             (base + ".time") if a.time else None)
        if rc != 0:
            print("FAIL   %s (see %s.log)" % (m, base))
            failed.add(m)
            continue
        record_entry(root, reg, mods, deps, m, flags, secs)
        new = reg["modules"][m]["digest"]
        built.append(m)
        if old and new == old:
            cutoff.append(m)
    if not a.dry_run:
        save_registry(root, reg)
    print("built %d, up to date %d, failed %d; interface unchanged after rebuild (dependents spared): %d%s" % (
        len(built), skipped, len(failed), len(cutoff), (" [" + " ".join(cutoff) + "]") if cutoff else ""))
    return 1 if failed else 0


def cmd_digest(a):
    d = vo_digest(a.file)
    if d is None:
        sys.exit("rocq-ledger digest: cannot read a library digest from %s" % a.file)
    print(d)
    return 0


# --------------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="rocq-ledger", description=__doc__.split("\n")[0],
                                 epilog="Exit status: 0 success; 1 stale modules (fresh), a failed module (build) or the status of rocq (c); 2 usage or input error.")
    ap.add_argument("--version", action="version", version="%(prog)s " + __version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--recursive", "-r", action="store_true", help="scan sub-directories (module key = relative path)")

    p = sub.add_parser("fresh", help="list stale or inconsistent .vo files")
    p.add_argument("dir")
    common(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_fresh)

    p = sub.add_parser("cost", help="build cost, critical path, cost of one edit")
    p.add_argument("dir")
    common(p)
    p.add_argument("--source", choices=["auto", "time", "registry", "log"], default="auto")
    p.add_argument("--events", help="file listing edited modules, one per line (mean cost over real edits)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_cost)

    p = sub.add_parser("env", help="emit -Q flags or _CoqProject from a TOML profile")
    p.add_argument("profile")
    p.add_argument("--config", "-c", default="rocq-paths.toml")
    p.add_argument("--format", "-f", choices=["flags", "coqproject", "sh"], default="flags")
    p.add_argument("--output", "-o")
    p.add_argument("--define", "-D", action="append", metavar="NAME=VALUE", help="override a [vars] entry")
    p.set_defaults(fn=cmd_env)

    p = sub.add_parser("c", help="run `rocq c FLAGS... FILE.v` and record the result")
    p.add_argument("--rocq", default="rocq")
    p.add_argument("--dir")
    common(p)
    p.add_argument("args", nargs=argparse.REMAINDER, help="-- FLAGS... FILE.v")
    p.set_defaults(fn=cmd_c)

    p = sub.add_parser("build", help="incremental build with early cutoff on the interface digest")
    p.add_argument("dir")
    common(p)
    p.add_argument("--rocq", default="rocq", help="command line used to run Rocq (e.g. a guard wrapper)")
    p.add_argument("--flags", help="flags passed to `rocq c` (e.g. the output of `env`)")
    p.add_argument("--only", nargs="+", help="build only these modules and their dependencies")
    p.add_argument("--time", action="store_true", help="also write MODULE.time (rocq -time-file)")
    p.add_argument("--dry-run", "-n", action="store_true")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("digest", help="print the interface digest of a .vo")
    p.add_argument("file")
    p.set_defaults(fn=cmd_digest)

    a = ap.parse_args(argv)
    if a.cmd == "c":
        if a.args and a.args[0] == "--":
            a.args = a.args[1:]
        if not a.args:
            ap.error("c: give FLAGS... FILE.v after --")
    try:
        return a.fn(a)
    except OSError as e:
        print("rocq-ledger: %s" % e, file=sys.stderr)
        return 2
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
