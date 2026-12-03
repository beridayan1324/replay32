// Replay driver for clap_switch: runs the real sketch on a PC from a tape.
//
// The sketch recorded every loudness sample as stream "mic" (one byte) right
// before handing it to onSample().  Here we hand the recorded bytes to the
// same onSample().  That is the whole driver.
//
// Build:  make -C ../../.. build/clap_switch_replay   (or let rbtune build it)
// Run:    clap_switch_replay [--knob NAME=VALUE]... [--out FILE] TAPE
#include <rb_replay.h>
#include "../clap_switch.ino"

int main(int argc, char** argv) {
  return rbreplay::main(argc, argv, [] {
    rbreplay::onBytes("mic", [](const std::vector<uint8_t>& b) {
      if (!b.empty()) onSample(b[0]);
    });
  });
}
