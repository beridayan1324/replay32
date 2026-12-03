// replaybench host runtime: virtual clock, recorded-event scheduler, pin
// state and the tape reader.  Used by a per-project replay driver that
// #includes the sketch and maps each recorded stream to the sketch function
// that handled it on the device (see rb_replay.h and ../README.md).
#pragma once
#include <cstdint>
#include <functional>
#include <map>
#include <string>
#include <vector>

namespace rbhost {

// One "@rb <t> <stream> <payload>" record.
struct Event {
  uint64_t    t = 0;
  std::string stream;
  std::string payload;
  int         line = 0;     // line number in the recording file (diagnostics)
};

// A non-@rb log line, stamped with the time of the last @rb record before it.
struct TextLine {
  uint64_t    t = 0;
  std::string text;
};

struct Recording {
  std::vector<Event>    events;   // every record except blobs, file order
  std::map<std::string, std::vector<uint8_t>> blobs;     // first copy of each blob (state at the start)
  std::map<std::string, std::vector<uint8_t>> blobsLast; // last copy (e.g. a model trained during the session)
  std::vector<TextLine> text;     // the rest of the log
  uint64_t              dropped = 0;   // events the device lost ("drop" records)
};

// Parse a serial log that contains @rb lines (other lines are kept as text).
// Throws std::runtime_error when the file cannot be read.
Recording readRecording(const std::string& path);

// Hex helpers.  unhex() returns false on malformed input.
bool unhex(const std::string& hex, std::vector<uint8_t>& out);

// ── clock ────────────────────────────────────────────────────────────
uint64_t now();
void     setNow(uint64_t t);

// ── scheduling ───────────────────────────────────────────────────────
using Handler = std::function<void(const Event&)>;

// Register the handler for a stream.  Events of streams without a handler
// are counted (see unhandled()) and skipped.
void on(const std::string& stream, Handler h);

// Queue events for delivery (stable-sorted by time).
void schedule(std::vector<Event> events);

// Deliver every queued event with t <= now().  Re-entrant calls are ignored.
void deliverDue();

// Advance the clock by `ms`, delivering events in time order on the way
// (this is what delay() does).
void advance(uint64_t ms);

size_t   pendingEvents();
uint64_t nextEventTime();     // UINT64_MAX when the queue is empty
const std::map<std::string, uint64_t>& unhandled();

// Run a sketch's loop until every event is delivered and `tailMs` more has
// elapsed.  After each loop() call `afterLoop` (may be empty) runs — the
// driver uses it to observe outputs.  A loop() call that does not advance the
// clock itself costs 1 ms of virtual time.
void run(void (*loopFn)(), const std::function<void()>& afterLoop, uint64_t tailMs);

// ── pins ─────────────────────────────────────────────────────────────
// What digitalRead()/analogRead() return.  A pin set to INPUT_PULLUP reads
// HIGH until the driver sets it.
void setDigitalIn(uint8_t pin, int level);
void setAnalogIn(uint8_t pin, int value);
// Last value the sketch wrote with digitalWrite() (-1: never written).
int  digitalOut(uint8_t pin);

}  // namespace rbhost
