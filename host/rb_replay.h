// replay32: the standard replay driver.
//
// A replay driver is a small .cpp file that includes the REAL sketch and says
// which sketch function handles each recorded input stream:
//
//     #include <rb_replay.h>
//     #include "../my_sketch.ino"
//
//     int main(int argc, char** argv) {
//       return rbreplay::main(argc, argv, [] {
//         rbreplay::onBytes("mic", [](const std::vector<uint8_t>& b) { onSample(b[0]); });
//       });
//     }
//
// Build (from the replay32 folder, one line):
//     g++ -std=gnu++17 -O2 -ffp-contract=off -DRB_HOST -Isrc -Ihost
//         path/to/replay/driver.cpp host/rb_host.cpp -o my_replay
//
// Run:
//     my_replay [--knob NAME=VALUE]... [--out FILE] [--label L] TAPE
//     my_replay --list-knobs
//
// The output is a tape too: "@rb" lines with everything the sketch recorded
// during the replay (its decisions, notes) except the input streams it was
// fed.  The first lines say which tape, label and knob values produced it.
//
// Built with -DRB_DEVICE_SIM instead, the same driver runs the sketch as if
// it were on the board (RB_ON_DEVICE is 1): the handlers set pin values
// (rbhost::setAnalogIn ...) and the whole serial output is written, exactly
// like a serial log captured from a real board.  Useful to produce test
// tapes and to check the record -> replay round trip.
#pragma once
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "Arduino.h"
#include "rb_host.h"
#include <replay32.h>

void setup();
void loop();

namespace rbreplay {

struct Options {
  std::string tape;
  std::string out = "-";
  std::string label;
  std::string log;           // non-@rb serial lines go here (replay mode)
  uint64_t    tailMs = 3000; // keep running this long after the last input
  bool        quiet = false;
  std::vector<std::pair<std::string, std::string>> knobs;
};

// FILE*-backed Print for the output tape.
class FilePrint : public Print {
 public:
  explicit FilePrint(FILE* f) : f_(f) {}
  using Print::write;
  size_t write(uint8_t c) override { return fputc(c, f_) == EOF ? 0 : 1; }
  size_t write(const uint8_t* b, size_t n) override { return fwrite(b, 1, n, f_); }

 private:
  FILE* f_;
};

inline std::set<std::string>& inputStreams() { static std::set<std::string> s; return s; }

inline rbhost::Recording& currentTape() { static rbhost::Recording r; return r; }
// The tape being replayed (valid inside the wiring function and after).  Use
// it to load state the board printed with rb::blob(), e.g.
//     auto it = rbreplay::tape().blobs.find("calib");
inline const rbhost::Recording& tape() { return currentTape(); }

// Register the handler for a recorded input stream.
inline void on(const std::string& stream, rbhost::Handler h) {
  inputStreams().insert(stream);
  rbhost::on(stream, std::move(h));
}
// Payload as text ("@rb t stream hello world" -> "hello world").
inline void onText(const std::string& stream, std::function<void(const std::string&)> f) {
  on(stream, [f](const rbhost::Event& e) { f(e.payload); });
}
// Payload as bytes (hex decoded).  Malformed payloads are skipped.
inline void onBytes(const std::string& stream, std::function<void(const std::vector<uint8_t>&)> f) {
  on(stream, [f](const rbhost::Event& e) {
    std::vector<uint8_t> b;
    if (rbhost::unhex(e.payload, b)) f(b);
  });
}

inline rb::Knob* findKnob(const std::string& name) {
  for (rb::Knob* k = rb::firstKnob(); k; k = k->next)
    if (name == k->name) return k;
  return nullptr;
}

inline void listKnobs(FILE* f) {
  fprintf(f, "{\"knobs\": [");
  bool first = true;
  for (rb::Knob* k = rb::firstKnob(); k; k = k->next) {
    fprintf(f, "%s\n  {\"name\": \"%s\", \"type\": \"%s\", \"kind\": \"%c\", \"default\": %.9g, "
               "\"value\": %.9g, \"min\": %.9g, \"max\": %.9g}",
            first ? "" : ",", k->name, k->type, k->kind, k->def, k->get(), (double)k->lo, (double)k->hi);
    first = false;
  }
  fprintf(f, "\n]}\n");
}

inline void usage(const char* prog) {
  fprintf(stderr,
          "usage: %s [--knob NAME=VALUE]... [--out FILE] [--label L] [--log FILE]\n"
          "          [--tail-ms N] [--quiet] TAPE\n"
          "       %s --list-knobs\n",
          prog, prog);
}

inline int main(int argc, char** argv, const std::function<void()>& wire) {
#if defined(RB_DEVICE_SIM)
  const bool sim = true;
#else
  const bool sim = false;
#endif
  Options o;
  for (int i = 1; i < argc; i++) {
    std::string a = argv[i];
    auto need = [&](const char* what) -> std::string {
      if (i + 1 >= argc) { fprintf(stderr, "%s needs %s\n", a.c_str(), what); usage(argv[0]); exit(2); }
      return argv[++i];
    };
    if (a == "--list-knobs") { listKnobs(stdout); return 0; }
    else if (a == "--knob" || a == "-k") {
      std::string kv = need("NAME=VALUE");
      size_t eq = kv.find('=');
      if (eq == std::string::npos) { fprintf(stderr, "--knob wants NAME=VALUE, got '%s'\n", kv.c_str()); return 2; }
      o.knobs.push_back({kv.substr(0, eq), kv.substr(eq + 1)});
    }
    else if (a == "--out" || a == "-o") o.out = need("a file");
    else if (a == "--label") o.label = need("a label");
    else if (a == "--log") o.log = need("a file");
    else if (a == "--tail-ms") o.tailMs = strtoull(need("a number").c_str(), nullptr, 10);
    else if (a == "--quiet" || a == "-q") o.quiet = true;
    else if (a == "--help" || a == "-h") { usage(argv[0]); return 0; }
    else if (!a.empty() && a[0] == '-') { fprintf(stderr, "unknown option %s\n", a.c_str()); usage(argv[0]); return 2; }
    else if (o.tape.empty()) o.tape = a;
    else { fprintf(stderr, "only one tape per run (got '%s' and '%s')\n", o.tape.c_str(), a.c_str()); return 2; }
  }
  if (o.tape.empty()) { usage(argv[0]); return 2; }

  for (auto& kv : o.knobs) {
    rb::Knob* k = findKnob(kv.first);
    if (!k) {
      fprintf(stderr, "unknown knob '%s' (see --list-knobs)\n", kv.first.c_str());
      return 2;
    }
    std::string v = kv.second;
    double x;
    if (v == "true" || v == "on") x = 1;
    else if (v == "false" || v == "off") x = 0;
    else {
      char* end = nullptr;
      errno = 0;
      x = strtod(v.c_str(), &end);
      if (end == v.c_str() || *end || errno) {
        fprintf(stderr, "knob %s: '%s' is not a number\n", kv.first.c_str(), v.c_str());
        return 2;
      }
    }
    if (x < k->lo || x > k->hi)
      fprintf(stderr, "warning: %s=%s is outside its range [%g, %g]\n", k->name, v.c_str(),
              (double)k->lo, (double)k->hi);
    k->set(x);
  }

  rbhost::Recording& rec = currentTape();
  try {
    rec = rbhost::readRecording(o.tape);
  } catch (const std::exception& e) {
    fprintf(stderr, "%s\n", e.what());
    return 1;
  }

  FILE* out = o.out == "-" ? stdout : fopen(o.out.c_str(), "wb");
  if (!out) { fprintf(stderr, "cannot write %s\n", o.out.c_str()); return 1; }
  FILE* log = o.log.empty() ? nullptr : fopen(o.log.c_str(), "wb");
  FilePrint outp(out);

  wire();

  // Everything the sketch prints arrives here, one line at a time.
  Serial.onLine = [&](const std::string& line) {
    if (sim) {                       // a device's serial log: keep it all
      fwrite(line.data(), 1, line.size(), out);
      fputc('\n', out);
      return;
    }
    size_t at = line.find("@rb ");
    if (at == std::string::npos) {
      if (log) { fwrite(line.data(), 1, line.size(), log); fputc('\n', log); }
      return;
    }
    // "@rb <t> <stream> ...": drop the inputs we are feeding back in.
    size_t s1 = line.find(' ', at + 4);
    size_t s2 = s1 == std::string::npos ? s1 : line.find(' ', s1 + 1);
    if (s1 != std::string::npos) {
      std::string stream = line.substr(s1 + 1, s2 == std::string::npos ? std::string::npos : s2 - s1 - 1);
      if (inputStreams().count(stream)) return;
    }
    fwrite(line.data() + at, 1, line.size() - at, out);
    fputc('\n', out);
  };

  if (!sim) {
    // The tape path goes last: it may contain spaces.
    fprintf(out, "@rb 0 meta replay label=%s tape=%s\n", o.label.empty() ? "-" : o.label.c_str(),
            o.tape.c_str());
    rb::printKnobs(outp);
  }

  std::vector<rbhost::Event> feed;
  std::map<std::string, uint64_t> fed;
  for (auto& e : rec.events)
    if (inputStreams().count(e.stream)) { feed.push_back(e); fed[e.stream]++; }
  if (feed.empty()) {
    fprintf(stderr, "warning: %s has no events for the driver's streams (", o.tape.c_str());
    bool first = true;
    for (auto& s : inputStreams()) { fprintf(stderr, "%s%s", first ? "" : ", ", s.c_str()); first = false; }
    fprintf(stderr, ")\n");
  }
  rbhost::schedule(feed);

  auto t0 = std::chrono::steady_clock::now();
  if (!sim) rb::start();
  setup();
  auto drain = [] { while (rb::flush(Serial)) {} };
  rbhost::run(loop, drain, o.tailMs);
  drain();
  Serial.flushPartialLine();
  if (!sim) fprintf(out, "@rb %llu end\n", (unsigned long long)rbhost::now());
  double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();

  if (!o.quiet) {
    fprintf(stderr, "%s: %.1f s of tape in %.0f ms (", o.tape.c_str(), rbhost::now() / 1000.0, ms);
    bool first = true;
    for (auto& kv : fed) {
      fprintf(stderr, "%s%s %llu", first ? "" : ", ", kv.first.c_str(), (unsigned long long)kv.second);
      first = false;
    }
    fprintf(stderr, ")\n");
    if (rec.dropped)
      fprintf(stderr, "warning: the device dropped %llu events while recording; the replay is incomplete\n",
              (unsigned long long)rec.dropped);
  }
  if (out != stdout) fclose(out);
  if (log) fclose(log);
  return 0;
}

}  // namespace rbreplay
