// replaybench host shim — the subset of the Arduino / ESP32 core a sketch
// needs to compile and run on a PC.  Time is virtual: millis() is the replay
// clock and delay() advances it, delivering any recorded events that fall
// inside the delay (on the device those callbacks run concurrently).
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <functional>
#include <string>
#include <math.h>
#include <stdint.h>
#include <string.h>

#include "esp_err.h"

using std::max;
using std::min;

typedef bool    boolean;
typedef uint8_t byte;

#define PI          3.1415926535897932384626433832795
#define HALF_PI     1.5707963267948966192313216916398
#define TWO_PI      6.283185307179586476925286766559
#define DEG_TO_RAD  0.017453292519943295769236907684886
#define RAD_TO_DEG  57.295779513082320876798154814105

#define HIGH 1
#define LOW  0
#define INPUT        0x01
#define OUTPUT       0x03
#define INPUT_PULLUP 0x05
#define INPUT_PULLDOWN 0x09
#define CHANGE  0x01
#define FALLING 0x02
#define RISING  0x03

// Analog pin numbers and the usual LED pin, as on an Uno.
#define A0 14
#define A1 15
#define A2 16
#define A3 17
#define A4 18
#define A5 19
#ifndef LED_BUILTIN
#define LED_BUILTIN 13
#endif
#define DEC 10
#define HEX 16

#define SERIAL_8N1 0x800001c

#define IRAM_ATTR
#define F(s) (s)

#ifndef constrain
#define constrain(amt, low, high) ((amt) < (low) ? (low) : ((amt) > (high) ? (high) : (amt)))
#endif

// ── time (replay clock, see rb_host.cpp) ─────────────────────────────
unsigned long millis();
unsigned long micros();
void delay(unsigned long ms);
void delayMicroseconds(unsigned int us);
void yield();

// ── misc core ────────────────────────────────────────────────────────
long map(long x, long in_min, long in_max, long out_min, long out_max);
long random(long howbig);
long random(long howsmall, long howbig);
void randomSeed(unsigned long seed);
void pinMode(uint8_t pin, uint8_t mode);
void digitalWrite(uint8_t pin, uint8_t val);
int  digitalRead(uint8_t pin);
void analogWrite(uint8_t pin, int value);
int  analogRead(uint8_t pin);
inline void analogReadResolution(int) {}
inline void attachInterrupt(uint8_t, void (*)(), int) {}
inline void detachInterrupt(uint8_t) {}
inline uint8_t digitalPinToInterrupt(uint8_t p) { return p; }
// Pin values are set by the replay driver (rbhost::setDigitalIn / setAnalogIn);
// what the sketch writes can be read back with rbhost::digitalOut().
inline void noInterrupts() {}
inline void interrupts() {}

// ── FreeRTOS critical sections (single-threaded on the host) ─────────
typedef struct { int unused; } portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED {0}
#define portENTER_CRITICAL(m)     ((void)(m))
#define portEXIT_CRITICAL(m)      ((void)(m))
#define portENTER_CRITICAL_ISR(m) ((void)(m))
#define portEXIT_CRITICAL_ISR(m)  ((void)(m))

// ── String (thin std::string wrapper) ────────────────────────────────
class String {
 public:
  String() {}
  String(const char* c) : s_(c ? c : "") {}
  String(const char* c, size_t n) : s_(c, n) {}
  String(const std::string& x) : s_(x) {}
  explicit String(int v) : s_(std::to_string(v)) {}
  explicit String(unsigned v) : s_(std::to_string(v)) {}
  explicit String(long v) : s_(std::to_string(v)) {}
  explicit String(unsigned long v) : s_(std::to_string(v)) {}
  const char* c_str() const { return s_.c_str(); }
  unsigned int length() const { return (unsigned)s_.size(); }
  bool isEmpty() const { return s_.empty(); }
  char operator[](unsigned i) const { return i < s_.size() ? s_[i] : 0; }
  bool operator==(const char* o) const { return s_ == (o ? o : ""); }
  bool operator==(const String& o) const { return s_ == o.s_; }
  bool operator!=(const char* o) const { return !(*this == o); }
  bool operator!=(const String& o) const { return !(*this == o); }
  String& operator+=(const String& o) { s_ += o.s_; return *this; }
  String& operator+=(const char* o) { s_ += (o ? o : ""); return *this; }
  String& operator+=(char c) { s_ += c; return *this; }
  friend String operator+(String a, const String& b) { a += b; return a; }
  friend String operator+(String a, const char* b) { a += b; return a; }
  const std::string& str() const { return s_; }

 private:
  std::string s_;
};

// ── Print / Serial ───────────────────────────────────────────────────
class Print {
 public:
  virtual ~Print() {}
  virtual size_t write(uint8_t c) = 0;
  virtual size_t write(const uint8_t* b, size_t n) {
    size_t k = 0;
    while (n--) k += write(*b++);
    return k;
  }
  size_t write(const char* s) { return s ? write((const uint8_t*)s, strlen(s)) : 0; }
  size_t write(const char* s, size_t n) { return write((const uint8_t*)s, n); }

  size_t print(const char* s) { return write(s); }
  size_t print(const String& s) { return write(s.c_str()); }
  size_t print(char c) { return write((uint8_t)c); }
  size_t print(int v, int base = DEC) { return printNum((long)v, base); }
  size_t print(unsigned v, int base = DEC) { return printUNum((unsigned long)v, base); }
  size_t print(long v, int base = DEC) { return printNum(v, base); }
  size_t print(unsigned long v, int base = DEC) { return printUNum(v, base); }
  size_t print(double v, int digits = 2) { return printf("%.*f", digits, v); }

  size_t println() { return write("\r\n"); }
  template <typename T> size_t println(T v) { size_t n = print(v); return n + println(); }
  template <typename T> size_t println(T v, int f) { size_t n = print(v, f); return n + println(); }

  __attribute__((format(printf, 2, 3))) size_t printf(const char* fmt, ...) {
    char stackBuf[256];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(stackBuf, sizeof(stackBuf), fmt, ap);
    va_end(ap);
    if (n < 0) return 0;
    if ((size_t)n < sizeof(stackBuf)) return write((const uint8_t*)stackBuf, (size_t)n);
    std::string big((size_t)n + 1, '\0');
    va_start(ap, fmt);
    vsnprintf(&big[0], big.size(), fmt, ap);
    va_end(ap);
    return write((const uint8_t*)big.data(), (size_t)n);
  }

 private:
  size_t printNum(long v, int base) {
    return base == HEX ? printf("%lX", (unsigned long)v) : printf("%ld", v);
  }
  size_t printUNum(unsigned long v, int base) {
    return base == HEX ? printf("%lX", v) : printf("%lu", v);
  }
};

// A serial port: output is split into lines and handed to `onLine`
// (installed by the replay driver); input comes from `feed()`.
class HardwareSerial : public Print {
 public:
  using LineSink = std::function<void(const std::string&)>;
  explicit HardwareSerial(const char* name) : name_(name) {}

  void begin(unsigned long, uint32_t = SERIAL_8N1, int8_t = -1, int8_t = -1) {}
  void end() {}
  void flush() {}
  void setTimeout(unsigned long) {}
  operator bool() const { return true; }

  int available() { return (int)rx_.size(); }
  int peek() { return rx_.empty() ? -1 : rx_.front(); }
  int read() {
    if (rx_.empty()) return -1;
    int c = rx_.front();
    rx_.pop_front();
    return c;
  }

  using Print::write;
  size_t write(uint8_t c) override {
    if (c == '\n') {
      if (!line_.empty() && line_.back() == '\r') line_.pop_back();
      if (onLine) onLine(line_);
      line_.clear();
    } else {
      line_ += (char)c;
    }
    return 1;
  }

  // Host side.
  void feed(const std::string& s) { for (char c : s) rx_.push_back((uint8_t)c); }
  void flushPartialLine() { if (!line_.empty()) { if (onLine) onLine(line_); line_.clear(); } }
  const char* name() const { return name_; }
  LineSink onLine;

 private:
  const char* name_;
  std::deque<uint8_t> rx_;
  std::string line_;
};

extern HardwareSerial Serial;
extern HardwareSerial Serial1;

// ── ESP object ───────────────────────────────────────────────────────
struct EspClass {
  uint32_t getFreeHeap() { return 180 * 1024; }
  uint32_t getMinFreeHeap() { return 175 * 1024; }
  uint32_t getHeapSize() { return 300 * 1024; }
  void restart() {}
};
extern EspClass ESP;
