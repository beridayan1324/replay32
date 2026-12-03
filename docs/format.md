# Tape format

A tape is a text file. Every line that contains `@rb ` is a record; every
other line (your own `Serial.println` output, boot messages) is kept as
context and otherwise ignored. A record may follow other text on the same
line (two writers interleaving on the board).

```
@rb <t> <stream> <payload>
```

| field | |
|---|---|
| `t` | `millis()` when the event was recorded (decimal) |
| `stream` | a name without spaces, chosen by the sketch (`mic`, `dist`, `toggle`) |
| `payload` | uppercase hex for `rb::bytes()`, plain text for `rb::text()`; may be empty |

## Reserved streams

| stream | written by | meaning |
|---|---|---|
| `drop <n>` | `rb::flush()` | the queue was full and `n` events were lost; a replay of this tape is incomplete |
| `blob <name> <offset> <hex>` | `rb::blob()` | a binary blob in 48-byte chunks; reassembled by name. Sent again later, the first copy is the start state (`blobs`) and the last one is in `blobsLast` |
| `knobs NAME=VALUE ...` | `rb::printKnobs()` | the knob values the board (or a replay) ran with |
| `meta replay label=<label> tape=<path>` | replay driver | first line of a replay output: which label and which tape produced it (the path comes last and may contain spaces) |
| `end` | replay driver | last line of a replay output |

## Conventions used by the tools

These are configurable in `replay32.json` (`score`, `evidence`):

| stream | meaning |
|---|---|
| `expect` | truth: something should have been decided around now (event mode), or the state that is right from now on (state mode, `-` = no opinion) |
| `detect` | the sketch's decision (the example calls it `toggle`) |
| `note` | a short reason the sketch gives at a decision point; `rbtune report` quotes them. The first word is treated as a verdict and counted |
| `scene` | free text about what was going on (typed into the serial monitor) |
| `paused 1` / `paused 0` | state mode: the device was not deciding; left out of the agreement check |

## Replay output

A replay writes a tape too: the `meta replay` line, the knobs it ran with,
then everything the sketch recorded during the replay (decisions, notes),
except the input streams it was fed. So the same reader and scorer handle
tapes from the board and outputs from the PC.
