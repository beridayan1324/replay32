#!/usr/bin/env python3
"""Make the clap_switch demo tapes.

The bundled tapes are SYNTHETIC: this script writes six one-minute "scenes"
(room loudness over time, the truth-button presses a person would make, and
a few typed scene notes), then runs each one through the real sketch with the
device simulator (replay/devsim.cpp).  The simulator runs the sketch exactly
as on the board, so each tape is the serial log the board would have
written: every loudness sample, every toggle the shipped settings made, and
the presses.  A tape you record from a real board has the same format.

    python3 make_tapes.py                    # rewrite tapes/train and tapes/unseen
    python3 make_tapes.py --scenes DIR       # only write the scene files
    python3 make_tapes.py --out DIR          # write the tapes somewhere else

Python 3 standard library only.
"""
import argparse
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(EXAMPLE))

MS = 10            # one loudness sample every 10 ms
OFFSET = 2.0       # s of quiet room before the scene starts
LENGTH = 64.0      # s per tape
N = int(LENGTH * 1000 / MS)
ADC_MAX = 1023     # the simulator is a 10-bit board


def mulberry32(seed):
    a = seed & 0xFFFFFFFF

    def imul(x, y):
        return (x * y) & 0xFFFFFFFF

    def r():
        nonlocal a
        a = (a + 0x6D2B79F5) & 0xFFFFFFFF
        t = imul(a ^ (a >> 15), 1 | a)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & 0xFFFFFFFF) ^ t
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0
    return r


class Scene:
    def __init__(self, seed, bg):
        self.r = mulberry32(seed)
        self.presses = mulberry32(seed + 1000)
        self.env = [0.0] * N
        self.claps = []      # (t1_ms, t2_ms)
        self.notes = []      # (t_ms, text)
        s = 0.5
        for i in range(N):
            s = 0.85 * s + 0.15 * self.r()
            self.env[i] = bg * (0.55 + 0.9 * s)

    def add(self, i, v):
        if 0 <= i < N:
            self.env[i] += v

    def hit(self, tms, a, tau, attack):          # sharp transient: claps, clicks
        i0 = round(tms / MS)
        if attack > 1:
            self.add(i0 - 1, a * 0.55)
        for k in range(40):
            self.add(i0 + k, a * math.exp(-k / tau))

    def bump(self, tms, a, w):                    # soft-edged sound: a syllable
        i0 = round(tms / MS)
        for k in range(w):
            self.add(i0 + k, a * 0.5 * (1 - math.cos(2 * math.pi * k / w)))

    def note(self, t, text):
        self.notes.append((round((t + OFFSET) * 1000), text))

    # scene building blocks (times in s, from the start of the scene)
    def clap2(self, t, a, gap):
        r = self.r
        t1 = (t + OFFSET) * 1000
        t2 = t1 + gap
        self.hit(t1, a * (0.92 + 0.16 * r()), 2.4 + 1.4 * r(), 2 if r() < 0.3 else 1)
        self.hit(t2, a * (0.86 + 0.2 * r()), 2.4 + 1.4 * r(), 2 if r() < 0.3 else 1)
        self.claps.append((round(t1), round(t2)))

    def talk(self, t0, dur, level):
        r = self.r
        t, end = (t0 + OFFSET) * 1000, (t0 + OFFSET + dur) * 1000
        while t < end:
            self.bump(t, level * (0.55 + 0.6 * r()), 7 + math.floor(r() * 9))
            t += 120 + r() * 150
            if r() < 0.12:
                t += 220 + r() * 300
        self.note(t0, "talking")

    def laugh(self, t0, n, level):
        r = self.r
        t = (t0 + OFFSET) * 1000
        for _ in range(n):
            self.bump(t, level * (0.7 + 0.45 * r()), 4 + math.floor(r() * 3))
            t += 140 + r() * 70
        self.note(t0, "laughing")

    def dishes(self, t0, n, level):
        r = self.r
        t = (t0 + OFFSET) * 1000
        for _ in range(n):
            self.hit(t, level * (0.6 + 0.6 * r()), 1.6 + r(), 1)
            t += 110 + r() * 320
        self.note(t0, "dishes")

    def door(self, t0, level):
        i0 = round((t0 + OFFSET) * 1000 / MS)
        self.add(i0, level * 0.6)
        for k in range(1, 140):
            self.add(i0 + k, level * math.exp(-(k - 1) / 24))
        self.note(t0, "door slams")

    def music(self, t0, dur, level, bpm):
        r = self.r
        i0, i1 = round((t0 + OFFSET) * 1000 / MS), round((t0 + OFFSET + dur) * 1000 / MS)
        for i in range(i0, min(i1, N)):
            self.env[i] += level * 0.32 * (0.75 + 0.5 * r())
        beat = 60000 / bpm
        t = (t0 + OFFSET) * 1000
        while t < (t0 + OFFSET + dur) * 1000:
            j = round(t / MS)
            self.add(j, level * 0.5)
            for k in range(1, 40):
                self.add(j + k, level * (0.85 + 0.3 * r()) * math.exp(-(k - 1) / 7))
            t += beat
        self.note(t0, f"music {bpm} bpm")

    def source(self, place):
        """The scene as device-simulator input (see replay/devsim.cpp)."""
        ev = []
        last = None
        for i, v in enumerate(self.env):
            adc = round(min(1.0, max(0.0, v)) * ADC_MAX)
            if adc != last:
                ev.append((i * MS, 0, f"env {adc}"))
                last = adc
        ev.append((500, 1, f"serial scene {place}"))
        for t, text in self.notes:
            ev.append((t, 1, f"serial scene {text}"))
        for _, t2 in self.claps:              # a person presses the truth button
            press = round(t2 + 600 + 600 * self.presses())
            ev.append((press, 2, "button 0"))
            ev.append((press + 150, 2, "button 1"))
        ev.sort()
        return "".join(f"@rb {t} {p}\n" for t, _, p in ev)


# The six rooms.  Four to tune on, two the tuning never sees.
SCENES = [
    ("train", "living", "living room", 11, 0.035, lambda a: (
        a.clap2(4, 0.70, 320), a.talk(7, 4.5, 0.3), a.clap2(13, 0.55, 410),
        a.clap2(21.5, 0.30, 380), a.talk(25.5, 5.5, 0.36), a.clap2(33, 0.65, 300),
        a.door(38, 0.75), a.clap2(43.5, 0.26, 450), a.talk(47, 4, 0.24), a.clap2(53, 0.60, 520))),
    ("train", "kitchen", "kitchen", 23, 0.06, lambda a: (
        a.clap2(3, 0.60, 350), a.dishes(6.5, 3, 0.24), a.clap2(12, 0.50, 420), a.dishes(16, 4, 0.25),
        a.clap2(20.5, 0.30, 330), a.dishes(26, 2, 0.25), a.clap2(31, 0.70, 480),
        a.clap2(42, 0.34, 560), a.talk(44.5, 3, 0.2), a.dishes(48.5, 3, 0.23), a.clap2(54, 0.50, 300))),
    ("train", "tv", "tv on", 37, 0.06, lambda a: (
        a.talk(1, 8, 0.18), a.clap2(9.5, 0.55, 400), a.talk(11, 9, 0.2), a.clap2(20.5, 0.32, 350),
        a.talk(23, 6, 0.19), a.laugh(29.5, 5, 0.2), a.clap2(33.5, 0.60, 450), a.talk(36, 8, 0.18),
        a.clap2(45, 0.28, 500), a.talk(47, 9.5, 0.2), a.clap2(57.5, 0.50, 380))),
    ("train", "party", "party", 41, 0.05, lambda a: (
        a.clap2(2, 0.60, 300), a.music(5, 30, 0.3, 100), a.clap2(10, 0.72, 350), a.clap2(18, 0.66, 280),
        a.clap2(28, 0.58, 330), a.clap2(38, 0.40, 420), a.music(42, 15, 0.28, 96), a.clap2(48, 0.72, 300),
        a.clap2(57.5, 0.45, 340))),
    ("unseen", "bedroom", "bedroom far corner", 53, 0.03, lambda a: (
        a.clap2(4, 0.27, 380), a.clap2(12, 0.32, 460), a.talk(15, 4, 0.15), a.clap2(21, 0.25, 520),
        a.clap2(30, 0.34, 340), a.door(35, 0.55), a.clap2(41, 0.26, 400), a.clap2(52, 0.29, 560))),
    ("unseen", "dinner", "dinner with friends", 67, 0.06, lambda a: (
        a.talk(1, 6.5, 0.22), a.clap2(8.5, 0.60, 340), a.talk(10, 5, 0.24), a.clap2(16, 0.45, 420),
        a.laugh(17.5, 6, 0.2), a.talk(19.5, 5.5, 0.22), a.clap2(25.5, 0.50, 300), a.dishes(27.5, 3, 0.24),
        a.clap2(30.5, 0.36, 380), a.talk(32, 7.5, 0.23), a.clap2(40.5, 0.60, 450), a.laugh(42, 5, 0.2),
        a.clap2(47.5, 0.50, 360), a.dishes(50.5, 4, 0.22), a.clap2(56, 0.55, 320))),
]


def exe(path):
    return path + ".exe" if os.name == "nt" and not path.endswith(".exe") else path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenes", help="write the scene files here and stop")
    ap.add_argument("--out", default=os.path.join(EXAMPLE, "tapes"), help="tape folder (default: tapes/)")
    ap.add_argument("--devsim", default=exe(os.path.join(ROOT, "build", "clap_switch_devsim")),
                    help="device simulator binary (make build/clap_switch_devsim)")
    ap.add_argument("--only", help="comma-separated scene names")
    a = ap.parse_args()

    only = set(a.only.split(",")) if a.only else None
    scene_dir = a.scenes or os.path.join(ROOT, "build", "scenes")
    os.makedirs(scene_dir, exist_ok=True)
    if not a.scenes and not os.path.exists(a.devsim):
        sys.exit(f"device simulator not found: {a.devsim}\nbuild it first: make build/clap_switch_devsim")
    for group, name, place, seed, bg, build in SCENES:
        if only and name not in only:
            continue
        sc = Scene(seed, bg)
        build(sc)
        src = os.path.join(scene_dir, name + ".scene")
        with open(src, "w", encoding="utf-8", newline="\n") as f:
            f.write(sc.source(place))
        if a.scenes:
            print(src)
            continue
        os.makedirs(os.path.join(a.out, group), exist_ok=True)
        tape = os.path.join(a.out, group, name + ".tape")
        subprocess.run([a.devsim, "--quiet", "--tail-ms", "1000", "--out", tape, src], check=True)
        print(f"{tape}: {len(sc.claps)} double claps")


if __name__ == "__main__":
    main()
