#!/usr/bin/env python3
"""Write the workbench page for an rbtune run (used by `rbtune.py view`).

The page is self-contained: tools/workbench.html with the run's data
inlined.  It plays the recorded tries back (dials turning, scope, scores,
notebook); it computes nothing itself.
"""
import json
import os
import re
import time

import rbscore

TOOLS = os.path.dirname(os.path.abspath(__file__))
BINS = 1200


def knob_help(sketch):
    out = {}
    if sketch and os.path.exists(sketch):
        with open(sketch, encoding="utf-8") as f:
            for line in f:
                m = re.search(r"RB_KNOB\s*\(\s*[^,]+,\s*(\w+)\s*,.*?\)\s*;\s*//\s*(.+)$", line)
                if m:
                    out[m.group(1)] = m.group(2).strip()
    return out


def decimals(vals):
    d = 1
    for v in vals:
        if "." in v:
            d = max(d, len(v.split(".")[1]))
    return min(d, 4)


def tape_data(proj, path, unseen, T):
    ev = proj.cfg.get("evidence", {})
    sc = proj.score_cfg
    tp = rbscore.load(path)
    env = [0.0] * BINS
    lvl = ev.get("level")
    if lvl:
        scale = float(lvl.get("scale", 255))
        for t, p in tp.stream(lvl["stream"]):
            i = min(BINS - 1, int(t / (T * 1000.0) * BINS))
            try:
                v = int(p[:2], 16) / scale
            except ValueError:
                continue
            if v > env[i]:
                env[i] = v
    where, labels = "", []
    ctx = ev.get("context")
    if ctx:
        notes = tp.stream(ctx)
        for k, (t, p) in enumerate(notes):
            if t < 1500 and not where:
                where = p
                continue
            nxt = notes[k + 1][0] if k + 1 < len(notes) else t + 6000
            labels.append({"t0": t, "t1": min(nxt, t + 6000), "kind": p})
    truth = [{"t1": max(0, t - sc["before_ms"]), "t2": t} for t, _ in tp.stream(sc["expect"])]
    name = os.path.splitext(os.path.basename(path))[0]
    return {"id": name, "name": name, "where": where, "unseen": unseen, "dur": round(tp.end / 1000.0, 1),
            "env": [round(v, 3) for v in env], "labels": labels, "truth": truth}


def per_tape(proj, summary):
    ctx = proj.cfg.get("evidence", {}).get("context")
    out = {}
    for path, t in summary["tapes"].items():
        name = os.path.splitext(os.path.basename(path))[0]
        fc = {}
        if ctx:
            notes = rbscore.load(path).stream(ctx)
            for f in t.get("false_times", []):
                before = [p for u, p in notes if u <= f and u >= 1500]
                if before:
                    fc[before[-1]] = fc.get(before[-1], 0) + 1
        out[name] = {"hits": sorted(d for _, d in t.get("hit_pairs", [])), "falses": t.get("false_times", []),
                     "misses": t.get("miss_times", []), "truth": t.get("expected", 0), "ctx": fc}
    return out


def device(summary, proj):
    if "device_decisions" not in summary:
        return ""
    ok = all(rbscore.same_knobs(rbscore.load(p).knobs, rbscore.load(t["out"]).knobs)
             for p, t in summary["tapes"].items())
    return f"{summary['device_matched']}/{summary['device_decisions']}" if ok else ""


def write(proj, st, tries, out_path):
    names = [k["name"] for k in st["knobs"]]
    allvals = {n: [st["base"][n], st["best"][n]] + [t["knobs"][n] for t in tries] for n in names}
    helps = knob_help(proj.cfg.get("sketch"))
    knobs = [{"name": k["name"], "type": k["type"], "kind": k["kind"], "min": k["min"], "max": k["max"],
              "dp": decimals(allvals[k["name"]]) if k["kind"] == "f" else 0, "help": helps.get(k["name"], "")}
             for k in st["knobs"]]

    train, unseen = proj.sets["train"], proj.sets["unseen"]
    T = 1.0
    for p in train + unseen:
        T = max(T, rbscore.load(p).end / 1000.0)
    T = float(int(T + 0.999))
    tapes = [tape_data(proj, p, False, T) for p in train] + [tape_data(proj, p, True, T) for p in unseen]

    def key(vals):
        return "|".join(vals[n] for n in names)
    ms_of = {key(t["knobs"]): t.get("ms", 0) for t in tries}
    sets = {}

    def add(vals, label, with_unseen):
        k = key(vals)
        s = sets.get(k)
        if s is None:
            tr = proj.run_set("train", vals, label)
            s = sets[k] = {"ms": ms_of.get(k, 0), "per": per_tape(proj, tr), "deviceTrain": device(tr, proj)}
        if with_unseen and unseen and "deviceUnseen" not in s:
            un = proj.run_set("unseen", vals, label)
            s["per"].update(per_tape(proj, un))
            s["deviceUnseen"] = device(un, proj)

    add(st["base"], "base", True)
    for t in tries:
        if t["n"]:
            add(t["knobs"], f"try{t['n']}", False)
    add(st["best"], "best", True)

    v = proj.cfg.get("viewer", {})
    run = {
        "project": proj.cfg.get("name", os.path.basename(proj.dir)),
        "description": proj.cfg.get("description", ""),
        "sketch": os.path.basename(proj.cfg.get("sketch", "sketch.ino")),
        "synthetic": bool(proj.cfg.get("synthetic", False)),
        "date": time.strftime("%Y-%m-%d"),
        "words": {
            "truthOne": v.get("truth_one", "expected event"),
            "truthMany": v.get("truth_many", "expected events"),
            "truthRow": v.get("truth_row", "what should happen"),
            "caught": v.get("caught", "Caught"),
            "plan": v.get("plan", "I’ll fix the biggest cause first and keep a change only if the score goes up."),
        },
        "knobs": knobs, "base": st["base"], "T": T, "tapes": tapes, "sets": sets,
        "tries": [{"n": t["n"], "changes": t["changes"], "why": t.get("why", ""), "knobs": t["knobs"],
                   "kept": t["kept"]} for t in tries if t["n"]],
    }
    with open(os.path.join(TOOLS, "workbench.html"), encoding="utf-8") as f:
        html = f.read()
    data = json.dumps(run, separators=(",", ":")).replace("</", "<\/")
    html = html.replace("/*RB_RUN*/null", data, 1)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_path
