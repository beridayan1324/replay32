// replaybench: record a sketch's inputs on the board, replay the same code
// on a PC.  Include this one header in your sketch.
//
//   rb_record.h  rb::start / rb::bytes / rb::text / rb::flush ...  the recorder
//   rb_knob.h    RB_KNOB(type, NAME, default, min, max)            tunable constants
//
// RB_ON_DEVICE is 1 on the board and 0 in a PC replay.  Wrap the code that
// READS hardware (and so would read nothing on the PC) in `if (RB_ON_DEVICE)`;
// the replay calls your logic directly with the recorded inputs instead.
#pragma once

#if defined(RB_HOST) && !defined(RB_DEVICE_SIM)
#define RB_ON_DEVICE 0
#else
#define RB_ON_DEVICE 1
#endif

#include "rb_record.h"
#include "rb_knob.h"
