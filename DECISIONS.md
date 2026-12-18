# Design Decisions

This file records the main design decisions of AmbientSense, with the reasons
behind each one. Newest decisions are added at the end.

---

## D1: Use smbus2 with direct register access for the MPU-6050 and VEML7700

- **Date:** 2026-12-18
- **Status:** Accepted
- **Module:** 7.1 Input

### Context

The GY-521 (MPU-6050) and the VEML7700 are both on the I2C bus. There are two
ways to read them from Python on the Raspberry Pi 3:

1. **smbus2**: a small pure-Python package. We read and write the chip
   registers ourselves, following the datasheets.
2. **Adafruit CircuitPython libraries**: `adafruit-circuitpython-mpu6050` and
   `adafruit-circuitpython-veml7700`. They run on top of Adafruit Blinka, which
   needs Adafruit-PlatformDetect and libgpiod.

At the bus level both are equally reliable, because both use the same Linux
I2C kernel driver (`/dev/i2c-1`). The difference is the software stack above it.

### Decision

We use **smbus2 for both sensors** and access the registers directly.

### Reasons

1. **Fewer dependencies, lower demo risk.** smbus2 is one package with no board
   detection layer. The Adafruit stack adds Blinka, PlatformDetect and libgpiod,
   and Adafruit's install guide does not yet mention Raspberry Pi OS Trixie or
   Python 3.13. Fewer packages means fewer ways for the setup to break.
2. **Fast enough for knock detection (B1).** A single 14-byte burst read from
   register 0x3B returns accelerometer, temperature and gyroscope data at once.
   This keeps per-sample overhead low at the hundreds of samples per second the
   knock window needs. The Adafruit driver's FIFO support (`read_whole_fifo()`)
   only returns raw bytes, so FIFO use would need register work anyway.
3. **Every line is explainable.** Each read and write maps to a register in the
   datasheet, so we can defend the code in the oral discussion without saying
   "the library does it".
4. **Shorter software BOM.** Fewer dependencies to document in the CycloneDX BOM.

### Registers we rely on

| Sensor | Register | Purpose |
| --- | --- | --- |
| MPU-6050 | `PWR_MGMT_1` (0x6B) | Write 0 to wake the chip from sleep (it starts asleep) |
| MPU-6050 | `SMPLRT_DIV` (0x19) | Sample rate divider |
| MPU-6050 | `CONFIG` (0x1A) | Digital low-pass filter |
| MPU-6050 | `ACCEL_CONFIG` (0x1C) | Range; +/-2 g gives 16384 counts per g |
| MPU-6050 | `ACCEL_XOUT_H` (0x3B) | Start of the 14-byte burst read (big-endian, two's complement) |
| MPU-6050 | `WHO_AM_I` (0x75) | Identity check, returns 0x68 |
| VEML7700 | `ALS_CONF` (0x00) | Gain and integration time (16-bit little-endian word) |
| VEML7700 | `ALS` (0x04) | Ambient light count |
| VEML7700 | `ID` (0x07) | Identity check, low byte 0x81 |

All addresses, ranges, gains, integration times and sample rates are read from
`config.yaml`, not hardcoded.

### Consequences and how we manage them

- **Risk of bugs in our own register code** (for example, forgetting to wake the
  MPU-6050 gives all-zero readings). Mitigation: start-up checks of `WHO_AM_I`
  and the VEML7700 ID, and sanity tests at startup and during tuning:
  - MPU-6050 at rest on the table reads about 1 g on the vertical axis.
  - VEML7700 lux is in the same range as a phone light-meter app.
- **Lux conversion factor.** Lux = count x a resolution factor that depends on
  gain and integration time, and the value differs between datasheet revisions.
  For C5 (light left on) we only need "light above a threshold", so with fixed
  gain and integration time the threshold is stable either way. We state the
  datasheet revision we used next to the factor in `config.yaml`.

### Alternative rejected

Adafruit CircuitPython libraries: proven drivers with automatic unit conversion,
but a larger dependency stack and less visibility into what is configured on
the chip. They remain a fallback if our register code proves unreliable.

---

## D2: Hardware abstraction with scenario-driven simulated sensors

- **Date:** 2026-12-18
- **Status:** Proposed
- **Module:** 7.1 Input

### Decision

Every sensor driver implements one interface, `SensorDriver` (`start`, `read`,
`stop`), and returns `Sample(sensor, t, data)` in physical units. Simulated
drivers read a scenario YAML file; real drivers read the hardware.
`system.mode` in `config.yaml` selects which ones `input/factory.py` builds.

### Reasons

1. Fusion logic can be built and tested before the kit arrives, and nothing
   after the Input module changes when we switch to real sensors.
2. Scenarios with a fixed seed give identical data every run, so each threshold
   change is checked against all true positives and true negatives at once.
3. Faults that are hard to stage (sensor offline, bad echo, double knock) are
   one line in a scenario file.

### Consequences

The simulator is only as realistic as its scenarios. Mitigation: record real
data (`logging.record_raw: true`) once the kit arrives and tune scenario
amplitudes to match it.

---

## D3: One shared monotonic clock, one thread per sensor on the Pi

- **Date:** 2026-12-18
- **Status:** Proposed
- **Module:** 7.1 Input

### Decision

All drivers stamp samples with the same `Clock`. On the Pi this is
`time.monotonic()`; tests use a `VirtualClock`. The InputManager runs one
thread per sensor on the Pi, and a single-threaded virtual-time loop in tests.

### Reasons

1. One clock is what makes cross-sensor fusion possible (R2): the mic peak and
   accelerometer peak of a knock can be compared directly.
2. `monotonic()` never jumps when NTP corrects the time, so samples stay ordered.
3. Separate threads stop the HC-SR04 echo wait (up to 30 ms) from delaying the
   500 Hz accelerometer. The virtual loop makes tests fast and repeatable.

---

## D4: B1 uses decision-level fusion with a time-correlation rule

- **Date:** 2026-12-18
- **Status:** Proposed
- **Module:** 7.2 Detection and Fusion

### Decision

The microphone (frame RMS / adaptive noise floor) and the accelerometer
(gravity-free magnitude peak) each detect impulses on their own. B1 fires when
a mic impulse and an accel peak are within `max_offset_s`, nothing else happens
within `isolation_s`, and the cooldown has passed (brief option A, rules).

### Reasons

1. A knock is a short impulse on two sensors at the same moment: one threshold
   per sensor plus a time window describes it completely, with no training data.
2. Each rejection has a readable reason (sound only, vibration only, not
   single), which is exactly what the true-negative demo has to show.
3. The ratio to a noise floor adapts to the room, so the demo room needs less
   retuning than with an absolute loudness threshold.

### Consequences

B1 is reported about `isolation_s` (0.6 s) after the knock, because the rule
must wait to rule out a second knock. Thresholds are simulator guesses until
real recordings are made (see docs/b1-knock.md, section 3).

---

## D5: A1 uses a state machine over a cleaned distance trend plus PIR lookback

- **Date:** 2026-12-18
- **Status:** Proposed
- **Module:** 7.2 Detection and Fusion

### Decision

Ultrasonic readings are median-filtered and spikes beyond `max_jump_m` are
dropped. Over `window_s` we compute the least-squares slope, the distance drop
and the valid-reading ratio. A state machine (idle → approaching → arrived)
reports A1 once when the drop reaches `min_distance_drop_m` and the PIR saw
motion within `pir_lookback_s`. It returns to idle after `cooldown_s` once the
distance stops falling.

### Reasons

1. The median and the slope use many readings, so single bad echoes (clothing,
   angles) cannot fake or hide an approach.
2. The PIR lookback tolerates the PIR firing a little before or after the
   distance falls, which happens because it prefers sideways motion.
3. The state machine gives exactly one event per walk and a readable rejection
   reason when only one sensor agrees.

### Consequences

A1 is reported once the walk has covered `min_distance_drop_m` (about 1.3 s at
normal speed), not at the end of the walk. Thresholds need real walks to tune
(docs/a1-approach.md, section 3).

---

## D6: C5 requires three live sensors to agree for a sustained window

- **Date:** 2026-12-18
- **Status:** Proposed
- **Module:** 7.2 Detection and Fusion

### Decision

C5 fires when the light is ON (above `lux_on`, OFF only below `lux_off`), the
PIR reports no motion, and the cleaned ultrasonic distance is within
`empty_tolerance_m` of `empty_reference_m`, all without a break for `window_s`.
A sensor with no data for longer than its `health_timeout_s` counts as
"unknown" and resets the window. One notification per episode (`renotify_s`
optional).

### Reasons

1. Absence of data is not evidence of absence: a dead PIR must never look like
   an empty room.
2. The PIR misses people who sit still, so the ultrasonic must positively see
   the empty-room reference.
3. Hysteresis and tolerance of lost echoes stop one glitch from restarting a
   long window.

### Consequences

A person sitting still outside the ultrasonic beam is invisible to both
presence sensors (limitation). Daylight can exceed `lux_on`, so the light
sensor must face the lamp and the thresholds must be measured in the demo room
(docs/c5-light-left-on.md, section 4).

---

## D7: Store-and-forward MQTT with a SQLite outbox, retained status and last will

- **Date:** 2026-12-18
- **Status:** Proposed
- **Modules:** 7.3, 7.4, 7.6

### Decision

Events are written to JSON Lines (rotating) first, then to a SQLite outbox,
then published with MQTT QoS 1. A row is deleted only on the broker's PUBACK.
Health is QoS 0 and not queued. The Pi publishes a retained `online: true`
status and registers a retained `online: false` last will. Events carry a
unique id; the PC dashboard drops duplicates and only displays.

### Reasons

1. "Reliably" in the brief means nothing is lost during an outage: the outbox
   survives network loss and reboots, and QoS 1 confirms delivery.
2. MQTT decouples Pi and PC (both only know the broker), and the last will lets
   the dashboard show a power cut, which HTTP polling could not do as simply.
3. JSON Lines and SQLite are in Python's standard library: no extra services on
   the Pi, and one damaged line or row never corrupts the rest.

### Consequences

Delivery is at-least-once, so the dashboard must de-duplicate by id. Mosquitto
must run on the PC and port 1883 must be open on the demo network.

---

## D8: Real drivers open lazily, fail with SensorError and reopen; HC-SR04 on gpiozero's pin layer

- **Date:** 2026-12-18
- **Status:** Proposed
- **Module:** 7.1 Input

### Decision

Real drivers import their hardware library only when opening the device.
Every open/read failure becomes a `SensorError`; the driver closes and retries
every `system.sensor_retry_s`. Config values the chip cannot do raise
`ValueError` at start-up. The HC-SR04 uses gpiozero's pin interface on lgpio
(one ping per read, kernel edge timestamps) instead of `DistanceSensor`. A
missing OLED falls back to console notifications.

### Reasons

1. One broken or missing sensor must never stop the other events, and the
   same code must import and be tested on a laptop.
2. Kernel timestamps on ECHO edges keep distance accurate even when Python
   runs the callback late.
3. `DistanceSensor` pings on a fixed 60 ms schedule and repeats the last value
   on a lost echo, which would hide lost echoes from the A1/C5 cleaning.

### Consequences

The InputManager now marks a sensor `ok` only when samples arrive, so a PIR in
warm-up shows `starting` and a stalled microphone goes `unresponsive`.
