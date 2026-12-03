#!/usr/bin/env python3
"""rbtune: tune a sketch's knobs against recorded tapes, one try at a time.

Run it in a project folder that has a replay32.json (see the clap_switch
example).  Every try replays the TRAIN tapes through the real firmware with
some knobs changed, scores the result and keeps it only if it is better.
The UNSEEN tapes are never used to decide anything; `check` uses them at the
end to see whether the gain is real or just fitted to the train tapes.

  rbtune.py init                  build the replay, score today's settings
  rbtune.py report                every miss and false decision, with evidence
  rbtune.py try K=V [K=V...] --why "reason"
                                  replay with those changes; keep if better
  rbtune.py status                knobs and the list of tries so far
  rbtune.py check                 unseen tapes: today's settings vs the best
  rbtune.py compare SPEC...       side by side, e.g. base best "low:CLAP_THRESHOLD=0.2"
  rbtune.py diff [--apply]        the RB_KNOB lines to change in the sketch
  rbtune.py view [--open]         the run as a self-contained workbench page

State lives in .rbtune/ next to replay32.json (delete it to start over).
Python 3 standard library only; needs g++ (or $CXX) to build the replay.
"""
import argparse
import concurrent.futures as cf
import glob
import hashlib
import json
import os
import pathlib
import re
import shutil
import statistics
import subprocess
import sys
import time

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import rbscore  # noqa: E402

STATE_DIR = ".rbtune"


def die(msg):
    sys.exit(f"rbtune: {msg}")


# ── project ──────────────────────────────────────────────────────────
class Project:
    def __init__(self, path):
        if os.path.isdir(path):
            path = os.path.join(path, "replay32.json")
        if not os.path.exists(path):
            die(f"no {path}: run in a project folder or pass --project")
        self.dir = os.path.dirname(os.path.abspath(path))
        os.chdir(self.dir)
        with open(path, encoding="utf-8") as f:
            self.cfg = json.load(f)
        self.score_cfg = dict(rbscore.DEFAULTS)
        self.score_cfg.update(self.cfg.get("score", {}))
        self.mode = self.score_cfg["mode"]
        self.root = os.path.normpath(os.path.join(self.dir, self.cfg.get("replay32", ROOT)))
        b = self.cfg.get("binary", os.path.join(STATE_DIR, "replay"))
        if os.name == "nt" and not b.endswith(".exe"):
            b += ".exe"
        self.binary = os.path.normpath(b)
        self.sets = {}
        for name in ("train", "unseen"):
            pats = self.cfg.get(name, [])
            if isinstance(pats, str):
                pats = [pats]
            files = sorted({os.path.normpath(p) for pat in pats for p in glob.glob(pat)})
            self.sets[name] = [p.replace(os.sep, "/") for p in files]
        if not self.sets["train"]:
            die("no train tapes (replay32.json: \"train\")")
        os.makedirs(STATE_DIR, exist_ok=True)

    # build ---------------------------------------------------------------
    def sources(self):
        out = [self.cfg["driver"], self.cfg.get("sketch", "")]
        for sub in ("src", "host", os.path.join("host", "soc")):
            out += glob.glob(os.path.join(self.root, sub, "*.h"))
        out.append(os.path.join(self.root, "host", "rb_host.cpp"))
        out += self.cfg.get("extra_sources", [])
        return [p for p in out if p and os.path.exists(p)]

    def build(self, force=False):
        srcs = self.sources()
        if not force and os.path.exists(self.binary):
            t = os.path.getmtime(self.binary)
            if all(os.path.getmtime(s) <= t for s in srcs):
                return False
        cxx = os.environ.get("CXX", "g++")
        if not shutil.which(cxx):
            die(f"no C++ compiler '{cxx}' found (install g++ or set CXX)")
        os.makedirs(os.path.dirname(self.binary) or ".", exist_ok=True)
        cmd = [cxx, "-std=gnu++17", "-O2", "-ffp-contract=off", "-DRB_HOST",
               "-I" + os.path.join(self.root, "src"), "-I" + os.path.join(self.root, "host"),
               *self.cfg.get("cxxflags", []),
               self.cfg["driver"], os.path.join(self.root, "host", "rb_host.cpp"), "-o", self.binary]
        print("building replay:", " ".join(cmd), file=sys.stderr)
        r = subprocess.run(cmd)
        if r.returncode:
            die("build failed")
        return True

    def knob_meta(self):
        r = subprocess.run([self.binary, "--list-knobs"], capture_output=True, text=True)
        if r.returncode:
            die(f"{self.binary} --list-knobs failed: {r.stderr.strip()}")
        return json.loads(r.stdout)["knobs"]

    # replay --------------------------------------------------------------
    def run_set(self, set_name, knobs, label):
        """Replay a tape set with these knobs (cached by knob values)."""
        key = hashlib.sha1(json.dumps(sorted(knobs.items())).encode()).hexdigest()[:10]
        outdir = os.path.join(STATE_DIR, "runs", key, set_name)
        os.makedirs(outdir, exist_ok=True)
        args = []
        for k, v in sorted(knobs.items()):
            args += ["--knob", f"{k}={v}"]
        stamp = os.path.getmtime(self.binary)
        jobs = []
        for tape in self.sets[set_name]:
            out = os.path.join(outdir, os.path.basename(tape))
            if os.path.exists(out) and os.path.getmtime(out) >= max(stamp, os.path.getmtime(tape)):
                continue
            jobs.append([self.binary, "--quiet", *args, "--label", label, "--out", out, tape])

        def go(cmd):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                die(f"replay failed: {' '.join(cmd)}\n{r.stderr}")
        with cf.ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
            list(ex.map(go, jobs))
        res = {}
        for tape in self.sets[set_name]:
            out = os.path.join(outdir, os.path.basename(tape))
            rbscore._cache.pop(os.path.normpath(out), None)
            res[tape] = rbscore.score(rbscore.load(out), self.score_cfg)
            res[tape]["out"] = out.replace(os.sep, "/")
        return summarize(res, self.mode)


def summarize(res, mode):
    m = rbscore.merge(list(res.values()))
    if mode == "state":
        sc = m.get("hold_ok_ms", 0) / m["hold_ms"] if m.get("hold_ms") else 0.0
        s = {"score": sc, "hits": m.get("holds_correct", 0), "expected": m.get("holds", 0),
             "misses": m.get("holds", 0) - m.get("holds_correct", 0), "falses": m.get("flicker", 0)}
    else:
        s = {"score": rbscore.event_score(m), "hits": m.get("hits", 0), "expected": m.get("expected", 0),
             "misses": m.get("misses", 0), "falses": m.get("falses", 0)}
    for k in ("device_decisions", "device_matched", "replay_only"):
        if k in m:
            s[k] = m[k]
    s["tapes"] = {}
    for tape, r in res.items():
        t = {k: r[k] for k in ("out", "miss_times", "false_times", "hit_pairs", "bad_holds") if k in r}
        t.update({k: r.get(k, 0) for k in ("hits", "misses", "falses", "expected")})
        s["tapes"][tape] = t
    return s


def better(a, b):
    if a["score"] > b["score"] + 1e-9:
        return True
    if a["score"] < b["score"] - 1e-9:
        return False
    if a["falses"] != b["falses"]:
        return a["falses"] < b["falses"]
    return a["misses"] < b["misses"]


# ── state ────────────────────────────────────────────────────────────
def load_state():
    p = os.path.join(STATE_DIR, "state.json")
    if not os.path.exists(p):
        die("not initialised: run `rbtune.py init` first")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_state(st):
    with open(os.path.join(STATE_DIR, "state.json"), "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def tries():
    p = os.path.join(STATE_DIR, "tries.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def log_try(t):
    with open(os.path.join(STATE_DIR, "tries.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(t) + "\n")


def fmt_val(meta, v):
    if meta["kind"] == "f":
        s = f"{v:.4f}".rstrip("0").rstrip(".")
        return s if s not in ("", "-0") else "0"
    return str(int(round(v)))


def pct(x):
    return f"{100 * x:.1f}%"


def counts(s):
    return f"{s['hits']}/{s['expected']} hit, {s['misses']} missed, {s['falses']} false"


# ── evidence ─────────────────────────────────────────────────────────
def evidence(proj, tape_path, out_path, t, kind):
    """What the firmware noted and what the input looked like around t."""
    ev = proj.cfg.get("evidence", {})
    sc = proj.score_cfg
    tape = rbscore.load(tape_path)
    out = rbscore.load(out_path)
    if kind == "miss":
        a, b = t - sc["before_ms"], t + sc["after_ms"]
    else:
        a, b = t - 1500, t + 50
    lines = []
    notes = [(u, p) for u, p in out.stream(ev.get("notes", "note")) if a <= u <= b]
    lines.append("notes: " + (", ".join(f"{p} @{u / 1000:.2f}" for u, p in notes) if notes
                              else "none (the firmware noted nothing here)"))
    lvl = ev.get("level")
    if lvl:
        vals = []
        for u, p in tape.stream(lvl["stream"]):
            if a <= u <= b:
                try:
                    vals.append((int(p[:2], 16) / float(lvl.get("scale", 255)), u))
                except ValueError:
                    pass
        if vals:
            top, at = max(vals)
            med = statistics.median(v for v, _ in vals)
            lines.append(f"input {lvl['stream']}: loudest {top:.2f} @{at / 1000:.2f}, median {med:.2f}")
    ctx = ev.get("context")
    if ctx:
        before = [(u, p) for u, p in tape.stream(ctx) if u <= b]
        if before:
            u, p = before[-1]
            lines.append(f"{ctx}: {p} (since {u / 1000:.1f} s)")
    return lines, [p.split()[0] for _, p in notes if p]


def report(proj, st, set_name, knobs_name, limit):
    knobs = st[knobs_name]
    s = proj.run_set(set_name, knobs, knobs_name)
    print(f"{set_name} tapes with {knobs_name} settings: {pct(s['score'])}  ({counts(s)})")
    if proj.mode == "state":
        for tape, t in s["tapes"].items():
            for a, b, want, got in t.get("bad_holds", [])[:limit]:
                print(f"  {os.path.basename(tape)}  WRONG  {a / 1000:.1f}-{b / 1000:.1f} s  wanted {want}, had {got}")
        return
    verdicts = {"miss": {}, "false": {}}
    n = 0
    for tape, t in s["tapes"].items():
        items = [("MISS ", x, "miss") for x in t["miss_times"]] + [("FALSE", x, "false") for x in t["false_times"]]
        if not items:
            continue
        print(f"\n{os.path.basename(tape)}  ({t['hits']}/{t['expected']} hit, {t['misses']} missed, {t['falses']} false)")
        for tag, x, kind in sorted(items, key=lambda i: i[1]):
            lines, vs = evidence(proj, tape, t["out"], x, kind)
            for v in vs:
                verdicts[kind][v] = verdicts[kind].get(v, 0) + 1
            if n < limit:
                what = "truth event with no decision" if kind == "miss" else "decision nobody asked for"
                print(f"  {tag} {x / 1000:7.2f} s  {what}")
                for ln in lines:
                    print(f"               {ln}")
            n += 1
    if n > limit:
        print(f"\n({n - limit} more not shown; --limit N)")
    for kind in ("miss", "false"):
        if verdicts[kind]:
            print(f"notes near {'misses' if kind == 'miss' else 'false decisions'}: " + ", ".join(f"{k} x{v}" for k, v in sorted(verdicts[kind].items(), key=lambda kv: -kv[1])))


# ── commands ─────────────────────────────────────────────────────────
def cmd_init(proj, a):
    if os.path.exists(os.path.join(STATE_DIR, "state.json")) and not a.force:
        die("already initialised (use --force to start over)")
    shutil.rmtree(os.path.join(STATE_DIR, "runs"), ignore_errors=True)
    for f in ("tries.jsonl", "state.json"):
        p = os.path.join(STATE_DIR, f)
        if os.path.exists(p):
            os.remove(p)
    proj.build(force=a.rebuild)
    meta = proj.knob_meta()
    if not meta:
        die("the sketch declares no RB_KNOB(...) knobs")
    base = {k["name"]: fmt_val(k, k["value"]) for k in meta}
    st = {"knobs": meta, "base": base, "best": dict(base), "best_try": 0}
    t0 = time.time()
    tr = proj.run_set("train", base, "base")
    un = proj.run_set("unseen", base, "base") if proj.sets["unseen"] else None
    ms = (time.time() - t0) * 1000
    st["base_train"], st["base_unseen"], st["best_train"] = tr, un, tr
    save_state(st)
    log_try({"n": 0, "changes": {}, "knobs": base, "why": "today's settings", "train": strip(tr),
             "kept": True, "ms": round(ms, 1), "time": time.strftime("%Y-%m-%dT%H:%M:%S")})

    print(f"{proj.cfg.get('name', 'project')}: {len(meta)} knobs, {len(proj.sets['train'])} train tapes, "
          f"{len(proj.sets['unseen'])} unseen tapes (replayed in {ms:.0f} ms)\n")
    w = max(len(k["name"]) for k in meta)
    for k in meta:
        print(f"  {k['name'].ljust(w)}  {base[k['name']]:>8}   range {fmt_val(k, k['min'])} .. {fmt_val(k, k['max'])}   ({k['type']})")
    print(f"\ntrain  {pct(tr['score'])}  ({counts(tr)})")
    if un:
        print(f"unseen {pct(un['score'])}  ({counts(un)})  <- not used for tuning")
    fidelity(proj, tr)
    print("\nnext: `rbtune.py report`, then `rbtune.py try NAME=VALUE --why \"...\"`")


def fidelity(proj, s):
    if "device_decisions" not in s:
        print("\nfidelity: the tapes hold no device decisions, so the replay cannot be checked against the board")
        return
    tapes = [rbscore.load(t) for t in s["tapes"]]
    outs = [rbscore.load(t["out"]) for t in s["tapes"].values()]
    same = all(rbscore.same_knobs(tp.knobs, o.knobs) for tp, o in zip(tapes, outs))
    m, d, x = s["device_matched"], s["device_decisions"], s.get("replay_only", 0)
    if same:
        ok = "OK" if m == d and x == 0 else "CHECK"
        print(f"\nfidelity {ok}: the replay repeats {m}/{d} of the board's own decisions"
              f" ({x} extra) with the settings the board ran")
    else:
        print(f"\nfidelity: the tapes were recorded with other settings than these; "
              f"replay matches {m}/{d} board decisions")


def strip(s):
    return {k: v for k, v in s.items() if k != "tapes"} | {
        "per_tape": {os.path.basename(t): {k: v[k] for k in ("hits", "misses", "falses", "expected")}
                     for t, v in s["tapes"].items()},
        "decisions": {os.path.basename(t): times_of(v) for t, v in s["tapes"].items()}}


def times_of(t):
    if "hit_pairs" in t:
        return sorted([d for _, d in t["hit_pairs"]] + t.get("false_times", []))
    return []


def parse_changes(st, items):
    meta = {k["name"]: k for k in st["knobs"]}
    out = {}
    for it in items:
        if "=" not in it:
            die(f"'{it}': want NAME=VALUE")
        k, v = it.split("=", 1)
        if k not in meta:
            close = [n for n in meta if k.lower() in n.lower()]
            die(f"unknown knob {k}" + (f" (did you mean {close[0]}?)" if close else f"; knobs: {', '.join(meta)}"))
        try:
            x = float(v)
        except ValueError:
            die(f"{k}={v}: not a number")
        m = meta[k]
        if x < m["min"] - 1e-9 or x > m["max"] + 1e-9:
            die(f"{k}={v} is outside its range {fmt_val(m, m['min'])} .. {fmt_val(m, m['max'])}")
        out[k] = fmt_val(m, x)
    return out


def cmd_try(proj, a):
    st = load_state()
    proj.build()
    ch = parse_changes(st, a.changes)
    knobs = dict(st["best"])
    changes = {k: [knobs[k], v] for k, v in ch.items() if knobs[k] != v}
    if not changes:
        die("those are the current best values already")
    knobs.update(ch)
    for t in tries():
        if t["knobs"] == knobs and not a.again:
            print(f"already tried as #{t['n']}: {pct(t['train']['score'])} ({'kept' if t['kept'] else 'not kept'}); --again to rerun")
            return
    n = len(tries())
    prev = st["best_train"]
    t0 = time.time()
    s = proj.run_set("train", knobs, f"try{n}")
    ms = (time.time() - t0) * 1000
    kept = better(s, prev)
    desc = ", ".join(f"{k} {f}->{t}" for k, (f, t) in changes.items())
    log_try({"n": n, "changes": changes, "knobs": knobs, "why": a.why or "", "train": strip(s),
             "before": prev["score"], "kept": kept, "ms": round(ms, 1), "time": time.strftime("%Y-%m-%dT%H:%M:%S")})
    print(f"#{n}  {desc}")
    print(f"    train {pct(prev['score'])} -> {pct(s['score'])}   ({counts(s)})   {'KEPT' if kept else 'not kept (reverted)'}"
          f"   [{len(proj.sets['train'])} tapes replayed in {ms:.0f} ms]")
    # what changed, tape by tape
    fixed, new = [], []
    for tape, t in s["tapes"].items():
        p = prev["tapes"].get(tape, {})
        name = os.path.basename(tape)
        for kind, key in (("miss", "miss_times"), ("false", "false_times")):
            old = set(p.get(key, []))
            cur = set(t.get(key, []))
            new += [f"{kind} {name} {x / 1000:.2f}s" for x in sorted(cur - old) if not near(x, old)]
            fixed += [f"{kind} {name} {x / 1000:.2f}s" for x in sorted(old - cur) if not near(x, cur)]
    if fixed:
        print("    fixed: " + ", ".join(fixed))
    if new:
        print("    new:   " + ", ".join(new))
    if kept:
        st["best"], st["best_train"], st["best_try"] = knobs, s, n
        save_state(st)


def near(x, xs, tol=300):
    return any(abs(x - y) <= tol for y in xs)


def cmd_status(proj, a):
    st = load_state()
    w = max(len(k["name"]) for k in st["knobs"])
    print(f"{'knob'.ljust(w)}  {'today':>8}  {'best':>8}")
    for k in st["knobs"]:
        n = k["name"]
        mark = "  *" if st["base"][n] != st["best"][n] else ""
        print(f"{n.ljust(w)}  {st['base'][n]:>8}  {st['best'][n]:>8}{mark}")
    print(f"\ntrain: today {pct(st['base_train']['score'])}, best {pct(st['best_train']['score'])} (try #{st['best_try']})\n")
    for t in tries():
        desc = ", ".join(f"{k} {f}->{v}" for k, (f, v) in t["changes"].items()) or "today's settings"
        before = f"{pct(t['before'])} -> " if "before" in t else ""
        print(f"#{t['n']:<3} {before}{pct(t['train']['score']):>6}  {'KEPT' if t['kept'] else '    '}  {desc}"
              + (f"   | {t['why']}" if t.get("why") and t["n"] else ""))


def cmd_check(proj, a):
    st = load_state()
    if not proj.sets["unseen"]:
        die("no unseen tapes (replay32.json: \"unseen\")")
    proj.build()
    base = proj.run_set("unseen", st["base"], "base")
    best = proj.run_set("unseen", st["best"], "best")
    tb, tt = st["base_train"]["score"], st["best_train"]["score"]
    ub, ut = base["score"], best["score"]
    print(f"{'':8}{'today':>9}{'best':>9}")
    print(f"{'train':8}{pct(tb):>9}{pct(tt):>9}   (used for tuning)")
    print(f"{'unseen':8}{pct(ub):>9}{pct(ut):>9}   (never seen while tuning)")
    print(f"\nunseen today: {counts(base)}\nunseen best:  {counts(best)}")
    gt, gu = tt - tb, ut - ub
    if gu < -1e-9:
        v = "WORSE on unseen tapes: the changes fit the train tapes only. Do not ship; record more varied tapes."
    elif gt > 0 and gu < 0.5 * gt:
        v = f"partly holds: +{100 * gu:.1f} points on unseen vs +{100 * gt:.1f} on train. Some of the gain is fitted."
    elif gu > 0:
        v = f"holds: +{100 * gu:.1f} points on tapes the tuning never saw."
    else:
        v = "no change on unseen tapes."
    print("\nverdict: " + v)
    st["check"] = {"base": strip(base), "best": strip(best), "verdict": v}
    save_state(st)


def knob_line_re(name):
    return re.compile(r"(RB_KNOB\s*\(\s*[^,]+,\s*" + re.escape(name) + r"\s*,\s*)([^,]+?)(\s*,)")


def cmd_diff(proj, a):
    st = load_state()
    sketch = proj.cfg.get("sketch")
    changed = [k for k in st["knobs"] if st["base"][k["name"]] != st["best"][k["name"]]]
    if not changed:
        print("best == today's settings: nothing to change")
        return
    if not sketch or not os.path.exists(sketch):
        for k in changed:
            print(f"{k['name']}: {st['base'][k['name']]} -> {st['best'][k['name']]}")
        return
    with open(sketch, encoding="utf-8") as f:
        src = f.read()
    new = src
    for k in changed:
        rx = knob_line_re(k["name"])
        if not rx.search(new):
            print(f"warning: no RB_KNOB(..., {k['name']}, ...) in {sketch}")
            continue
        new = rx.sub(lambda m: m.group(1) + st["best"][k["name"]] + m.group(3), new, count=1)
    for o, n in zip(src.splitlines(), new.splitlines()):
        if o != n:
            print(f"- {o.strip()}\n+ {n.strip()}")
    if a.apply:
        with open(sketch, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        print(f"\nwrote {sketch}.  Flash it, then record a fresh tape to confirm on the board.")
        # The sketch's defaults changed: today's settings are now the best ones.
        meta = {k["name"]: k for k in st["knobs"]}
        for n in st["best"]:
            meta[n]["value"] = float(st["best"][n])
    else:
        print(f"\n(`rbtune.py diff --apply` writes this into {sketch})")


def parse_spec(st, spec):
    label, _, rest = spec.partition(":")
    if label in ("base", "today") and not rest:
        return "today", dict(st["base"])
    if label == "best" and not rest:
        return "best", dict(st["best"])
    knobs = dict(st["base"])
    if rest:
        knobs.update(parse_changes(st, [x for x in rest.split(",") if x]))
    return label, knobs


def cmd_compare(proj, a):
    st = load_state()
    proj.build()
    specs = [parse_spec(st, s) for s in (a.specs or ["base", "best"])]
    for set_name in ("train", "unseen"):
        if not proj.sets[set_name]:
            continue
        cols = {}
        for label, knobs in specs:
            proj.run_set(set_name, knobs, label)
            outs = []
            key = hashlib.sha1(json.dumps(sorted(knobs.items())).encode()).hexdigest()[:10]
            for tape in proj.sets[set_name]:
                outs.append(rbscore.load(os.path.join(STATE_DIR, "runs", key, set_name, os.path.basename(tape))))
            cols[label] = rbscore.merge([rbscore.score(o, proj.score_cfg) for o in outs])
        print(f"== {set_name}")
        rbscore.table(cols, proj.mode)
        print()


def cmd_report(proj, a):
    st = load_state()
    proj.build()
    report(proj, st, a.set, "best" if not a.today else "base", a.limit)


def cmd_view(proj, a):
    import rbview
    st = load_state()
    proj.build()
    path = rbview.write(proj, st, tries(), a.out)
    url = pathlib.Path(path).resolve().as_uri()
    print(f"wrote {path}\nopen it in a browser: {url}")
    if a.open:
        import webbrowser
        if not webbrowser.open(url):
            print("(could not start a browser here: open the link above yourself)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".", help="folder with replay32.json (default: here)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="build, then score today's settings")
    p.add_argument("--force", action="store_true", help="start over")
    p.add_argument("--rebuild", action="store_true")
    p = sub.add_parser("report", help="misses and false decisions, with evidence")
    p.add_argument("--set", default="train", choices=["train", "unseen"])
    p.add_argument("--today", action="store_true", help="for today's settings instead of the best")
    p.add_argument("--limit", type=int, default=25)
    p = sub.add_parser("try", help="replay with some knobs changed; keep if better")
    p.add_argument("changes", nargs="+", metavar="NAME=VALUE")
    p.add_argument("--why", help="the reason (kept in the log, shown in the viewer)")
    p.add_argument("--again", action="store_true")
    sub.add_parser("status", help="knobs and tries")
    sub.add_parser("check", help="unseen tapes: today vs best")
    p = sub.add_parser("compare", help="side by side: base best label:K=V,K=V ...")
    p.add_argument("specs", nargs="*")
    p = sub.add_parser("diff", help="RB_KNOB changes for the sketch")
    p.add_argument("--apply", action="store_true")
    p = sub.add_parser("view", help="write the workbench page for this run")
    p.add_argument("--out", default=os.path.join(STATE_DIR, "workbench.html"))
    p.add_argument("--open", action="store_true", help="open the page in your browser")
    a = ap.parse_args()
    proj = Project(a.project)
    {"init": cmd_init, "report": cmd_report, "try": cmd_try, "status": cmd_status, "check": cmd_check,
     "compare": cmd_compare, "diff": cmd_diff, "view": cmd_view}[a.cmd](proj, a)


if __name__ == "__main__":
    main()
