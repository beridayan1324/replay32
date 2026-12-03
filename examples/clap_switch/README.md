# clap_switch

Clap twice to toggle a light. A complete replaybench example: the sketch
records on the board, `replay/driver.cpp` replays the same sketch on a PC,
and `replaybench.json` tells `rbtune` how to score and tune it.

## Hardware

- any Arduino-compatible board (tested by compiling for ESP32-C3 and Uno)
- a sound sensor with an **envelope** output, e.g. the SparkFun Sound
  Detector, on `ENV_PIN` (default `A0`). The envelope is how loud the room
  is, sampled every 10 ms; no audio processing on the board
- an LED or relay module on `LIGHT_PIN` (default `LED_BUILTIN`)
- a push button from `BUTTON_PIN` to GND (ESP32 boards: the BOOT button)

## Record a tape

1. Upload `clap_switch.ino` and capture the serial output to a file:
   `arduino-cli monitor -p COM5 -c baudrate=115200 > tapes/train/evening.tape`
2. Live normally and clap twice when you want the light toggled.
3. **Right after each double clap you meant, press the button** (within
   about two seconds). That is the truth the score is based on.
4. Optionally type `scene <text>` into the monitor (`scene music on`).

## Replay and tune

From this folder (after `make` in the repo root):

```sh
python3 ../../tools/rbtune.py init      # today's settings, fidelity check
python3 ../../tools/rbtune.py report    # what went wrong, with evidence
python3 ../../tools/rbtune.py try CLAP_MAX_RISE_MS=20 --why "voices rise slower than claps"
python3 ../../tools/rbtune.py check     # the unseen tapes
python3 ../../tools/rbtune.py diff      # the RB_KNOB lines to change
python3 ../../tools/rbtune.py view      # .rbtune/workbench.html
```

Or replay one tape by hand:

```sh
../../build/clap_switch_replay --knob CLAP_THRESHOLD=0.22 tapes/train/living.tape
```

## The bundled tapes are synthetic

`tapes/` holds six one-minute tapes made by `demo/make_tapes.py`: it
generates room loudness (claps of different strength, talking, laughing,
dishes, a door, music at 96-100 bpm) plus the button presses a person would
make, and runs them through the sketch on a simulated board
(`replay/devsim.cpp`, `RB_ON_DEVICE` = 1). So each tape is exactly what the
board would have printed, including its own toggles with the default
settings. Four tapes are for tuning (`train/`), two are kept apart
(`unseen/`). Replace them with tapes from your board; nothing else changes.

With the default settings the train tapes score 50.0% (18 of 24 double
claps caught, 12 false toggles); after three kept changes (window 570 ms,
threshold 0.22, rise 20 ms) 92.3%, and the unseen tapes go from 53.8% to
100%. On real tapes expect different numbers: that is the point of
recording them.
