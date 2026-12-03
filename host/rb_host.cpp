// replaybench host runtime — see rb_host.h.
#include "rb_host.h"

#include <algorithm>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <stdexcept>

#include "Arduino.h"
#include "Preferences.h"
#include "nvs.h"

// ── globals the shim headers declare ─────────────────────────────────
HardwareSerial Serial("Serial");
HardwareSerial Serial1("Serial1");
EspClass ESP;

namespace rbhost {

std::map<std::string, NvsNamespace>& nvsStore() {
  static std::map<std::string, NvsNamespace> s;
  return s;
}

namespace {
uint64_t g_now = 0;
std::vector<Event> g_queue;
size_t g_next = 0;
bool g_delivering = false;
std::map<std::string, Handler> g_handlers;
std::map<std::string, uint64_t> g_unhandled;
uint32_t g_rand = 0x2545F491u;

void deliverOne(const Event& e) {
  auto it = g_handlers.find(e.stream);
  if (it == g_handlers.end()) {
    g_unhandled[e.stream]++;
    return;
  }
  it->second(e);
}
}  // namespace

uint64_t now() { return g_now; }
void setNow(uint64_t t) { g_now = t; }

void on(const std::string& stream, Handler h) { g_handlers[stream] = std::move(h); }

void schedule(std::vector<Event> events) {
  std::stable_sort(events.begin(), events.end(),
                   [](const Event& a, const Event& b) { return a.t < b.t; });
  g_queue = std::move(events);
  g_next = 0;
}

size_t pendingEvents() { return g_queue.size() - g_next; }

uint64_t nextEventTime() {
  return g_next < g_queue.size() ? g_queue[g_next].t : UINT64_MAX;
}

const std::map<std::string, uint64_t>& unhandled() { return g_unhandled; }

void deliverDue() {
  if (g_delivering) return;
  g_delivering = true;
  while (g_next < g_queue.size() && g_queue[g_next].t <= g_now) {
    const Event& e = g_queue[g_next++];
    deliverOne(e);
  }
  g_delivering = false;
}

void advance(uint64_t ms) {
  const uint64_t target = g_now + ms;
  deliverDue();
  while (true) {
    uint64_t nt = nextEventTime();
    if (nt > target || g_delivering) break;
    if (nt > g_now) g_now = nt;
    deliverDue();
  }
  g_now = target;
  deliverDue();
}

void run(void (*loopFn)(), const std::function<void()>& afterLoop, uint64_t tailMs) {
  uint64_t end = 0;
  bool haveEnd = false;
  while (true) {
    if (!haveEnd && pendingEvents() == 0) {
      end = g_now + tailMs;
      haveEnd = true;
    }
    if (haveEnd && g_now >= end) break;
    deliverDue();
    const uint64_t before = g_now;
    loopFn();
    if (afterLoop) afterLoop();
    if (g_now == before) g_now += 1;
  }
}

// ── recording reader ─────────────────────────────────────────────────
bool unhex(const std::string& hex, std::vector<uint8_t>& out) {
  out.clear();
  if (hex.size() % 2) return false;
  auto nib = [](char c) -> int {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
  };
  out.reserve(hex.size() / 2);
  for (size_t i = 0; i < hex.size(); i += 2) {
    int hi = nib(hex[i]), lo = nib(hex[i + 1]);
    if (hi < 0 || lo < 0) return false;
    out.push_back((uint8_t)((hi << 4) | lo));
  }
  return true;
}

Recording readRecording(const std::string& path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) throw std::runtime_error("cannot open recording: " + path);
  Recording rec;
  std::string line;
  uint64_t lastT = 0;
  int lineNo = 0;
  // A blob can be sent more than once (a device may repeat its header).  The
  // FIRST copy is kept: it is the state the recording starts from.  A chunk at
  // offset 0 for a name already seen starts a later copy, which is skipped.
  std::map<std::string, bool> blobClosed;
  while (std::getline(in, line)) {
    lineNo++;
    while (!line.empty() && (line.back() == '\r' || line.back() == '\n')) line.pop_back();
    // A record can follow other text on the same line when two writers
    // interleave on the device; find the marker anywhere.
    size_t at = line.find("@rb ");
    if (at == std::string::npos) {
      rec.text.push_back({lastT, line});
      continue;
    }
    if (at > 0) rec.text.push_back({lastT, line.substr(0, at)});
    std::istringstream ss(line.substr(at + 4));
    unsigned long long t = 0;
    std::string stream;
    if (!(ss >> t >> stream)) continue;          // malformed / cut-off line
    std::string payload;
    std::getline(ss, payload);
    if (!payload.empty() && payload[0] == ' ') payload.erase(0, 1);
    lastT = t;
    if (stream == "blob") {
      std::istringstream bs(payload);
      std::string name, hex;
      size_t off = 0;
      if (!(bs >> name >> off)) continue;
      bs >> hex;
      std::vector<uint8_t> b;
      if (!unhex(hex, b)) continue;
      if (off == 0 && rec.blobs.count(name)) {
        blobClosed[name] = true;          // a later copy starts
        rec.blobsLast[name].clear();
      }
      auto put = [&](std::vector<uint8_t>& dst) {
        if (dst.size() < off + b.size()) dst.resize(off + b.size());
        std::copy(b.begin(), b.end(), dst.begin() + (long)off);
      };
      if (!blobClosed[name]) put(rec.blobs[name]);
      put(rec.blobsLast[name]);
      continue;
    }
    if (stream == "drop") rec.dropped += std::strtoull(payload.c_str(), nullptr, 10);
    Event e;
    e.t = t;
    e.stream = stream;
    e.payload = payload;
    e.line = lineNo;
    rec.events.push_back(std::move(e));
  }
  return rec;
}

}  // namespace rbhost

// ── Arduino core functions on the replay clock ───────────────────────
unsigned long millis() { return (unsigned long)rbhost::now(); }
unsigned long micros() { return (unsigned long)(rbhost::now() * 1000ULL); }
void delay(unsigned long ms) { rbhost::advance(ms); }
void delayMicroseconds(unsigned int) {}
void yield() { rbhost::deliverDue(); }

long map(long x, long in_min, long in_max, long out_min, long out_max) {
  const long run = in_max - in_min;
  if (run == 0) return -1;
  return (x - in_min) * (out_max - out_min) / run + out_min;
}

long random(long howbig) {
  if (howbig <= 0) return 0;
  rbhost::g_rand ^= rbhost::g_rand << 13;
  rbhost::g_rand ^= rbhost::g_rand >> 17;
  rbhost::g_rand ^= rbhost::g_rand << 5;
  return (long)(rbhost::g_rand % (uint32_t)howbig);
}
long random(long howsmall, long howbig) {
  if (howsmall >= howbig) return howsmall;
  return random(howbig - howsmall) + howsmall;
}
void randomSeed(unsigned long seed) { if (seed) rbhost::g_rand = (uint32_t)seed; }

namespace rbhost {
namespace {
int g_din[256];
bool g_dinSet[256];
int g_ain[256];
int g_dout[256];
bool g_pinsInit = false;
void pinsInit() {
  if (g_pinsInit) return;
  g_pinsInit = true;
  for (int i = 0; i < 256; i++) { g_din[i] = LOW; g_dinSet[i] = false; g_ain[i] = 0; g_dout[i] = -1; }
}
}  // namespace
void setDigitalIn(uint8_t pin, int level) { pinsInit(); g_din[pin] = level ? HIGH : LOW; g_dinSet[pin] = true; }
void setAnalogIn(uint8_t pin, int value) { pinsInit(); g_ain[pin] = value; }
int digitalOut(uint8_t pin) { pinsInit(); return g_dout[pin]; }
}  // namespace rbhost

void pinMode(uint8_t pin, uint8_t mode) {
  rbhost::pinsInit();
  if (!rbhost::g_dinSet[pin]) rbhost::g_din[pin] = mode == INPUT_PULLUP ? HIGH : LOW;
}
void digitalWrite(uint8_t pin, uint8_t val) { rbhost::pinsInit(); rbhost::g_dout[pin] = val ? HIGH : LOW; }
int digitalRead(uint8_t pin) { rbhost::pinsInit(); return rbhost::g_din[pin]; }
int analogRead(uint8_t pin) { rbhost::pinsInit(); return rbhost::g_ain[pin]; }
void analogWrite(uint8_t, int) {}

esp_err_t nvs_get_stats(const char*, nvs_stats_t* st) {
  if (!st) return ESP_FAIL;
  size_t used = 0;
  for (auto& ns : rbhost::nvsStore())
    for (auto& kv : ns.second) used += 1 + (kv.second.size() + 31) / 32;
  st->used_entries = used;
  st->total_entries = 630;
  st->free_entries = used < 630 ? 630 - used : 0;
  st->namespace_count = rbhost::nvsStore().size();
  return ESP_OK;
}
