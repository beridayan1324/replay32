// replaybench: knobs (tunable constants)
//
//     RB_KNOB(float,    CLAP_THRESHOLD, 0.30, 0.04, 0.50);   // type, name, default, min, max
//     RB_KNOB(uint16_t, CLAP_WINDOW_MS, 800,  200,  1000);
//
// On the board a knob is a plain constant (`constexpr float CLAP_THRESHOLD =
// 0.30`), so the compiler folds it like any other.  In a PC replay (RB_HOST)
// it is a variable, and the replay can run with
//
//     replay --knob CLAP_THRESHOLD=0.22 tape.log
//
// without recompiling.  `replay --list-knobs` prints every knob with its
// range, which is how the tools (and an AI agent) find what may be tuned.
//
// Every knob is also kept in a small list (about 20 bytes of RAM each) so
// rb::printKnobs(Serial) can write the values the device runs with into the
// tape; a replay can then check it runs the same settings.  Define
// RB_NO_KNOB_LIST before including this header to drop the list on the board.
//
// Declare knobs at namespace scope (not inside functions or classes).  Do not
// use a knob where C++ needs a compile-time constant (array sizes, template
// arguments): on the PC it is a variable.
#pragma once
#include <Arduino.h>

namespace rb {

template <typename T> struct KnobKind;
template <> struct KnobKind<float>              { static const char k = 'f'; };
template <> struct KnobKind<double>             { static const char k = 'f'; };
template <> struct KnobKind<bool>               { static const char k = 'b'; };
template <> struct KnobKind<signed char>        { static const char k = 'i'; };
template <> struct KnobKind<short>              { static const char k = 'i'; };
template <> struct KnobKind<int>                { static const char k = 'i'; };
template <> struct KnobKind<long>               { static const char k = 'i'; };
template <> struct KnobKind<long long>          { static const char k = 'i'; };
template <> struct KnobKind<unsigned char>      { static const char k = 'u'; };
template <> struct KnobKind<unsigned short>     { static const char k = 'u'; };
template <> struct KnobKind<unsigned int>       { static const char k = 'u'; };
template <> struct KnobKind<unsigned long>      { static const char k = 'u'; };
template <> struct KnobKind<unsigned long long> { static const char k = 'u'; };

struct Knob {
  const char* name;
  const char* type;     // the C++ type as written, e.g. "uint16_t"
  const void* ptr;
  char        kind;     // 'f' float, 'i' signed, 'u' unsigned, 'b' bool
  uint8_t     size;
  float       lo, hi;
  double      def;
  Knob*       next;

  Knob(const char* n, const char* ty, const void* p, char k, uint8_t sz, float l, float h)
      : name(n), type(ty), ptr(p), kind(k), size(sz), lo(l), hi(h), def(0), next(nullptr) {
    def = get();
    // Append, so the list keeps declaration order.
    Knob** at = &head();
    while (*at) at = &(*at)->next;
    *at = this;
  }

  static Knob*& head() { static Knob* h = nullptr; return h; }

  double get() const {
    switch (kind) {
      case 'f': return size == sizeof(float) ? (double)*(const float*)ptr : (double)*(const double*)ptr;
      case 'b': return *(const bool*)ptr ? 1.0 : 0.0;
      case 'i':
        if (size == 1) return *(const int8_t*)ptr;
        if (size == 2) return *(const int16_t*)ptr;
        if (size == 4) return (double)*(const int32_t*)ptr;
        return (double)*(const int64_t*)ptr;
      default:
        if (size == 1) return *(const uint8_t*)ptr;
        if (size == 2) return *(const uint16_t*)ptr;
        if (size == 4) return (double)*(const uint32_t*)ptr;
        return (double)*(const uint64_t*)ptr;
    }
  }

#if defined(RB_HOST)
  // Host only: on the board the value is a constant.
  void set(double v) {
    void* p = const_cast<void*>(ptr);
    if (kind == 'f') {
      if (size == sizeof(float)) *(float*)p = (float)v; else *(double*)p = v;
      return;
    }
    if (kind == 'b') { *(bool*)p = v != 0; return; }
    const long long r = (long long)(v < 0 ? v - 0.5 : v + 0.5);
    switch (size) {
      case 1: *(uint8_t*)p = (uint8_t)r; break;
      case 2: *(uint16_t*)p = (uint16_t)r; break;
      case 4: *(uint32_t*)p = (uint32_t)r; break;
      default: *(uint64_t*)p = (uint64_t)r; break;
    }
  }
#endif

  void print(Print& out) const {
    out.print(name);
    out.print('=');
    if (kind == 'f') {
      out.print(get(), 4);
    } else if (kind == 'i') {
      out.print((long)get());
    } else {
      out.print((unsigned long)get());
    }
  }
};

inline Knob* firstKnob() { return Knob::head(); }

// Print "@rb <t> knobs NAME=VALUE ..." (loop()/setup() context only).
inline void printKnobs(Print& out) {
  out.print("@rb ");
  out.print((unsigned long)millis());
  out.print(" knobs");
  for (Knob* k = firstKnob(); k; k = k->next) {
    out.print(' ');
    k->print(out);
  }
  out.print('\n');
}

}  // namespace rb

#define RB_KNOB_CAT2(a, b) a##b
#define RB_KNOB_CAT(a, b) RB_KNOB_CAT2(a, b)

#if defined(RB_HOST)
#define RB_KNOB_STORAGE(T) T
#else
#define RB_KNOB_STORAGE(T) constexpr T
#endif

#if defined(RB_NO_KNOB_LIST) && !defined(RB_HOST)
#define RB_KNOB(T, name, def, lo, hi) constexpr T name = (T)(def)
#else
#define RB_KNOB(T, name, def, lo, hi)                                          \
  RB_KNOB_STORAGE(T) name = (T)(def);                                          \
  static ::rb::Knob RB_KNOB_CAT(rb_knob_, name)(#name, #T, &name,              \
      ::rb::KnobKind<T>::k, (uint8_t)sizeof(T), (float)(lo), (float)(hi))
#endif
