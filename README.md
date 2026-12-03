# replay32

**Record your Arduino / ESP32 sketch once on the real board. Replay the same
firmware on your PC in milliseconds. Tune it there, flash once.**

Most firmware that "decides" something (a clap detector, a gesture
recognizer, a threshold, a filter, a state machine) is tuned the slow way:
change a constant, compile, flash, go and test it by hand, read the logs,
repeat. Every try costs minutes, and you never test two versions on exactly
the same situation.

replay32 records what the board sensed, what it decided and what you
meant, into a plain text **tape**. Then it compiles your **real `.ino`**
for the PC and replays the tape through it. You can try a change against a
whole afternoon of recordings in a fraction of a second, see every wrong
decision with the evidence around it, and let an AI agent such as Claude
Code do the turning for you.

```
 board                                   PC
 ─────                                   ──
 sensor ─► your logic ─► decision        tape ─► your logic (same .ino) ─► decisions
              │                                        ▲ knobs (RB_KNOB)
              └──► @rb lines on Serial ──► tape        └── score vs truth, keep if better
```

## What it looks like

The bundled example is a clap switch: clap twice to toggle a light. Its
detector has four knobs. From six one-minute tapes (four to tune on, two
kept apart), `rbtune` replays the real sketch and an agent tunes it:

```
#1  CLAP_WINDOW_MS 800->570      train 50.0% -> 69.2%   KEPT     [4 tapes replayed in 33 ms]
#2  CLAP_THRESHOLD 0.3->0.22     train 69.2% -> 72.7%   KEPT
#3  CLAP_MAX_RISE_MS 60->20      train 72.7% -> 92.3%   KEPT
#4  CLAP_THRESHOLD 0.22->0.18    train 92.3% -> 85.7%   not kept (reverted)

            today     best
train       50.0%    92.3%   (used for tuning)
unseen      53.8%   100.0%   (never seen while tuning)
verdict: holds: +46.2 points on tapes the tuning never saw.
```

`rbtune view` turns the run into a page that plays it back: dials
turning, the scope redrawing, the score climbing, the reason for every try.

The example tapes are synthetic (generated room sounds run through the
sketch on a simulated board, see [the example](examples/clap_switch/)), so
you can try everything without hardware. Tapes from your own board look the
same.

## Quick start

No board needed. You need git, `make`, a C++17 compiler (g++ or clang) and
Python 3.9+ (standard library only, nothing to `pip install`):

| | |
|---|---|
| Linux, or WSL on Windows | `sudo apt install git g++ make python3` (Debian/Ubuntu) |
| macOS | `xcode-select --install` |
| Windows without WSL | install [MSYS2](https://www.msys2.org), open the **MSYS2 UCRT64** shell, then `pacman -S --needed git make mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-python` |

Then:

```sh
git clone https://github.com/beridayan1324/replay32 && cd replay32
make test                       # builds the example, runs the self-test: "all passed"
cd examples/clap_switch
python3 ../../tools/rbtune.py init      # score today's settings (and check the replay is faithful)
python3 ../../tools/rbtune.py report    # every wrong decision, with evidence
python3 ../../tools/rbtune.py try CLAP_WINDOW_MS=570 --why "music beats are ~600 ms apart"
python3 ../../tools/rbtune.py check     # does the gain hold on tapes the tuning never saw?
python3 ../../tools/rbtune.py view --open   # the run as a page in your browser
```

If your system has no `python3` command, use `python`. On WSL, `view
--open` may not find a browser: run `explorer.exe .rbtune` and open
`workbench.html`. After a single try, `check` usually answers *"partly
holds"*: one knob fixed the train tapes more than the unseen ones. Keep
trying (`report` shows what is still wrong) and it climbs; the run above
ends at 92.3% train, 100% unseen. To start over, delete `.rbtune/`.

Or open the folder in [Claude Code](https://claude.com/claude-code) and ask
it to *"tune the clap switch"*. [CLAUDE.md](CLAUDE.md) tells it how.

Trying it out for someone? [TESTING.md](TESTING.md) is a 15-minute test
plan with a feedback form.

## The workflow

This is the loop replay32 was built around. It was first used on a real
product (see [Origin](#origin)).

1. **Record** sessions on the board: normal use, the hard cases, and truth
   (a button press, a typed command) for what *should* have happened.
2. **Prove the replay is faithful** before trusting it:
   - *round trip*: a tape recorded by the sketch, replayed through the
     sketch, gives the same decisions at the same milliseconds
     (`make test` checks this);
   - *against the board*: replayed with the settings the board ran, the PC
     repeats the board's own decisions (`rbtune init` prints it as
     `fidelity OK: 30/30`).
3. **Score** every variant on the same tapes: hits, misses, false
   decisions, plus agreement with the board.
4. **Tune**: change a knob, replay, keep it only if the score goes up.
   `rbtune` keeps the log; an agent can drive it.
5. **Check on unseen tapes** that were never used for tuning. If the gain
   does not carry over, the change was fitted to the tapes, not the problem.
6. **Flash once** and record a fresh tape to confirm on the real device.

## Use it in your own project

Full guide: [docs/your-project.md](docs/your-project.md). In short:

**1. Find the seam.** The one function where raw input enters your
decision logic (`onSample(level)`, `onPacket(buf, len)`,
`onGesture(frame)`). Everything after it is what you want to tune;
everything before it is hardware.

**2. Record at the seam, and record your decisions.**

```cpp
#include <replay32.h>

RB_KNOB(float, THRESHOLD, 0.30, 0.05, 0.80);    // type, name, default, min, max

void onSample(uint8_t level) {                  // your logic
  ...
  if (fire) rb::text("detect", "%d", state);    // a decision
}

void loop() {
  if (RB_ON_DEVICE) {                           // hardware: only on the board
    uint8_t v = readSensor();
    rb::bytes("in", &v, 1);                     // record the input at the seam...
    onSample(v);                                // ...that the replay calls directly
    if (buttonPressed()) rb::text("expect", "x");   // truth: "it should have fired"
  }
  rb::flush(Serial);
}
void setup() { Serial.begin(115200); rb::printKnobs(Serial); rb::start(); }
```

**3. Write a ten-line replay driver** that feeds the recorded stream back
into the same function:

```cpp
#include <rb_replay.h>
#include "../my_sketch.ino"
int main(int argc, char** argv) {
  return rbreplay::main(argc, argv, [] {
    rbreplay::onBytes("in", [](const std::vector<uint8_t>& b) { onSample(b[0]); });
  });
}
```

**4. Record tapes.** Any serial capture is a tape:
`arduino-cli monitor -p COM5 -c baudrate=115200 > tapes/train/evening.tape`
(or `pio device monitor`, PuTTY logging, ...).

**5. Describe the project** in a `replay32.json` (sketch, driver, tape
folders, which streams are decisions and truth), then run `rbtune.py init`.

## Tools

| | |
|---|---|
| `src/replay32.h` | the Arduino library: recorder (`rb::bytes`, `rb::text`, `rb::flush`, `rb::blob`) and knobs (`RB_KNOB`, `rb::printKnobs`). Header-only, ISR/task safe, works on AVR and ESP32 |
| `host/` | the PC side: an Arduino/ESP32 core shim on a virtual clock (`millis`, `delay`, `Serial`, `Preferences`, pins), the tape reader and `rb_replay.h`, the standard driver (`--knob`, `--list-knobs`, `--out`) |
| `tools/rbtune.py` | the tuning loop: `init`, `report`, `try`, `status`, `check`, `compare`, `diff [--apply]`, `view` |
| `tools/rbscore.py` | scores replays against truth and the board: event mode (moments: "toggle now") and state mode (states: "mode = heating"), side-by-side tables for A/B |
| `tools/workbench.html` | the page `rbtune view` fills with a run |

The tape format is one line per event, mixed freely with your other serial
output:

```
@rb <millis> <stream> <payload>        payload: hex for rb::bytes, text for rb::text
@rb 6010 note first x=67 r=10
@rb 6330 toggle 1
@rb 7535 expect clap
```

More in [docs/format.md](docs/format.md).

## When it helps, and when it does not

It helps when your firmware **decides from inputs you can record**:
detectors, classifiers, filters, debouncing, thresholds, state machines,
protocol parsers. Especially when testing by hand is slow or hard to repeat.

It does not help (much) with:

- **closed loops**: if the device's output changes its next input (motor
  control, anything that moves the sensor), a tape cannot react to a
  different decision. Replay still checks the logic, but not the effect;
- timing, radio-stack, power or hardware bugs: the replay runs your logic,
  not your chip;
- a sketch whose logic is spread across interrupts and hardware reads with
  no clear seam. Refactor to a seam first (usually worth it anyway);
- tuning that the tapes do not cover. Rooms, users and situations you
  never recorded are exactly what the unseen check is for.

Adopting it costs a few lines in the sketch, a ten-line driver, and
sometimes a shim for a core function the host side does not have yet
(contributions welcome).

## Origin

replay32 was extracted from **Zeus**, a smart ring that lets you control
the lights in a room by pointing at them. Its firmware was tuned by
flashing, walking around the room and reading logs, which took hours per
idea. With replay32:

- a 21-minute recorded session replays in about a tenth of a second;
- the replay agreed with the real device **99% of the time** and matched
  **47 of 50** of its decisions (the round trip matched 300 of 300);
- comparing three firmware variants on the same sessions took ~20 seconds
  instead of an afternoon;
- just as useful, it showed quickly which problems firmware changes could
  not fix, so no more time went into flashing those.

## Status

v0.1. Tested on Linux with g++ 15. The example compiles for ESP32-C3
(arduino-esp32 3.3) and Arduino Uno (it uses 69% of the Uno's RAM). CI also
runs the self-test on macOS and Windows (MSYS2).
The host shim covers what the example and Zeus needed (core functions,
Serial, Preferences/NVS, pins). Wire, WiFi and BLE shims are welcome
additions.

MIT license.
