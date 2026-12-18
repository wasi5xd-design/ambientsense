# AmbientSense

Edge-first multisensor indoor event detection on a Raspberry Pi 3.
Events: **A1** person approaching the station, **B1** single knock on the
table, **C5** light left on in an empty room.

> Wiring: [docs/wiring.md](docs/wiring.md). Room layout: [docs/room-layout.md](docs/room-layout.md).
>
> Work in progress. Done so far, all on simulated sensors: configuration
> (7.7), Input (7.1), A1/B1/C5 detection (7.2), logging (7.3), MQTT
> communication with offline outbox (7.4), notification (7.5) and the PC
> dashboard (7.6). Real Pi drivers are written and unit-tested with fake
> buses; they still need to be run on the hardware (first run:
> [docs/real-drivers.md](docs/real-drivers.md), section 4).

## Repository layout

```
ambientsense/                 Code that runs on the Raspberry Pi (modules 7.1-7.5, 7.7)
  main.py                     Wires all modules: python -m ambientsense.main
  messages.py                 JSON formats of events, health and status (shared with the PC)
  config.py                   7.7 Configuration: loads config/config.yaml
  input/                      7.1 Input (R1, R2 synchronization)
    sample.py                   Sample: the one data type all sensors produce
    clock.py                    Shared clock: RealClock (Pi) / VirtualClock (tests)
    base.py                     SensorDriver: the hardware abstraction interface
    manager.py                  InputManager: polls drivers, tracks sensor health
    factory.py                  Picks simulated or real drivers from config
    sim/                        Simulated drivers driven by scenario files
    real/                       Pi drivers: gpiozero+lgpio (PIR, HC-SR04), smbus2 (MPU-6050,
                                VEML7700), sounddevice (INMP441); fail cleanly without hardware
  detection/                  7.2 Detection and Fusion (R2 cleaning/features/windows, R3)
    features.py                 Audio impulse, accel peak, ultrasonic cleaning and trend
    a1_approach.py              A1 state machine: idle -> approaching -> arrived
    b1_knock.py                 B1 rule: pair mic+accel, single, cooldown
    c5_light_left_on.py         C5 rule: light on + PIR silent + beam empty for a window
    engine.py                   Sends each Sample to the enabled detectors
  eventlog/                   7.3 Logging (R4): JSON Lines with rotation  [not "logging": avoids hiding Python's module]
  communication/              7.4 Communication (R5): MQTT publisher, SQLite outbox, system health
  notification/               7.5 Local Notification (R6): OLED or console backend
pc_ui/                        7.6 User Interface (runs on the PC, display only)
  dashboard.py                  MQTT subscriber + local web page: python -m pc_ui.dashboard
  state.py                      What the dashboard shows (no processing)
  static/index.html             The page
  mosquitto.conf                Broker config for when the real Pi connects
config/config.yaml            The single configuration file (R7)
scenarios/                    Scripted room situations for the simulator
tools/run_scenario.py         Run one scenario and print what the sensors saw
tests/                        pytest tests (run on the laptop)
docs/                         Design notes (wiring, room-layout, real-drivers, simulation, a1/b1/c5, modules-7.3-7.6)
data/                         Logs, outbox, tuning recordings (deliverable 8.1.4)
DECISIONS.md                  Design decisions and their reasons
```

## Quick start on a laptop (no hardware)

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -v
python tools/run_scenario.py scenarios/b1_knock.yaml
```

Full laptop run with broker and dashboard: [docs/modules-7.3-7.6.md](docs/modules-7.3-7.6.md).

See [docs/simulation.md](docs/simulation.md) for how the simulator works and
[docs/a1-approach.md](docs/a1-approach.md), [docs/b1-knock.md](docs/b1-knock.md) and
[docs/c5-light-left-on.md](docs/c5-light-left-on.md) for detection, Windows
commands and tuning.
