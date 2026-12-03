// Device simulator for clap_switch: runs the sketch AS IF it were on the
// board (RB_ON_DEVICE = 1) and writes its whole serial output, like a serial
// monitor log.  Input comes from a "scene" file that sets the pins:
//
//   @rb <t> env <adc value>       what analogRead(ENV_PIN) returns from now on
//   @rb <t> button <0|1>          BUTTON_PIN level (0 = pressed)
//   @rb <t> serial <text>         a line typed into the serial monitor
//
// demo/make_tapes.py writes such scenes and turns them into the demo tapes;
// tests/selftest.sh uses it to check the record -> replay round trip.
//
// Build:  make -C ../../.. build/clap_switch_devsim
#include <rb_replay.h>
#include "../clap_switch.ino"

int main(int argc, char** argv) {
  return rbreplay::main(argc, argv, [] {
    rbreplay::onText("env", [](const std::string& s) {
      rbhost::setAnalogIn(ENV_PIN, atoi(s.c_str()));
    });
    rbreplay::onText("button", [](const std::string& s) {
      rbhost::setDigitalIn(BUTTON_PIN, atoi(s.c_str()) ? HIGH : LOW);
    });
    rbreplay::onText("serial", [](const std::string& s) { Serial.feed(s + "\n"); });
  });
}
