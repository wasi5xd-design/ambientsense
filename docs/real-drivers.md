# Real hardware drivers (`ambientsense/input/real/`)

Each real driver plugs into the same `SensorDriver` interface as the simulated
one and returns exactly the same `Sample` keys. Detection, logging,
communication and the OLED do not change at all when you switch
`system.mode` from `"sim"` to `"real"`. Wiring is in [wiring.md](wiring.md).

## 1. What every real driver has in common (`base.py`)

* **Hardware libraries are imported only when a device is opened.** The
  package therefore imports on a Windows laptop, where lgpio, smbus2 and
  PortAudio do not exist.
* **Fail cleanly.** `start()` tries to open the device and never raises. A
  missing library, a missing `/dev/i2c-1`, a wrong chip ID or an absent sound
  card becomes a `SensorError` with a readable message, e.g.
  `accel: WHO_AM_I is 0x00, expected 0x68`. The InputManager counts it and
  the dashboard shows the sensor as `unresponsive`. The other sensors keep
  working.
* **Come back by themselves.** If a read fails (an I2C error when a wire is
  loose), the driver closes the device and tries to reopen it every
  `system.sensor_retry_s` (5 s). Fix the wire and the sensor returns to `ok`
  without restarting.
* **Config errors fail loudly at start-up** (`ValueError`): for example a
  sample rate the MPU-6050 cannot produce, or a VEML7700 integration time
  longer than its reading period. Those are mistakes in the YAML file, not
  hardware problems.
* **"ok" means data arrived.** The InputManager marks a sensor `ok` only when
  it returns samples, so a PIR in warm-up shows `starting` and a stalled
  microphone goes `unresponsive`.

## 2. Each driver in simple English

### HC-SR501 PIR: `gpio_sensors.PirDriver`

The PIR output pin is HIGH while it sees a warm body moving. gpiozero's
`DigitalInputDevice` reads GPIO17 through lgpio with the pull-down resistor
on, so a loose wire reads "no motion" instead of random noise. For the first
`warmup_s` (60 s) after opening, the driver returns no data, because the
HC-SR501 fires falsely while it settles.

### HC-SR04 ultrasonic: `gpio_sensors.UltrasonicDriver`

1. We set TRIG HIGH for 10 µs. The sensor sends a burst of 40 kHz clicks.
2. ECHO goes HIGH and stays HIGH until the clicks come back from the target.
3. distance = echo time × speed of sound / 2. We halve it because the sound
   travels there **and back**. `speed_of_sound_mps` (343 at about 20 °C) is in
   the config.
4. No echo within `echo_timeout_s`, or a distance outside 0.02-4 m, gives
   `None` (the same as the simulator), so module 7.2 can count lost echoes.

**Why echo timing matters.** Sound covers 1 mm in about 3 µs (2.9 µs one way,
5.8 µs there and back). A timing error of 1 ms would be a 17 cm distance
error, enough to fake or hide an approach. Python itself can be late by
milliseconds when Linux runs something else. So we do not measure with
Python's clock. lgpio reports every edge of ECHO with a **timestamp taken by
the kernel** at the moment the edge happened, and we subtract those two
timestamps. Python can run the callback late; the measurement is still
right.

**Why the voltage divider.** ECHO is a 5 V signal and the Pi's pins take at
most 3.3 V. A 1 kΩ / 2 kΩ divider turns 5 V into 3.33 V (wiring.md section 2).
Without it, the Pi's GPIO can be damaged.

*Why not gpiozero's `DistanceSensor` class:* it pings on its own fixed 60 ms
schedule, keeps reporting the previous value when an echo is lost, and caps
far readings at `max_distance`. We need one ping per read at `rate_hz` and an
honest `None` for a lost echo, so we use gpiozero's lower-level pin interface
on the same lgpio backend. We also skip a ping if ECHO is still HIGH from the
last one.

### MPU-6050: `mpu6050.Mpu6050Driver` (smbus2, decision D1)

At start-up we:

1. check `WHO_AM_I` (0x75) = 0x68;
2. write 0 to `PWR_MGMT_1` (0x6B) to **wake the chip**. It starts asleep, and
   a sleeping MPU-6050 reads all zeros;
3. set the digital low-pass filter (`CONFIG` 0x1A = `dlpf_cfg` 1, about 184 Hz);
4. set the sample rate (`SMPLRT_DIV` 0x19). With the filter on, the internal
   rate is 1 kHz, and 1000 / (1 + 1) = 500 Hz = `sample_rate_hz`;
5. set the ranges (`GYRO_CONFIG` 0x1B, `ACCEL_CONFIG` 0x1C): ±2 g gives
   16384 counts per g, ±250 °/s gives 131 counts per °/s.

Each read is **one 14-byte burst** from 0x3B. It holds all six axes from the
same instant, big-endian signed 16-bit, divided by the sensitivity to get g
and °/s.

*Honest note:* polling at 500 Hz from Python works on a Pi 3 but has some
timing jitter. Each sample is stamped when it is read, so the jitter does not
break fusion. If the knock peaks look smeared in real recordings, the next
step is the chip's FIFO.

### VEML7700: `veml7700.Veml7700Driver` (smbus2, decision D1)

Its registers are 16-bit, low byte first, which is exactly an SMBus "word".
At start-up we check the ID register (0x07, low byte 0x81), then write
`ALS_CONF` (0x00) with the gain (bits 12:11) and integration time
(bits 9:6) from the config, with bit 0 = 0 (power on). Each read takes the
light count from register 0x04 and multiplies it by `lux_per_count`. On stop
we set the shutdown bit.

### INMP441: `inmp441.MicDriver` (sounddevice)

The `googlevoicehat-soundcard` overlay makes the I2S microphone a normal
ALSA sound card. We find it by name (`device_match`), open a 48 kHz, 2-channel
float32 stream, and PortAudio calls our callback with each block of 1024
frames. The callback only copies the left channel (L/R tied to GND) into a
queue with a timestamp. When a block arrives its **last** frame has just been
recorded, so its first frame was `block_frames / rate` earlier. On top of
that, `timestamp_offset_s` corrects the sound card's constant buffer delay,
measured during B1 tuning.

### SSD1306 OLED: `notification/notifier.py`, `OledDisplay`

luma.oled opens the display at 0x3C on I2C bus 1. If that fails (luma not
installed, nothing at the address), AmbientSense logs a warning and falls back
to console notifications, so a loose display never stops event detection. A
write error during a run is logged once and the next notification tries again.

## 3. Verify on the laptop (PowerShell)

```powershell
cd "D:\University\Embedded Systems\AmbientSense-repo\repo"
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt          # adds gpiozero for the PIR test
$env:Path += ";C:\Program Files\mosquitto"

python -m pytest tests\test_real_drivers.py -v
python -m pytest
```

Expected: `tests\test_real_drivers.py` gives `21 passed`, and the full suite
gives `119 passed`. If gpiozero is not installed, `test_pir_warmup_then_motion`
is skipped. The test `test_real_mode_on_a_laptop_fails_cleanly` runs real mode
on your laptop: all five sensors must report `unresponsive` with a reason and
nothing may crash. That is the "fails cleanly" guarantee.

### The 3 most likely errors

1. **`test_pir_warmup_then_motion SKIPPED`.** gpiozero is not installed in
   the venv. Run `python -m pip install -r requirements-dev.txt`.
2. **`ValueError: sensors.accel.sample_rate_hz ... not reachable`** (or a
   similar `sensors.light...` message) when you start the app. You edited
   `config.yaml` to a value the chip cannot do. The message names the key;
   pick a value from the allowed list it prints.
3. **`test_real_mode_on_a_laptop_fails_cleanly` fails with `status == 'starting'`
   for one sensor.** A hardware library was found and opened something
   unexpected on your laptop (very unlikely on Windows). Run the test with
   `-v -s` and send me the output.

## 4. First run on the Pi (when the kit arrives)

```bash
cd ~/ambientsense && source .venv/bin/activate
python -m pytest                              # same suite on the Pi
# config.yaml: system.mode: "real", notification.backend: "oled",
#              communication.mqtt.host: "<PC IP>"
python -m ambientsense.main
```

Expected: `pir opened`, `ultrasonic opened`, `accel opened`, `light opened`,
`mic opened` in the log. The OLED shows `AmbientSense ready`, and on the PC
dashboard every sensor turns `ok` within a minute (the PIR after its warm-up).
If one fails, its log line and the dashboard say why; use the symptom table in
wiring.md.
