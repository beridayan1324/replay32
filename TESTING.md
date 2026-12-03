# Testing replay32

Thanks for trying it. This is a test of the tool and of its instructions:
if something is unclear, slow or broken, that is exactly what we want to
hear. Write down where you got stuck, then keep going if you can.

There are three rounds. **Round 1 is the one that matters** (about 15
minutes, no hardware). Rounds 2 and 3 are optional.

## Round 1: the demo, no hardware (~15 min)

The example is a clap switch: clap twice and a light toggles. The repo has
six one-minute recordings ("tapes") of it: four to tune on (**train**), two
kept apart to check the result (**unseen**). The sketch has four knobs, and
its default settings are not great.

1. **Set up** your machine with the table in the
   [README's quick start](README.md#quick-start), then:

   ```sh
   git clone https://github.com/beridayan1324/replay32 && cd replay32
   make test
   ```

   Expect it to end with `all passed`.

2. **Score today's settings:**

   ```sh
   cd examples/clap_switch
   python3 ../../tools/rbtune.py init
   ```

   (Use `python` if you have no `python3`.) Expect `fidelity OK ... 30/30`
   (the PC replay repeats every decision the board made) and
   `train ... 50.0%`.

3. **See what goes wrong:** `python3 ../../tools/rbtune.py report`. Each
   `MISS` (a double clap it ignored) and `FALSE` (it toggled when nobody
   clapped twice) comes with the sketch's own notes, how loud the input was,
   and what was happening in the room. Does it tell you *why* it was wrong?

4. **Tune it yourself.** The knobs:

   | knob | default | range | what it does |
   |---|---|---|---|
   | `CLAP_THRESHOLD` | 0.30 | 0.04 - 0.50 | how far above the room's background a sound must rise |
   | `CLAP_MAX_RISE_MS` | 60 | 10 - 80 | a clap reaches its peak within this many ms |
   | `CLAP_WINDOW_MS` | 800 | 200 - 1000 | longest pause between the two claps |
   | `CLAP_BG_FOLLOW_S` | 8.0 | 0.5 - 15 | how fast the background estimate follows the room |

   Try changes, one at a time, with a reason:

   ```sh
   python3 ../../tools/rbtune.py try CLAP_WINDOW_MS=570 --why "music beats are ~600 ms apart"
   ```

   Each try replays all train tapes through the real sketch in a few tens
   of milliseconds and is kept only if the score goes up. Run `report`
   again to see what is left. The best run so far reached **92.3%** on
   train: can you reach it, or beat it? `status` lists your tries.

5. **Check it on the unseen tapes:** `python3 ../../tools/rbtune.py check`.
   "holds" means your settings also work on tapes you never tuned on;
   "partly holds" or "WORSE" means some of the gain was fitted to the train
   tapes. After just one or two tries "partly holds" is normal.

6. **Watch the run:** `python3 ../../tools/rbtune.py view --open` (on WSL:
   `explorer.exe .rbtune`, then open `workbench.html`). It plays your tries
   back.

To start over, delete the `.rbtune` folder.

## Round 2: let an AI agent tune it (optional, ~10 min)

If you use [Claude Code](https://claude.com/claude-code) (or another coding
agent): delete `examples/clap_switch/.rbtune`, open the repo folder, and
ask it to *"tune the clap switch"*. [CLAUDE.md](CLAUDE.md) tells it how.

Watch for: does it read the evidence before each try, are its `--why`
reasons real, does it stop at a sensible point, and does it report the
unseen check honestly? It must not edit the tapes or the sketch unless you
say so.

## Round 3: your own board or project (optional, 30 min or more)

- **The clap switch on real hardware:** any Arduino or ESP32 board and a
  sound sensor with an envelope output.
  [examples/clap_switch/README.md](examples/clap_switch/README.md) shows how
  to record a tape. Put it in `tapes/train/`, run `init --force`: is the
  fidelity line still OK on a real recording?
- **Your own sketch:** follow [docs/your-project.md](docs/your-project.md).
  The interesting part is where it was hard: finding the seam, writing the
  driver, a core function the PC side did not have.

## Send feedback

Open an issue with the **Test report** template
(https://github.com/beridayan1324/replay32/issues/new/choose), or answer
these in a message:

1. Your OS, compiler and Python (`g++ --version`, `python3 --version`).
2. Which rounds did you do, and how long did each take?
3. Where did you get stuck or confused? Paste the exact command and its
   full output.
4. Did you see `all passed` and `fidelity OK`?
5. Your best train score, the knob values, and the `check` verdict.
6. Did `report` and the viewer make it clear *why* a decision was wrong?
7. Would you use this on a project of yours? Which one, and what would stop
   you?
8. One thing to remove, one thing to add.

Please don't paste Wi-Fi passwords, device addresses or other private data
from your own tapes into a public issue.
