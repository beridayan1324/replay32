// clap_switch: clap twice to toggle a light.
//
// A complete replaybench example.  The board records what the microphone
// heard, what the sketch decided and what you meant; the PC replays this
// same file and tunes the four knobs below against those recordings.
//
// Hardware (any Arduino-compatible board):
//   - a sound sensor with an ENVELOPE output (e.g. SparkFun Sound Detector)
//     on ENV_PIN: it outputs how loud the room is, not the raw audio
//   - an LED or relay module on LIGHT_PIN
//   - a push button from BUTTON_PIN to GND (on ESP32 boards: the BOOT button)
//
// Recording a tape:
//   1. Upload, open a serial monitor at 115200 baud and save its output to a
//      file (e.g. `arduino-cli monitor -p PORT -c baudrate=115200 > living.tape`).
//   2. Live normally: talk, play music, cook.  Clap twice when you want the
//      light toggled.
//   3. Right after each double clap you MEANT, press the button (within about
//      two seconds).  Those presses are the truth the replay is scored on.
//   4. Optionally type "scene <text>" in the monitor ("scene music on") to
//      note what is going on; the notes show up in the error reports.
//
// Replaying and tuning: see README.md in this folder.

#include <replaybench.h>

// ── pins ─────────────────────────────────────────────────────────────
#ifndef ENV_PIN
#define ENV_PIN A0
#endif
#ifndef LIGHT_PIN
#ifdef LED_BUILTIN
#define LIGHT_PIN LED_BUILTIN
#else
#define LIGHT_PIN 2
#endif
#endif
#ifndef BUTTON_PIN
#if defined(CONFIG_IDF_TARGET_ESP32C3) || defined(CONFIG_IDF_TARGET_ESP32C6)
#define BUTTON_PIN 9          // BOOT button
#elif defined(ESP32)
#define BUTTON_PIN 0          // BOOT button
#else
#define BUTTON_PIN 2
#endif
#endif
#if defined(ESP32)
const long ADC_MAX = 4095;
#else
const long ADC_MAX = 1023;
#endif

// ── knobs: what the replay may tune ──────────────────────────────────
//       type      name              default  min    max
RB_KNOB(float,    CLAP_THRESHOLD,   0.30,    0.04,  0.50);  // how far above the room's background a sound must rise (0..1 of full scale)
RB_KNOB(uint16_t, CLAP_MAX_RISE_MS, 60,      10,    80);    // a clap reaches its peak within this many ms
RB_KNOB(uint16_t, CLAP_WINDOW_MS,   800,     200,   1000);  // longest pause between the two claps
RB_KNOB(float,    CLAP_BG_FOLLOW_S, 8.0,     0.5,   15);    // how fast the background estimate follows the room

const uint16_t SAMPLE_MS  = 10;     // one loudness sample every 10 ms
const uint16_t MIN_GAP_MS = 120;    // two claps closer than this are one sound
const uint16_t LOCKOUT_MS = 1000;   // after a toggle, ignore sounds for this long
const uint32_t MAX_SOUND_SAMPLES = 25;

// ── the logic under test ─────────────────────────────────────────────
// onSample() is pure decision logic: one loudness sample (0..255) in,
// maybe a toggle out.  On the board loop() feeds it from the sensor; in a
// replay the driver feeds it the recorded samples.  Same code, both places.

const uint8_t HIST = 64;

struct ClapDetector {
  bool     started = false;
  float    floor = 0;          // background loudness estimate
  bool     inSound = false;
  bool     confirmed = false;  // the current sound's peak is known
  float    peak = 0;
  uint32_t n = 0;              // samples seen
  uint32_t peakI = 0, onsetI = 0;
  bool     haveFirst = false;  // waiting for the second clap of a pair
  uint32_t firstT = 0;
  uint32_t lockUntil = 0;
  float    hist[HIST];
};
ClapDetector clap;
bool lightOn = false;

void setLight(bool on) {
  lightOn = on;
  digitalWrite(LIGHT_PIN, on ? HIGH : LOW);
  rb::text("toggle", "%d", on ? 1 : 0);
}

// A sound's peak is known: is it a clap, and the second of a pair?
void classify(uint32_t i) {
  ClapDetector& c = clap;
  const float lvl = c.floor + 0.2f * (c.peak - c.floor);
  uint32_t j = c.peakI;
  while (j > 0 && c.peakI - j < 30 && c.hist[(j - 1) % HIST] > lvl) j--;
  const uint32_t riseMs = (c.peakI - j + 1) * SAMPLE_MS;
  const uint32_t soundT = c.peakI * SAMPLE_MS;
  const uint32_t t = i * SAMPLE_MS;
  const unsigned x = (unsigned)((c.peak - c.floor) * 100 + 0.5f);   // % of full scale

  if (riseMs > CLAP_MAX_RISE_MS) {
    rb::text("note", "slow x=%u r=%lu", x, (unsigned long)riseMs);
  } else if (t < c.lockUntil) {
    rb::text("note", "locked x=%u r=%lu", x, (unsigned long)riseMs);
  } else if (c.haveFirst && soundT - c.firstT >= MIN_GAP_MS && soundT - c.firstT <= CLAP_WINDOW_MS) {
    rb::text("note", "second x=%u r=%lu", x, (unsigned long)riseMs);
    c.haveFirst = false;
    c.lockUntil = t + LOCKOUT_MS;
    setLight(!lightOn);
  } else {
    const uint32_t gap = soundT - c.firstT;
    if (c.haveFirst && gap < 10000)
      rb::text("note", "first x=%u r=%lu g=%lu", x, (unsigned long)riseMs, (unsigned long)gap);
    else
      rb::text("note", "first x=%u r=%lu", x, (unsigned long)riseMs);
    c.haveFirst = true;
    c.firstT = soundT;
  }
}

void onSample(uint8_t level) {
  ClapDetector& c = clap;
  const float v = level / 255.0f;
  const uint32_t i = c.n++;
  c.hist[i % HIST] = v;
  if (!c.started) { c.started = true; c.floor = v; }
  const float thr = CLAP_THRESHOLD;

  if (!c.inSound) {
    if (v - c.floor > thr) {                     // a sound starts
      c.inSound = true;
      c.confirmed = false;
      c.peak = v;
      c.peakI = c.onsetI = i;
    } else {                                     // follow the room's background
      c.floor += (v - c.floor) * ((float)SAMPLE_MS / (CLAP_BG_FOLLOW_S * 1000.0f));
    }
    return;
  }
  if (!c.confirmed) {
    if (v > c.peak) {
      c.peak = v;
      c.peakI = i;
    } else {
      c.confirmed = true;
      classify(i);
    }
  }
  if (v - c.floor < thr * 0.5f || i - c.onsetI > MAX_SOUND_SAMPLES) c.inSound = false;
}

// ── hardware: only runs on the board ─────────────────────────────────
uint32_t nextSample = 0;
int      btnLast = HIGH, btnStable = HIGH;
uint32_t btnChanged = 0;
char     cmd[48];
uint8_t  cmdLen = 0;

uint8_t readLevel() {
  long a = analogRead(ENV_PIN);
  if (a < 0) a = 0;
  if (a > ADC_MAX) a = ADC_MAX;
  return (uint8_t)((a * 255 + ADC_MAX / 2) / ADC_MAX);
}

void readInputs() {
  const uint32_t now = millis();
  if ((int32_t)(now - nextSample) >= 0) {
    nextSample += SAMPLE_MS;
    if ((int32_t)(now - nextSample) > 100) nextSample = now + SAMPLE_MS;   // fell far behind: resync
    const uint8_t level = readLevel();
    rb::bytes("mic", &level, 1);         // record the input at the seam...
    onSample(level);                     // ...that the replay calls directly
  }

  const int b = digitalRead(BUTTON_PIN);  // truth button, debounced
  if (b != btnLast) { btnLast = b; btnChanged = now; }
  if (b != btnStable && now - btnChanged >= 20) {
    btnStable = b;
    if (b == LOW) rb::text("expect", "clap");
  }

  while (Serial.available() > 0) {        // "scene <text>" notes
    const int ch = Serial.read();
    if (ch == '\r') continue;
    if (ch != '\n') {
      if (cmdLen < sizeof(cmd) - 1) cmd[cmdLen++] = (char)ch;
      continue;
    }
    cmd[cmdLen] = 0;
    if (strncmp(cmd, "scene ", 6) == 0) rb::text("scene", "%s", cmd + 6);
    cmdLen = 0;
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LIGHT_PIN, OUTPUT);
  digitalWrite(LIGHT_PIN, LOW);
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  Serial.println("clap_switch: clap twice to toggle the light.");
  Serial.println("Press the button right after each double clap you meant; type 'scene <text>' to add a note.");
  rb::now(Serial, "meta", "clap_switch sample_ms=%u", (unsigned)SAMPLE_MS);
  rb::printKnobs(Serial);                // the tape remembers which settings ran
  rb::start();
  nextSample = millis() + SAMPLE_MS;
}

void loop() {
  if (RB_ON_DEVICE) readInputs();
  rb::flush(Serial);
}
