# Contributing

Thanks for helping. Useful contributions, roughly in order:

1. **Host shims** for core APIs the replay does not have yet (Wire, SPI,
   WiFi, BLE, more of ESP-IDF). Keep them inert (no real I/O) and
   deterministic.
2. **Examples** from other kinds of projects (gesture, radio, protocol,
   state mode), with small tapes.
3. Fixes to the tools, with a test in `tests/selftest.py`.

Before sending a change:

```sh
make test                                  # Linux/macOS/MSYS2
python3 tests/selftest.py --strict-tapes   # if you touched the sketch or the generator
```

Rules of thumb:

- `src/` is header-only and must compile on AVR (no STL) and ESP32.
- `tools/` is Python 3.9+ standard library only.
- If you change the example sketch or `demo/make_tapes.py`, run
  `make tapes` and commit the regenerated tapes.
- Keep tapes small; never commit tapes with personal data (names, Wi-Fi
  credentials, device addresses) in their text lines.
