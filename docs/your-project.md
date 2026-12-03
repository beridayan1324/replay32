# Using replaybench in your own project

This walks through adding replaybench to an existing sketch. The clap switch
example ([examples/clap_switch](../examples/clap_switch/)) is a complete
version of every step.

## 1. Find the seam

Look for the point where raw input enters the logic you want to test:

| project | seam |
|---|---|
| clap switch | `onSample(level)`, one loudness value every 10 ms |
| parking sensor | `onDistance(cm)` |
| 433 MHz remote decoder | `onPulses(buf, len)` (a receive callback) |
| thermostat | `onReading(tempC, humidity)` |
| serial protocol | `onByte(c)` |

If there is no such function yet, make one: move the hardware read into
`loop()` (or the callback) and pass the value to a function that does the
deciding. This is the only refactor replaybench needs, and it usually makes
the code easier to test anyway.

## 2. Record

```cpp
#include <replaybench.h>

void setup() {
  Serial.begin(115200);
  rb::printKnobs(Serial);   // the tape remembers which settings ran
  rb::start();              // or start on a serial command
}

void loop() {
  if (RB_ON_DEVICE) {
    Reading r = readDistance();
    rb::bytes("dist", &r, sizeof r);  // record at the seam
    onDistance(r);                    // the logic
  }
  rb::flush(Serial);                  // print what was recorded
}
```

- `rb::bytes(stream, ptr, len)` records binary data (up to
  `RB_PAYLOAD_MAX`, 24 bytes by default; split bigger frames or raise it).
- `rb::text(stream, fmt, ...)` records short text.
- Both are safe from callbacks, other tasks and (non-ESP) interrupts: they
  only copy into a queue. `rb::flush()` prints it from `loop()`.
- `RB_ON_DEVICE` is 1 on the board and 0 in the replay. Put code that reads
  hardware behind it.
- For state the replay must start from (calibration, a learned model, a
  setting from flash), print it once with `rb::blob(Serial, "name", ptr, len)`
  and load it in the driver (`rbreplay::tape().blobs.find("name")`).

### Record the decisions

Whatever your logic decides, record it too, in the logic itself:

```cpp
rb::text("detect", "%d", gesture);   // event mode: a moment
rb::text("mode", "%s", modeName);    // state mode: a state that holds until the next
```

The board's own decisions are what the replay is checked against.

### Record the truth

The score needs to know what *should* have happened. Give the person
recording a way to say so, at the moment it matters:

- a button: "press right after each clap that was meant" (`expect`);
- a serial command typed into the monitor (`scene music on`, `mode eco`);
- a second device or a script that knows the answer.

### Add notes

A short note at each decision point (why something was accepted or
rejected) makes the error report useful:

```cpp
rb::text("note", "slow x=%u r=%lu", excessPct, riseMs);
```

Keep notes under `RB_PAYLOAD_MAX` characters. On AVR, `printf` has no `%f`:
print numbers as integers.

## 3. Knobs

Turn the constants you would tune by hand into knobs:

```cpp
//       type      name            default  min   max
RB_KNOB(float,    CLAP_THRESHOLD, 0.30,    0.04, 0.50);
RB_KNOB(uint16_t, CLAP_WINDOW_MS, 800,     200,  1000);
```

On the board a knob is a `constexpr`. In the replay it is a variable that
`--knob NAME=VALUE` sets, and `--list-knobs` lists. Declare knobs at
namespace scope, and do not use one as an array size or template argument.

## 4. The replay driver

Create `replay/driver.cpp` next to the sketch (in a subfolder, so the
Arduino IDE does not compile it):

```cpp
#include <rb_replay.h>
#include "../my_sketch.ino"

int main(int argc, char** argv) {
  return rbreplay::main(argc, argv, [] {
    rbreplay::onBytes("dist", [](const std::vector<uint8_t>& b) {
      Reading r;
      if (b.size() == sizeof r) { memcpy(&r, b.data(), sizeof r); onDistance(r); }
    });
  });
}
```

`rbreplay::onText(stream, fn)` gives you the payload as text. The driver
replays the tape on a virtual clock: `millis()` returns the time the event
was recorded at, `delay()` advances the clock, and `loop()` keeps running
between events like on the board.

If your sketch uses a core function the host shim does not have yet, the
build tells you; add it to `host/` (and please send it upstream).

## 5. replaybench.json

```json
{
  "name": "my_project",
  "description": "one sentence about the device",
  "sketch": "my_project.ino",
  "driver": "replay/driver.cpp",
  "train": ["tapes/train/*.tape"],
  "unseen": ["tapes/unseen/*.tape"],
  "score": {"mode": "event", "detect": "detect", "expect": "expect",
            "before_ms": 2500, "after_ms": 100, "tol_ms": 20},
  "evidence": {"notes": "note", "context": "scene",
               "level": {"stream": "in", "scale": 255}}
}
```

- `score.mode`: `event` (decisions are moments; each truth event expects one
  decision within `[t - before_ms, t + after_ms]`) or `state` (decisions are
  states; the truth stream says which state is right from then on, and the
  last `hold_ms` of each stretch is scored).
- `tol_ms`: replay and board decisions this close count as the same.
- `evidence` (optional) feeds `rbtune report`: the notes stream, a context
  stream, and a one-byte input level to quote.
- `binary` (optional): where to build the replay (default `.rbtune/replay`).
- `cxxflags` (optional): extra compiler flags, e.g. `["-DMY_BOARD=1"]`.

## 6. Tapes

Capture the serial output to a file. Anything works; the reader only looks
at lines containing `@rb `:

```sh
arduino-cli monitor -p COM5 -c baudrate=115200 > tapes/train/evening.tape
pio device monitor -b 115200 > tapes/train/evening.tape
```

Put most tapes in `train/` and keep one or two **different** situations in
`unseen/`: another room, another person, another day. Those keep the tuning
honest.

If the tape contains `@rb <t> drop <n>`, the board lost events (the queue
was full): flush more often, record less, or raise `RB_QUEUE_LEN`.

## 7. Run

```sh
python3 path/to/replaybench/tools/rbtune.py init
```

Check the fidelity line first. Then `report`, `try`, `check`, `diff`, as in
the README, or ask Claude Code to do it (see CLAUDE.md).
