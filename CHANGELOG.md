# Changelog

## 0.1.0

First public version.

- Arduino library: header-only recorder (`rb::bytes`, `rb::text`,
  `rb::flush`, `rb::now`, `rb::blob`, drop accounting) and knobs
  (`RB_KNOB`, `rb::printKnobs`). AVR and ESP32.
- Host side: Arduino/ESP32 core shim on a virtual clock (Serial, pins,
  Preferences/NVS), tape reader, standard replay driver (`--knob`,
  `--list-knobs`, `--out`), device simulator mode (`RB_DEVICE_SIM`).
- Tools: `rbscore` (event and state mode, agreement with the board, A/B
  tables), `rbtune` (init, report, try, status, check, compare, diff, view),
  the workbench viewer.
- Example: clap_switch with six synthetic tapes; self-test for fidelity,
  round trip, knobs, scorer and rbtune.
