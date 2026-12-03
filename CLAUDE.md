# replaybench: notes for Claude Code

replaybench records a sketch's inputs, decisions and truth on the board
(tapes), compiles the same `.ino` for the PC, and replays the tapes through
it. `tools/rbtune.py` runs the tuning loop; you can drive it.

## Tuning a project ("tune the clap switch", "make the detector better")

Work in the folder that has `replaybench.json` (e.g. `examples/clap_switch`).
`T = python3 <repo>/tools/rbtune.py`.

1. `T init`: builds the replay, lists the knobs and their ranges, scores
   today's settings on the train and unseen tapes, and prints the fidelity
   line. **If fidelity is not OK, stop**: the replay does not reproduce the
   board, so its scores mean nothing. Report it (see "Fidelity" below).
2. `T report`: every miss and false decision on the train tapes, with the
   firmware's notes, the input level and the scene around it. Read it and
   find the **biggest cause** of errors.
3. `T try NAME=VALUE --why "<the evidence and the reason>"`. One idea per
   try. Change two knobs together only when the evidence says they interact.
   The `--why` is shown to the user and in the viewer, so make it the
   evidence ("6 misses peak 0.26-0.30 above background, under the 0.30
   line"), not a restatement of the change.
4. Read the result. It is kept only if the train score improves (then fewer
   false decisions, then fewer misses). A rejected try is information too:
   the "new:" errors it lists often point at the next knob.
5. Repeat 2-4. Stop when the errors left have no clear cause, or after about
   three tries in a row that find nothing better.
6. `T check`: the unseen tapes, today vs best. Never tune on them, and never
   use them to choose between tries. If the verdict is WORSE or "partly
   holds", say so plainly; the honest answer is "record more varied tapes".
7. `T diff`: show the user the `RB_KNOB` lines. Write them into the sketch
   (`T diff --apply`) **only when the user says so**, and never flash a board
   without asking. Recommend one confirmation tape on the real board.

`T status` shows the history, `T compare base best "lo:THRESHOLD=0.2"`
prints variants side by side, and `T view` writes `.rbtune/workbench.html`,
the playable record of the run.

### Rules

- Do not edit tapes, the truth in them, or the `score` settings in
  `replaybench.json` to make numbers look better. If you think the scoring
  window is wrong, say why and ask.
- Stay inside the knob ranges declared in `RB_KNOB(...)`. They are the
  author's limits.
- If knobs cannot fix the errors (the logic itself is wrong), propose a code
  change in the sketch, rebuild (rbtune rebuilds when sources change), run
  `T init --force` on a copy or after the user agrees, and compare.
- Report results as they are: train and unseen scores, what was kept, what
  was not, and what is still wrong.

## Fidelity

A replay is only useful if it repeats the board. When it does not, the usual
causes are:

- input read outside the seam (the replay never feeds it);
- logic that uses `millis()` between inputs in a way the tape does not
  capture, or depends on loop timing;
- uninitialised variables, or `random()` without a fixed seed;
- `drop` records in the tape (the recorder queue overflowed: flush more
  often, or raise `RB_QUEUE_LEN`);
- float differences: build with `-ffp-contract=off` (rbtune does).

## Working on replaybench itself

- `make` builds the example replay and device simulator into `build/`;
  `make test` runs `tests/selftest.py` (fidelity, round trip, knobs, scorer,
  rbtune). `make tapes` regenerates the example tapes; the self-test with
  `--strict-tapes` checks they still match byte for byte.
- `src/` must stay header-only and compile on AVR (no STL, no `%f` in
  `rb::text`) and ESP32. `tools/` must stay Python 3.9+ standard library
  only.
- `tools/workbench.html` is the viewer; `rbview.py` inlines the run data
  into it. It only plays results back; it never computes scores.
