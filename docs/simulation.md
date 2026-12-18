# Hardware abstraction and the sensor simulator

## 1. The idea in simple English

Think of a wall socket. A lamp, a phone charger and a kettle all plug into the
same socket shape. The wall does not care what is plugged in, and the device
does not care which power plant made the electricity. The **socket shape** is
the agreement between the two sides.

Hardware abstraction is the same idea for sensors. We define one "socket
shape" in code, the `SensorDriver` interface (`ambientsense/input/base.py`):

| Method    | Meaning |
| --------- | ------- |
| `start()` | Open the bus, pin or audio stream |
| `read()`  | Return a list of `Sample` (sensor name, shared timestamp, values in physical units) |
| `stop()`  | Release the hardware |

Two kinds of driver plug into it:

* **Real drivers** (next step, on the Pi): talk to smbus2, gpiozero and sounddevice.
* **Simulated drivers** (now, on the laptop): compute the reading from a
  *scenario file*, a script of what happens in the room ("at 3.0 s someone
  knocks on the table").

Detection, logging, communication and the OLED only ever see `Sample` objects.
They cannot tell whether the data came from a real MPU-6050 or from a YAML
file. So the fusion logic we write and test on the laptop today runs unchanged
on the Pi tomorrow. Only one place, `input/factory.py`, decides which drivers
to build, based on `system.mode` in `config.yaml`.

**Why it is worth it (say this in the presentation):**
1. We can build and test fusion logic before the kit arrives, and keep testing
   it without carrying the Pi around.
2. Every test is repeatable: the same scenario and seed always give the same
   data, so a threshold change can be checked against all true positives and
   true negatives in one second.
3. We can create situations that are hard to stage on demand: a sensor that
   stops answering, a bad ultrasonic echo, two knocks 0.3 s apart.

## 2. The shared clock (R2 synchronization)

Every driver receives the **same** `Clock` object and stamps each sample with
`clock.now()`. Detection can then compare "the mic peak at 3.002 s" with "the
accelerometer peak at 3.002 s" directly.

* `RealClock` uses `time.monotonic()`, which never jumps backwards when the Pi
  corrects its wall time with NTP. `wall(t)` converts to Unix time for logs.
* `VirtualClock` starts at 0 and only moves when the InputManager advances it,
  so a 60 s scenario runs in well under a second.

Audio is special: one `read()` returns a block of 1024 frames. The block's
timestamp is the time of its **first** frame; frame *k* is at `t + k / rate_hz`.

## 3. How the InputManager runs drivers

* `run_virtual()` (laptop tests): one thread, a priority queue of "next read
  due" times. It always serves the earliest read, jumps the virtual clock there,
  reads, and schedules the next read at `n * period`. Integer counting means no
  rounding drift: 8 s at 500 Hz gives exactly 4000 samples.
* `run_threaded()` (the Pi, or a real-time laptop run): one thread per sensor.
  The HC-SR04 can block for up to 30 ms waiting for an echo; in its own thread
  that cannot delay the 500 Hz accelerometer.

If `read()` raises `SensorError`, the manager counts the error and carries on.
A sensor with no successful read for `health_timeout_s` is reported as
`unresponsive`; this feeds the health status sent to the PC (R5).

## 4. Scenario files

```yaml
name: b1_knock
duration_s: 10
seed: 4                     # same seed = same noise = same data
baseline:                   # what each sensor reads when nothing happens
  pir:        {motion: false}
  ultrasonic: {distance_m: 3.20, noise_m: 0.005}
  ...
events:                     # what happens, and when
  - {t: 3.000, sensor: accel, type: impulse, amp_g: 0.30, freq_hz: 120, decay_s: 0.012}
  - {t: 3.002, sensor: mic,   type: impulse, amp: 0.40, decay_s: 0.006}
expected:                   # what the detector must report (detection tests)
  - {event: B1, after_s: 3.0, before_s: 4.0}
```

| Sensor     | Event types | What it models |
| ---------- | ----------- | -------------- |
| pir        | `motion` | Output HIGH for `duration_s` (include the trimmer hold time) |
| ultrasonic | `set`, `ramp`, `outlier`, `dropout` | Jump / walk to a distance; one bad echo; echo timeouts (None) |
| light      | `set`, `ramp` | Light switched on/off; slow daylight change |
| accel      | `impulse`, `bump`, `vibration` | Knock (damped ringing); leaning on the table; phone buzz |
| mic        | `impulse`, `noise`, `tone` | Knock or clap; noisy background; hum |
| any        | `offline` | Sensor stops answering (driver raises SensorError) |

Included scenarios: one positive and two or three true negatives per event,
mirroring what the videos must show (Section 8.3):

| Event | Positive | True negatives |
| ----- | -------- | -------------- |
| A1 | `a1_approach` | `a1_neg_object_no_pir` (chair rolls, no PIR), `a1_neg_pir_only` (person outside the beam) |
| B1 | `b1_knock` (two knocks) | `b1_neg_clap` (sound only), `b1_neg_table_bump` (vibration only), `b1_neg_double_knock` (a sequence, not single) |
| C5 | `c5_light_left_on` | `c5_neg_light_off`, `c5_neg_person_still` (PIR silent, ultrasonic still sees the person) |
| Health | `fault_mic_offline` | |

When the kit arrives, record real data with `logging.record_raw: true` and tune
the scenario amplitudes to match it. Then the simulator is backed by evidence,
not guesses.

## 5. How to test

```bash
pip install -r requirements-dev.txt
python -m pytest -v
python tools/run_scenario.py scenarios/b1_knock.yaml
python tools/run_scenario.py scenarios/a1_approach.yaml --save data/a1.jsonl
```

### Expected output

`pytest`: all tests pass (21 for the Input module) in about 2 s (one test runs 1 s in real time on
purpose, to check the threaded Pi path).

`run_scenario.py scenarios/b1_knock.yaml`:

```
Per-sensor summary:
  accel        5000 samples (  500.0/s)  max |az - 1 g| = 0.250 g at 3.002s
  mic           468 samples (   46.8/s)  median RMS 0.0030, loud blocks at: 2.99s, 3.01s, 7.00s
  ultrasonic    200 samples (   20.0/s)  distance 3.19-3.21 m, 0 invalid (None)
  pir           100 samples (   10.0/s)  edges: none
  light          50 samples (    5.0/s)  lux 298.8-301.3
```

The knock at 3.0 s appears in both the accelerometer and the microphone within
a few milliseconds: exactly the time correlation B1 will use.
`fault_mic_offline.yaml` prints `mic -> unresponsive` at about 3 s and
`mic -> ok` again after 5 s.

### The 3 most likely errors

1. **`ModuleNotFoundError: No module named 'ambientsense'`** (or `yaml`).
   You ran from the wrong folder or outside the venv. `cd` to the repo root,
   activate `.venv`, then run `pip install -r requirements-dev.txt`.
2. **`ConfigError: Config file not found` / `ScenarioError: Scenario file not found`.**
   Paths are relative to the repo root. Run commands from there, or pass
   `--config` with a full path.
3. **`ScenarioError: ... type 'X' not valid for <sensor>` or `missing [...]`.**
   A typo in a scenario file. The message lists the allowed types; the table
   above lists the required parameters (also in `sim/scenario.py`, `EVENT_TYPES`).
