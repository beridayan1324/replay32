#!/usr/bin/env python3
"""Score replays against what really happened, and compare settings.

Every replay output starts with "@rb 0 meta replay label=<label> tape=<tape>",
so this script finds the tape it came from and compares three things:

  truth      what you meant     (stream "expect" in the tape, e.g. a button
                                 press right after a double clap)
  replay     what the firmware decided in the replay   (stream "detect")
  device     what the board decided while recording    (stream "detect" in the tape)

Two kinds of decision are understood:

  event mode (default)  decisions are moments ("toggle now").  Each truth
                        event expects one decision in [t - before, t + after].
                        score = hits / (expected + false)
  state mode            decisions are states ("mode = heating").  The truth
                        stream says which state is right from then on ("-" =
                        no opinion); the last --hold-ms of each truth stretch
                        is scored.

"matches device" compares the replay with the board's own decisions on the
same tape.  With the same settings this is the fidelity check: it should be
(close to) 100%.  Stretches where the device paused deciding can be marked
with a stream ("paused 1" / "paused 0") and are left out.

Settings come from replay32.json in the current folder (key "score"),
from --config, or from the options below.

  rbscore.py runs/base/*.tape runs/tuned/*.tape      # one column per label
  rbscore.py --detail runs/base/*.tape               # plus one table per tape
  rbscore.py tapes/train/*.tape                      # score the DEVICE itself

Python 3 standard library only.
"""
import argparse
import bisect
import json
import os
import statistics
import sys

DEFAULTS = {
    "mode": "event",
    "detect": "detect",
    "expect": "expect",
    "before_ms": 2500,
    "after_ms": 100,
    "tol_ms": 50,
    "hold_ms": 1500,
    "paused": "paused",
    "flicker_ms": 1000,
}

_cache = {}


class Tape:
    """A parsed recording or replay output."""

    def __init__(self, path):
        self.path = path
        self.events = []          # (t, stream, payload) in file order
        self.meta = {}            # from "meta replay ..." (replay outputs only)
        self.knobs = None         # first "knobs" record
        self.dropped = 0
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                at = line.find("@rb ")
                if at < 0:
                    continue
                parts = line[at + 4:].rstrip("\r\n").split(" ", 2)
                if len(parts) < 2:
                    continue
                try:
                    t = int(parts[0])
                except ValueError:
                    continue
                stream, payload = parts[1], parts[2] if len(parts) > 2 else ""
                if stream == "meta" and payload.startswith("replay ") and not self.meta:
                    head, sep, tape = payload[len("replay "):].partition("tape=")   # the path may hold spaces
                    self.meta = dict(kv.split("=", 1) for kv in head.split() if "=" in kv)
                    if sep:
                        self.meta["tape"] = tape
                elif stream == "knobs" and self.knobs is None:
                    self.knobs = dict(kv.split("=", 1) for kv in payload.split() if "=" in kv)
                elif stream == "drop":
                    try:
                        self.dropped += int(payload.split()[0])
                    except (ValueError, IndexError):
                        pass
                self.events.append((t, stream, payload))
        self.end = max((t for t, _, _ in self.events), default=0)

    @property
    def is_replay(self):
        return bool(self.meta)

    def stream(self, name):
        return [(t, p) for t, s, p in self.events if s == name]


def load(path):
    p = os.path.normpath(path)
    if p not in _cache:
        _cache[p] = Tape(p)
    return _cache[p]


def source_tape(out):
    """The tape a replay output was made from (or the file itself)."""
    if not out.is_replay:
        return out
    src = out.meta.get("tape", "")
    for cand in (src, os.path.join(os.path.dirname(out.path), src)):
        if cand and os.path.exists(cand):
            return load(cand)
    raise SystemExit(f"{out.path}: cannot find its tape '{src}' (run from the folder the replay ran in)")


def same_knobs(a, b):
    if a is None or b is None:
        return None
    if set(a) != set(b):
        return False
    for k in a:
        try:
            if abs(float(a[k]) - float(b[k])) > 1e-6 * max(1.0, abs(float(a[k]))):
                return False
        except ValueError:
            if a[k] != b[k]:
                return False
    return True


# ── event mode ───────────────────────────────────────────────────────
def match_events(expects, detects, before, after):
    """Greedy: each truth event takes the earliest free decision in its window."""
    used = set()
    hits, misses = [], []
    for e in expects:
        lo, hi = e - before, e + after
        j = bisect.bisect_left(detects, lo)
        while j < len(detects) and detects[j] <= hi and j in used:
            j += 1
        if j < len(detects) and detects[j] <= hi:
            used.add(j)
            hits.append((e, detects[j]))
        else:
            misses.append(e)
    falses = [d for j, d in enumerate(detects) if j not in used]
    return hits, misses, falses


def match_device(dev, rep, tol):
    """Pair each device decision with a replay decision within tol ms."""
    used = set()
    matched = 0
    for t in dev:
        j = bisect.bisect_left(rep, t - tol)
        while j < len(rep) and rep[j] <= t + tol and j in used:
            j += 1
        if j < len(rep) and rep[j] <= t + tol:
            used.add(j)
            matched += 1
    return matched, len(rep) - len(used)


def score_event(out, cfg):
    tape = source_tape(out)
    expects = sorted(t for t, _ in tape.stream(cfg["expect"]))
    detects = sorted(t for t, _ in out.stream(cfg["detect"]))
    hits, misses, falses = match_events(expects, detects, cfg["before_ms"], cfg["after_ms"])
    secs = (tape.end - min((t for t, _, _ in tape.events), default=0)) / 1000.0
    r = {"tapes": 1, "seconds": secs, "expected": len(expects), "hits": len(hits),
         "misses": len(misses), "falses": len(falses), "decisions": len(detects),
         "dropped_events": tape.dropped,
         "miss_times": misses, "false_times": falses, "hit_pairs": hits}
    if out.is_replay:
        dev = sorted(t for t, _ in tape.stream(cfg["detect"]))
        if dev:
            m, extra = match_device(dev, detects, cfg["tol_ms"])
            r.update(device_decisions=len(dev), device_matched=m, replay_only=extra,
                     device_same_knobs=same_knobs(tape.knobs, out.knobs))
    return r


# ── state mode ───────────────────────────────────────────────────────
class Steps:
    """A piecewise-constant signal built from (t, value) change events."""

    def __init__(self, changes, initial=None):
        self.ts = [t for t, _ in changes]
        self.vs = [v for _, v in changes]
        self.initial = initial

    def at(self, t):
        i = bisect.bisect_right(self.ts, t) - 1
        return self.initial if i < 0 else self.vs[i]

    def time_in(self, a, b, pred):
        """ms in [a, b) during which pred(value) holds."""
        if b <= a:
            return 0
        total, cur_t, cur_v = 0, a, self.at(a)
        for t, v in zip(self.ts, self.vs):
            if t <= a:
                continue
            if t >= b:
                break
            if pred(cur_v):
                total += t - cur_t
            cur_t, cur_v = t, v
        if pred(cur_v):
            total += b - cur_t
        return total


def state_value(p):
    p = p.strip()
    return None if p in ("", "-", "none") else p


def score_state(out, cfg):
    tape = source_tape(out)
    end = max(tape.end, out.end)
    sel = [(t, state_value(p)) for t, p in out.stream(cfg["detect"])]
    truth = [(t, state_value(p)) for t, p in tape.stream(cfg["expect"])]
    S = Steps(sel)
    r = {"tapes": 1, "seconds": end / 1000.0, "dropped_events": tape.dropped}

    holds = []
    for (ta, la), tb in zip(truth, [t for t, _ in truth[1:]] + [end]):
        if la is not None:
            holds.append((max(ta, tb - cfg["hold_ms"]) if cfg["hold_ms"] else ta, tb, la))
    n_ok = t_ok = t_wrong = t_none = t_all = 0
    bad = []
    for a, b, lab in holds:
        n_ok += S.at(b - 1) == lab
        if S.at(b - 1) != lab:
            bad.append((a, b, lab, S.at(b - 1)))
        t_all += b - a
        t_ok += S.time_in(a, b, lambda v: v == lab)
        t_none += S.time_in(a, b, lambda v: v is None)
        t_wrong += S.time_in(a, b, lambda v: v is not None and v != lab)
    r.update(bad_holds=bad, holds=len(holds), holds_correct=n_ok, hold_ms=t_all, hold_ok_ms=t_ok,
             hold_wrong_ms=t_wrong, hold_none_ms=t_none)

    # Latency: truth change -> first moment the right state is chosen.  Only
    # truth changes that needed a switch count.
    lat, never = [], 0
    for (ta, la), tb in zip(truth, [t for t, _ in truth[1:]] + [end]):
        if la is None or S.at(ta) == la:
            continue
        hit = next((t for t, v in sel if ta < t <= tb and v == la), None)
        if hit is None:
            never += 1
        else:
            lat.append(hit - ta)
    r.update(latencies=lat, never_reached=never)

    flicker = 0
    for i in range(2, len(sel)):
        (t0, a), (_, b), (t2, c) = sel[i - 2], sel[i - 1], sel[i]
        if a is not None and c == a and b != a and t2 - t0 <= cfg["flicker_ms"]:
            flicker += 1
    r.update(decisions=sum(1 for _, v in sel if v is not None), flicker=flicker)

    if out.is_replay:
        dev = [(t, state_value(p)) for t, p in tape.stream(cfg["detect"])]
        if dev:
            D = Steps(dev)
            P = Steps([(t, p.strip() == "1") for t, p in tape.stream(cfg["paused"])], False)
            a0 = min(t for t, _ in dev)
            pts = sorted({a0, end} | {t for t, _ in sel if t > a0} | {t for t, _ in dev if t > a0}
                         | {t for t in P.ts if t > a0})
            agree = span = 0
            for x, y in zip(pts, pts[1:]):
                if P.at(x):
                    continue
                span += y - x
                if S.at(x) == D.at(x):
                    agree += y - x
            dev_live = [(t, v) for t, v in dev if not P.at(t) and not P.at(t - 1)]
            used, matched = set(), 0
            for t, v in dev_live:
                for j, (u, w) in enumerate(sel):
                    if j not in used and w == v and abs(u - t) <= max(cfg["tol_ms"], 500):
                        used.add(j)
                        matched += 1
                        break
            r.update(device_decisions=len(dev_live), device_matched=matched,
                     device_agree_ms=agree, device_span_ms=span,
                     device_same_knobs=same_knobs(tape.knobs, out.knobs))
    return r


def score(out, cfg):
    return score_state(out, cfg) if cfg["mode"] == "state" else score_event(out, cfg)


# ── tables ───────────────────────────────────────────────────────────
def merge(rs):
    out = {}
    for r in rs:
        for k, v in r.items():
            if isinstance(v, list):
                out.setdefault(k, []).extend(v)
            elif isinstance(v, bool) or v is None:
                out[k] = v if k not in out else (out[k] and v if out[k] is not None and v is not None else None)
            elif isinstance(v, (int, float)):
                out[k] = out.get(k, 0) + v
    return out


def event_score(r):
    d = r.get("expected", 0) + r.get("falses", 0)
    return r.get("hits", 0) / d if d else 0.0


def pct(a, b):
    return f"{100.0 * a / b:.1f}%" if b else "n/a"


def per_min(n, s):
    return f"{60.0 * n / s:.1f}" if s else "n/a"


def rows(r, mode):
    s = r.get("seconds", 0)
    out = [("tapes", f"{r.get('tapes', 0)}  ({s / 60:.1f} min)")]
    if mode == "event":
        out += [
            ("SCORE  hits / (expected + false)", pct(r.get("hits", 0), r.get("expected", 0) + r.get("falses", 0))),
            ("expected (truth)", f"{r.get('expected', 0)}"),
            ("hits", f"{r.get('hits', 0)}"),
            ("missed", f"{r.get('misses', 0)}"),
            ("false", f"{r.get('falses', 0)}"),
        ]
    else:
        lat = r.get("latencies", [])
        if r.get("holds"):
            out += [
                ("right state at end of hold", f"{r['holds_correct']}/{r['holds']}"),
                ("time right (holds)", pct(r["hold_ok_ms"], r["hold_ms"])),
                ("time WRONG (holds)", pct(r["hold_wrong_ms"], r["hold_ms"])),
                ("time none (holds)", pct(r["hold_none_ms"], r["hold_ms"])),
                ("switch to new state, median",
                 f"{statistics.median(lat) / 1000:.1f} s (n={len(lat)})" if lat else "n/a"),
                ("new state never reached", f"{r.get('never_reached', 0)}"),
            ]
        out += [
            ("decisions / min", per_min(r.get("decisions", 0), s)),
            ("flicker (A-x-A) / min", per_min(r.get("flicker", 0), s)),
        ]
    if r.get("device_decisions"):
        note = "" if r.get("device_same_knobs") is not False else "  (other settings)"
        if mode == "state" and r.get("device_span_ms"):
            out.append(("matches device: same state (time)", pct(r["device_agree_ms"], r["device_span_ms"]) + note))
        out.append(("matches device: decisions", f"{r['device_matched']}/{r['device_decisions']}" + note))
        if mode == "event":
            out.append(("replay-only decisions", f"{r.get('replay_only', 0)}"))
    if r.get("dropped_events"):
        out.append(("events lost on device", f"{r['dropped_events']}  (replay incomplete)"))
    return out


def table(cols, mode, file=sys.stdout):
    names = list(cols)
    rws = {n: rows(cols[n], mode) for n in names}
    keys = []
    for n in names:
        for k, _ in rws[n]:
            if k not in keys:
                keys.append(k)
    w0 = max(len(k) for k in keys)
    ws = [max(len(n), *(len(v) for _, v in rws[n])) for n in names]
    print(" " * w0 + "  " + "  ".join(n.rjust(w) for n, w in zip(names, ws)), file=file)
    for k in keys:
        vals = [dict(rws[n]).get(k, "") for n in names]
        print(k.ljust(w0) + "  " + "  ".join(v.rjust(w) for v, w in zip(vals, ws)), file=file)


def load_config(path=None):
    cfg = dict(DEFAULTS)
    p = path or ("replay32.json" if os.path.exists("replay32.json") else None)
    if p:
        with open(p, encoding="utf-8") as f:
            cfg.update(json.load(f).get("score", {}))
    return cfg


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="replay outputs (or tapes, to score the device itself)")
    ap.add_argument("--config", help="replay32.json (default: ./replay32.json if present)")
    ap.add_argument("--mode", choices=["event", "state"])
    ap.add_argument("--detect", help="decision stream")
    ap.add_argument("--expect", help="truth stream")
    ap.add_argument("--before-ms", type=int, help="event mode: a decision may come this long before its truth event")
    ap.add_argument("--after-ms", type=int, help="event mode: ... or this long after it")
    ap.add_argument("--tol-ms", type=int, help="replay vs device: decisions this close count as the same")
    ap.add_argument("--hold-ms", type=int, help="state mode: score the last N ms of each truth stretch (0 = all)")
    ap.add_argument("--detail", action="store_true", help="also print one table per tape")
    ap.add_argument("--json", help="write the scores here")
    a = ap.parse_args()

    cfg = load_config(a.config)
    for k in ("mode", "detect", "expect", "before_ms", "after_ms", "tol_ms", "hold_ms"):
        v = getattr(a, k)
        if v is not None:
            cfg[k] = v

    groups, order, per = {}, [], {}
    for p in a.files:
        out = load(p)
        label = out.meta.get("label", "-") if out.is_replay else "device"
        if label == "-":
            label = os.path.basename(os.path.dirname(p)) or "replay"
        r = score(out, cfg)
        per[p] = r
        if label not in groups:
            groups[label] = []
            order.append(label)
        groups[label].append(r)
    merged = {lab: merge(groups[lab]) for lab in order}
    if a.detail:
        for p, r in per.items():
            print(f"\n== {p}")
            table({"": r}, cfg["mode"])
        print()
    table(merged, cfg["mode"])
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"config": cfg, "groups": merged, "tapes": per}, f, indent=1)


if __name__ == "__main__":
    main()
