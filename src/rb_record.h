// replaybench: firmware recorder (Arduino, header-only)
//
// Records the inputs a sketch receives (sensor samples, radio packets, button
// presses, serial commands) and the decisions it makes, with their millis()
// timestamps.  The saved serial log is a "tape": the same sketch code can be
// replayed on a PC from it, see ../README.md.
//
// Every event becomes one text line on the Print you flush to (usually Serial):
//
//     @rb <t_ms> <stream> <payload>
//
// payload is hex for rb::bytes() and plain text for rb::text().  Any other
// log lines may be interleaved; the replay tools only read lines that contain
// "@rb ".
//
// Thread/ISR safety: rb::bytes()/rb::text() only copy into a fixed queue and
// may be called from callbacks, other tasks or (non-ESP) ISRs.  rb::flush()
// prints the queue and must run from loop().  When the queue is full new
// events are dropped and the next flush prints "@rb <t> drop <n>", so a
// replay can tell that its input is incomplete.
//
// Minimal use:
//     #include <replaybench.h>
//     void onSample(uint8_t v) { ... your logic ... }
//     void setup() { Serial.begin(115200); rb::start(); }
//     void loop()  {
//       uint8_t v = readSensor();
//       rb::bytes("mic", &v, 1);        // record the input at the seam
//       onSample(v);                    // the logic the replay will call
//       rb::flush(Serial);
//     }
//
// Stream names must be string literals (only the pointer is stored) and must
// not contain spaces.
#pragma once
#include <Arduino.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#if defined(__AVR__)            // 2 KB of RAM: keep the queue small
#ifndef RB_QUEUE_LEN
#define RB_QUEUE_LEN 12
#endif
#ifndef RB_PAYLOAD_MAX
#define RB_PAYLOAD_MAX 16
#endif
#endif

#ifndef RB_QUEUE_LEN
#define RB_QUEUE_LEN 384       // events buffered between flushes
#endif
#ifndef RB_PAYLOAD_MAX
#define RB_PAYLOAD_MAX 24      // bytes (or text chars) kept per event
#endif
#ifndef RB_FLUSH_MAX
#define RB_FLUSH_MAX 96        // events printed per flush() call (bounds loop time)
#endif

namespace rb {

struct Event {
  uint32_t    t;
  const char* stream;
  uint8_t     len;
  bool        text;
  uint8_t     data[RB_PAYLOAD_MAX];
};

struct State {
  Event             q[RB_QUEUE_LEN];
  volatile uint16_t head = 0;      // next slot to write
  volatile uint16_t tail = 0;      // next slot to read
  volatile uint32_t dropped = 0;
  volatile bool     on = false;
#if defined(ESP_PLATFORM)
  portMUX_TYPE      mux = portMUX_INITIALIZER_UNLOCKED;
#endif
};

inline State& state() { static State s; return s; }

#if defined(ESP_PLATFORM)
inline void lock()   { portENTER_CRITICAL(&state().mux); }
inline void unlock() { portEXIT_CRITICAL(&state().mux); }
#else
inline void lock()   { noInterrupts(); }
inline void unlock() { interrupts(); }
#endif

inline bool enabled() { return state().on; }

// Start/stop recording.  Events recorded while stopped are ignored.
inline void start() { state().on = true; }
inline void stop()  { state().on = false; }

inline void push(const char* stream, const void* p, size_t n, bool text) {
  State& s = state();
  if (!s.on) return;
  if (n > RB_PAYLOAD_MAX) n = RB_PAYLOAD_MAX;
  const uint32_t t = (uint32_t)millis();
  lock();
  uint16_t next = (uint16_t)((s.head + 1) % RB_QUEUE_LEN);
  if (next == s.tail) {
    s.dropped++;
  } else {
    Event& e = s.q[s.head];
    e.t = t;
    e.stream = stream;
    e.len = (uint8_t)n;
    e.text = text;
    memcpy(e.data, p, n);
    s.head = next;
  }
  unlock();
}

// Record raw bytes (printed as hex).
inline void bytes(const char* stream, const void* p, size_t n) { push(stream, p, n, false); }

// Record a short formatted text payload (truncated to RB_PAYLOAD_MAX chars).
// Note: AVR's printf has no %f; print numbers as integers there.
inline void text(const char* stream, const char* fmt, ...)
    __attribute__((format(printf, 2, 3)));
inline void text(const char* stream, const char* fmt, ...) {
  if (!state().on) return;
  char buf[RB_PAYLOAD_MAX + 1];
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  if (n < 0) return;
  if (n > RB_PAYLOAD_MAX) n = RB_PAYLOAD_MAX;
  push(stream, buf, (size_t)n, true);
}

// Print queued events.  Call from loop() (never from a callback).  Returns
// the number of events printed (at most RB_FLUSH_MAX).
inline size_t flush(Print& out) {
  State& s = state();
  static const char hexd[] = "0123456789ABCDEF";
  lock();
  uint32_t d = s.dropped;
  s.dropped = 0;
  unlock();
  if (d) {
    char b[48];
    int n = snprintf(b, sizeof(b), "@rb %lu drop %lu\n",
                     (unsigned long)millis(), (unsigned long)d);
    out.write((const uint8_t*)b, (size_t)n);
  }
  size_t printed = 0;
  for (int k = 0; k < RB_FLUSH_MAX; k++) {
    Event e;
    lock();
    if (s.tail == s.head) { unlock(); break; }
    e = s.q[s.tail];
    s.tail = (uint16_t)((s.tail + 1) % RB_QUEUE_LEN);
    unlock();
    char line[32 + 2 * RB_PAYLOAD_MAX];
    int o = snprintf(line, sizeof(line), "@rb %lu %s ", (unsigned long)e.t, e.stream);
    if (o < 0) continue;
    if (e.text) {
      memcpy(line + o, e.data, e.len);
      o += e.len;
    } else {
      for (uint8_t i = 0; i < e.len; i++) {
        line[o++] = hexd[e.data[i] >> 4];
        line[o++] = hexd[e.data[i] & 15];
      }
    }
    line[o++] = '\n';
    out.write((const uint8_t*)line, (size_t)o);
    printed++;
  }
  return printed;
}

// Print a text event immediately (loop() context only; e.g. a header).
inline void now(Print& out, const char* stream, const char* fmt, ...)
    __attribute__((format(printf, 3, 4)));
inline void now(Print& out, const char* stream, const char* fmt, ...) {
  char buf[160];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  char line[200];
  int n = snprintf(line, sizeof(line), "@rb %lu %s %s\n",
                   (unsigned long)millis(), stream, buf);
  if (n <= 0) return;
  if (n >= (int)sizeof(line)) {          // truncated: keep the line terminated
    n = (int)sizeof(line) - 1;
    line[n - 1] = '\n';
  }
  out.write((const uint8_t*)line, (size_t)n);
}

// Print a binary blob immediately (loop() context only), e.g. calibration or
// a trained model the replay must start from.  Chunked lines:
//     @rb <t> blob <name> <offset> <hex>
// The replay reassembles them by name.
inline void blob(Print& out, const char* name, const void* p, size_t n) {
  static const char hexd[] = "0123456789ABCDEF";
  const uint8_t* b = (const uint8_t*)p;
  const size_t CH = 48;
  if (n == 0) {
    now(out, "blob", "%s 0 ", name);
    return;
  }
  for (size_t off = 0; off < n; off += CH) {
    size_t m = (n - off < CH) ? n - off : CH;
    char line[64 + 2 * 48];
    int o = snprintf(line, sizeof(line), "@rb %lu blob %s %u ",
                     (unsigned long)millis(), name, (unsigned)off);
    if (o < 0) return;
    for (size_t i = 0; i < m; i++) {
      line[o++] = hexd[b[off + i] >> 4];
      line[o++] = hexd[b[off + i] & 15];
    }
    line[o++] = '\n';
    out.write((const uint8_t*)line, (size_t)o);
  }
}

}  // namespace rb
