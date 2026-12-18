# Wiring: Raspberry Pi 3 + AmbientSense sensor kit

All GPIO numbers are **BCM** numbers (what the code and `config.yaml` use).
"Pin" is the **physical** pin on the 40-pin header (pin 1 is the corner pin
nearest the SD card end, marked with a square pad; odd pins on the inner row).

> **Never connect a 5 V signal to a GPIO pin.** Pi GPIOs are 3.3 V only and
> are not 5 V tolerant. The only 5 V signal in this kit is the HC-SR04 ECHO,
> which goes through a voltage divider.

## 1. Pin table

| Device | Device pin | Pi pin (physical) | Pi signal | `config.yaml` key |
| --- | --- | --- | --- | --- |
| **HC-SR501 PIR** | VCC | 2 | 5 V | |
| | OUT | 11 | GPIO17 | `sensors.pir.pin: 17` |
| | GND | 9 | GND | |
| **HC-SR04 ultrasonic** | VCC | 4 | 5 V | |
| | TRIG | 16 | GPIO23 | `sensors.ultrasonic.trigger_pin: 23` |
| | ECHO | 18 via divider (below) | GPIO24 | `sensors.ultrasonic.echo_pin: 24` |
| | GND | 14 | GND | |
| **INMP441 microphone (I2S)** | VDD | 17 | 3.3 V | |
| | GND | 20 | GND | |
| | SCK (bit clock) | 12 | GPIO18 (PCM_CLK) | set by the overlay |
| | WS (word select) | 35 | GPIO19 (PCM_FS) | set by the overlay |
| | SD (data out) | 38 | GPIO20 (PCM_DIN) | set by the overlay |
| | L/R | 39 | GND | GND = left channel → `sensors.mic.channel_index: 0` |
| **GY-521 / MPU-6050 (I2C)** | VCC | 1 | 3.3 V | |
| | GND | 25 | GND | |
| | SDA | 3 | GPIO2 (SDA1) | `i2c.bus: 1` |
| | SCL | 5 | GPIO3 (SCL1) | |
| | AD0 | GND (or leave open) | | address `0x68` → `sensors.accel.address` |
| **VEML7700 light (I2C)** | VIN/VCC | 1 (shared 3.3 V) | 3.3 V | |
| | GND | 25 (shared) | GND | |
| | SDA / SCL | 3 / 5 (shared bus) | GPIO2 / GPIO3 | address `0x10` → `sensors.light.address` |
| **SSD1306 OLED (I2C)** | VCC | 1 (shared 3.3 V) | 3.3 V | |
| | GND | 25 (shared) | GND | |
| | SDA / SCL | 3 / 5 (shared bus) | GPIO2 / GPIO3 | address `0x3C` → `notification.oled.address` |
| DHT22 | not used | | | `sensors.dht22.enabled: false` |

The three I2C devices share the same two wires (SDA, SCL). That is what I2C
is for: every device has its own address (0x10, 0x3C, 0x68), and the Pi
calls it by address. Use the breadboard power rails for the shared 3.3 V and
GND. Power the I2C modules from **3.3 V**, so their on-board pull-up resistors
pull SDA/SCL to 3.3 V and never to 5 V.

GND pins on the header: 6, 9, 14, 20, 25, 30, 34, 39. Any of them works; all
grounds must be connected together.

## 2. The HC-SR04 voltage divider

The HC-SR04 runs on 5 V, and its ECHO output is a 5 V signal. Two resistors
scale it down:

```
HC-SR04 ECHO ──[ 1 kΩ ]──┬── GPIO24 (pin 18)
                         │
                       [ 2 kΩ ]
                         │
                        GND
```

V(GPIO24) = 5 V × 2 kΩ / (1 kΩ + 2 kΩ) = **3.33 V**: a clear logic HIGH for
the Pi, and safe. (If you only have 1 kΩ resistors, two in series make the
2 kΩ.) **TRIG needs no divider:** the Pi drives it with 3.3 V, which the
HC-SR04 accepts as HIGH.

*Why the divider keeps the timing exact:* the resistors and the pin's tiny
capacitance delay each edge by well under a microsecond. That is about
0.1 mm of distance, far below the sensor's 3 mm accuracy.

## 3. Raspberry Pi OS settings

In `/boot/firmware/config.txt` (Raspberry Pi OS Bookworm/Trixie):

```
dtparam=i2c_arm=on
dtparam=i2c_arm_baudrate=400000
dtoverlay=googlevoicehat-soundcard
```

Then reboot. For packages:

```bash
sudo apt install -y python3-lgpio i2c-tools libportaudio2
# in the venv created with --system-site-packages (so it sees python3-lgpio):
pip install -r requirements-pi.txt
```

## 4. Check the wiring before running AmbientSense

```bash
i2cdetect -y 1          # expect 10, 3c and 68 in the grid
arecord -l              # expect a card named ...googlevoicehat...
arecord -D plughw:CARD=sndrpigooglevoi,DEV=0 -c2 -r48000 -f S32_LE -d 3 test.wav
```

The card name in the `arecord` command may differ: copy it from `arecord -l`.
Then run AmbientSense in real mode (`system.mode: "real"`,
`notification.backend: "oled"`) and watch the health lines. Every sensor should
reach `ok` (the PIR after its 60 s warm-up).

| Symptom | Likely cause |
| --- | --- |
| `i2cdetect` shows nothing | SDA/SCL swapped, I2C not enabled, no 3.3 V on the modules |
| `68` missing, others present | GY-521 not powered, or AD0 high (then it is at `69`) |
| accel `WHO_AM_I is 0x..` error | another chip at 0x68, or a bad SDA/SCL contact |
| ultrasonic always `None` | ECHO not reaching GPIO24 (check the divider), TRIG on the wrong pin, target beyond 4 m or soft |
| mic `no input device matching 'googlevoicehat'` | overlay line missing or no reboot; the error lists the inputs it found |
| mic records silence | SD/WS/SCK mixed up, or L/R not tied to GND while `channel_index: 0` |
| PIR always `starting` | normal for the first `warmup_s` (60 s) after start |
