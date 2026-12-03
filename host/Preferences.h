// replaybench host shim — ESP32 Preferences (NVS) backed by an in-memory store.
//
// The store is global, so values written by one Preferences object are seen
// by the next (as on the device).  A replay driver preloads it — e.g. with a
// trained model captured in the recording — before calling setup().
// Semantics follow arduino-esp32: begin(ns, readOnly=true) fails for a
// namespace that does not exist; getBytes() returns 0 when the buffer is too
// small; missing keys return the default.
#pragma once
#include <cstdint>
#include <cstring>
#include <map>
#include <string>
#include <vector>

namespace rbhost {
using NvsNamespace = std::map<std::string, std::vector<uint8_t>>;
std::map<std::string, NvsNamespace>& nvsStore();
}  // namespace rbhost

class Preferences {
 public:
  bool begin(const char* name, bool readOnly = false, const char* = nullptr) {
    auto& st = rbhost::nvsStore();
    if (readOnly && st.find(name) == st.end()) return false;
    ns_ = &st[name];
    ro_ = readOnly;
    return true;
  }
  void end() { ns_ = nullptr; }
  bool clear() { if (!ns_ || ro_) return false; ns_->clear(); return true; }
  bool remove(const char* key) { if (!ns_ || ro_) return false; return ns_->erase(key) > 0; }
  bool isKey(const char* key) { return ns_ && ns_->count(key); }

  size_t putBytes(const char* key, const void* v, size_t len) { return put(key, v, len); }
  size_t putUChar(const char* key, uint8_t v) { return put(key, &v, sizeof(v)); }
  size_t putUShort(const char* key, uint16_t v) { return put(key, &v, sizeof(v)); }
  size_t putUInt(const char* key, uint32_t v) { return put(key, &v, sizeof(v)); }
  size_t putInt(const char* key, int32_t v) { return put(key, &v, sizeof(v)); }
  size_t putFloat(const char* key, float v) { return put(key, &v, sizeof(v)); }
  size_t putBool(const char* key, bool v) { uint8_t b = v ? 1 : 0; return put(key, &b, 1); }

  size_t getBytesLength(const char* key) {
    const std::vector<uint8_t>* v = find(key);
    return v ? v->size() : 0;
  }
  size_t getBytes(const char* key, void* buf, size_t maxLen) {
    const std::vector<uint8_t>* v = find(key);
    if (!v || v->empty() || !buf || !maxLen) return v ? v->size() : 0;
    if (v->size() > maxLen) return 0;
    memcpy(buf, v->data(), v->size());
    return v->size();
  }
  uint8_t  getUChar(const char* key, uint8_t def = 0) { return get<uint8_t>(key, def); }
  uint16_t getUShort(const char* key, uint16_t def = 0) { return get<uint16_t>(key, def); }
  uint32_t getUInt(const char* key, uint32_t def = 0) { return get<uint32_t>(key, def); }
  int32_t  getInt(const char* key, int32_t def = 0) { return get<int32_t>(key, def); }
  float    getFloat(const char* key, float def = 0) { return get<float>(key, def); }
  bool     getBool(const char* key, bool def = false) { return get<uint8_t>(key, def ? 1 : 0) != 0; }

 private:
  size_t put(const char* key, const void* v, size_t len) {
    if (!ns_ || ro_) return 0;
    const uint8_t* b = (const uint8_t*)v;
    (*ns_)[key] = std::vector<uint8_t>(b, b + len);
    return len;
  }
  const std::vector<uint8_t>* find(const char* key) const {
    if (!ns_) return nullptr;
    auto it = ns_->find(key);
    return it == ns_->end() ? nullptr : &it->second;
  }
  template <typename T> T get(const char* key, T def) {
    const std::vector<uint8_t>* v = find(key);
    if (!v || v->size() != sizeof(T)) return def;
    T out;
    memcpy(&out, v->data(), sizeof(T));
    return out;
  }
  rbhost::NvsNamespace* ns_ = nullptr;
  bool ro_ = false;
};
