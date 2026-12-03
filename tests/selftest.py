#!/usr/bin/env python3
"""replay32 self-test.  Run `make test` (it builds first), or:

    python3 tests/selftest.py [--build build] [--strict-tapes]

1. fidelity     each bundled tape, replayed with the settings the board ran,
                repeats the board's own decisions exactly (same ms, same order)
2. round trip   a fresh scene -> sketch on the simulated board (recorder on)
                -> tape -> replay: identical decisions.  --strict-tapes also
                requires the fresh tapes to equal the bundled ones byte for byte
3. knobs        --list-knobs, --knob changes the outcome, bad knobs are refused
4. scorer       event and state mode on hand-made tapes
5. rbtune       init / try / check / diff / view on a copy of the example
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "clap_switch")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rbscore  # noqa: E402

DECISIONS = ("toggle", "note")
failures = []


def check(cond, what):
    print(("  ok    " if cond else "  FAIL  ") + what)
    if not cond:
        failures.append(what)


def exe(p):
    return p + ".exe" if os.name == "nt" else p


def decisions(path):
    return [(t, s, p) for t, s, p in rbscore.Tape(path).events if s in DECISIONS]


def replay(binary, tape, out, *args):
    r = subprocess.run([binary, "--quiet", *args, "--out", out, tape], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"replay failed: {r.stderr}")


def tapes():
    out = []
    for group in ("train", "unseen"):
        d = os.path.join(EX, "tapes", group)
        out += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".tape")]
    return out


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", default=os.path.join(ROOT, "build"))
    ap.add_argument("--strict-tapes", action="store_true")
    a = ap.parse_args()
    rp = exe(os.path.join(a.build, "clap_switch_replay"))
    ds = exe(os.path.join(a.build, "clap_switch_devsim"))
    for b in (rp, ds):
        if not os.path.exists(b):
            raise SystemExit(f"missing {b}: run `make` first")
    tmp = tempfile.mkdtemp(prefix="rbtest-")
    try:
        print("1. fidelity: replay repeats the board's decisions")
        total = 0
        for tape in tapes():
            out = os.path.join(tmp, "f-" + os.path.basename(tape))
            replay(rp, tape, out)
            dev, rep = decisions(tape), decisions(out)
            total += sum(1 for _, s, _ in dev if s == "toggle")
            check(dev == rep and dev, f"{os.path.relpath(tape, EX)}: {len(rep)} decisions identical")
        print(f"     ({total} toggles in all)")

        print("2. round trip: scene -> simulated board -> tape -> replay")
        scenes = os.path.join(tmp, "scenes")
        subprocess.run([sys.executable, os.path.join(EX, "demo", "make_tapes.py"), "--scenes", scenes],
                       check=True, capture_output=True)
        for sc in sorted(os.listdir(scenes)):
            name = sc[:-len(".scene")]
            tape = os.path.join(tmp, name + ".tape")
            subprocess.run([ds, "--quiet", "--tail-ms", "1000", "--out", tape, os.path.join(scenes, sc)], check=True)
            out = os.path.join(tmp, name + ".out")
            replay(rp, tape, out)
            dev, rep = decisions(tape), decisions(out)
            check(dev == rep and dev, f"{name}: {len(rep)} decisions identical after the round trip")
            if a.strict_tapes:
                group = "unseen" if name in ("bedroom", "dinner") else "train"
                with open(tape, "rb") as f1, open(os.path.join(EX, "tapes", group, name + ".tape"), "rb") as f2:
                    check(f1.read() == f2.read(), f"{name}: fresh tape equals the bundled one byte for byte")

        print("3. knobs")
        r = subprocess.run([rp, "--list-knobs"], capture_output=True, text=True)
        ks = {k["name"]: k for k in json.loads(r.stdout)["knobs"]}
        check(list(ks) == ["CLAP_THRESHOLD", "CLAP_MAX_RISE_MS", "CLAP_WINDOW_MS", "CLAP_BG_FOLLOW_S"],
              "--list-knobs lists the 4 knobs in order")
        check(abs(ks["CLAP_THRESHOLD"]["default"] - 0.30) < 1e-6 and ks["CLAP_WINDOW_MS"]["max"] == 1000,
              "defaults and ranges come from RB_KNOB(...)")
        living = os.path.join(EX, "tapes", "train", "living.tape")
        hi = os.path.join(tmp, "hi.out")
        replay(rp, living, hi, "--knob", "CLAP_THRESHOLD=0.5")
        n_hi = sum(1 for d in decisions(hi) if d[1] == "toggle")
        n_def = sum(1 for d in decisions(living) if d[1] == "toggle")
        check(n_hi < n_def, f"--knob CLAP_THRESHOLD=0.5 changes the outcome ({n_def} -> {n_hi} toggles)")
        check("CLAP_THRESHOLD=0.5000" in open(hi, encoding="utf-8").read(), "the output records the knob values used")
        bad = subprocess.run([rp, "--knob", "NOPE=1", living], capture_output=True, text=True)
        check(bad.returncode == 2 and "unknown knob" in bad.stderr, "unknown knobs are refused")

        print("4. scorer")
        os.makedirs(os.path.join(tmp, "ev dir"))         # a path with a space in it
        write(os.path.join(tmp, "ev dir", "ev.tape"),
              "@rb 0 knobs A=1\n@rb 1000 det x\n@rb 1500 exp y\n@rb 5000 det x\n@rb 9000 exp y\n@rb 9050 det x\n")
        write(os.path.join(tmp, "ev.out"),
              "@rb 0 meta replay label=t tape=" + os.path.join(tmp, "ev dir", "ev.tape") + "\n@rb 0 knobs A=1\n"
              "@rb 1000 det x\n@rb 3000 det x\n@rb 9040 det x\n")
        cfg = dict(rbscore.DEFAULTS, detect="det", expect="exp", before_ms=1000, after_ms=100, tol_ms=20)
        r = rbscore.score(rbscore.load(os.path.join(tmp, "ev.out")), cfg)
        check((r["hits"], r["misses"], r["falses"]) == (2, 0, 1), "event mode: hits, misses, false")
        check((r["device_matched"], r["device_decisions"], r["replay_only"]) == (2, 3, 1)
              and r["device_same_knobs"], "event mode: agreement with the device")
        write(os.path.join(tmp, "st.tape"),
              "@rb 0 exp a\n@rb 0 sel a\n@rb 4000 exp b\n@rb 4200 sel b\n@rb 8000 exp -\n@rb 9000 sel -\n")
        write(os.path.join(tmp, "st.out"),
              "@rb 0 meta replay label=s tape=" + os.path.join(tmp, "st.tape") + "\n"
              "@rb 100 sel a\n@rb 5000 sel b\n@rb 5300 sel a\n@rb 5600 sel b\n@rb 9000 sel -\n")
        cfg = dict(rbscore.DEFAULTS, mode="state", detect="sel", expect="exp", hold_ms=1500)
        r = rbscore.score(rbscore.load(os.path.join(tmp, "st.out")), cfg)
        check((r["holds"], r["holds_correct"], r["flicker"]) == (2, 2, 1), "state mode: holds and flicker")
        check(r["latencies"] == [100, 1000] and r["device_matched"] == 2, "state mode: switch latency and agreement")

        print("5. rbtune")
        proj = os.path.join(tmp, "clap_switch")
        shutil.copytree(EX, proj, ignore=shutil.ignore_patterns(".rbtune"))
        cfgp = os.path.join(proj, "replay32.json")
        with open(cfgp, encoding="utf-8") as f:
            pc = json.load(f)
        pc["binary"] = os.path.join(tmp, "replay-bin")
        with open(cfgp, "w", encoding="utf-8") as f:
            json.dump(pc, f)
        tune = [sys.executable, os.path.join(ROOT, "tools", "rbtune.py"), "--project", proj]

        def run(*args):
            return subprocess.run(tune + list(args), capture_output=True, text=True)
        r = run("init")
        check(r.returncode == 0 and "fidelity OK" in r.stdout, "init builds, scores and passes the fidelity check")
        r = run("try", "CLAP_WINDOW_MS=570", "--why", "test")
        check(r.returncode == 0 and "KEPT" in r.stdout, "try keeps a better setting")
        r = run("try", "CLAP_THRESHOLD=0.5")
        check(r.returncode == 0 and "not kept" in r.stdout, "try reverts a worse setting")
        r = run("try", "CLAP_THRESHOLD=9")
        check(r.returncode != 0 and "outside its range" in r.stderr, "try refuses values outside the range")
        r = run("check")
        check(r.returncode == 0 and "verdict:" in r.stdout, "check reports on the unseen tapes")
        r = run("diff", "--apply")
        src = open(os.path.join(proj, "clap_switch.ino"), encoding="utf-8").read()
        check(r.returncode == 0 and "CLAP_WINDOW_MS,   570," in src, "diff --apply edits the RB_KNOB line")
        r = run("view", "--out", os.path.join(tmp, "wb.html"))
        ok = r.returncode == 0 and os.path.getsize(os.path.join(tmp, "wb.html")) > 10000
        check(ok, "view writes the workbench page" + ("" if ok else ": " + r.stderr[-300:]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print(f"{len(failures)} FAILED")
        sys.exit(1)
    print("all passed")


if __name__ == "__main__":
    main()
