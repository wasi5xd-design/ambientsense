# Modules 7.3 to 7.6: logging, communication, notification, dashboard

How a recognized event travels:

```
Detection (7.2) --DetectedEvent--> main.App.handle()
        |-> 7.3 EventLogger  : one JSON line in data/events.jsonl
        |-> 7.4 MqttPublisher: SQLite outbox -> MQTT topic .../events -> Mosquitto on the PC
        |-> 7.5 Notifier     : OLED (Pi) or console box (laptop) for display_s seconds
Every health.interval_s:   health status -> MQTT topic .../health
On connect / last will:    {"online": true/false} -> MQTT topic .../status (retained)
PC: Mosquitto -> pc_ui/dashboard.py (7.6) -> browser at http://127.0.0.1:8080
```

All the JSON formats are defined in one file, `ambientsense/messages.py`, so
the Pi and the PC always agree on field names.

## 1. The modules in simple English

### 7.3 Logging: `ambientsense/eventlog/jsonl_logger.py`

Every event becomes one line of JSON in `data/events.jsonl`:

```json
{"type":"event","schema":1,"id":"e03f...","station_id":"ambientsense-01","event":"B1",
 "label":"Knock on table","ts":"2026-12-18T00:26:09.827+00:00","t":3.002,"score":4.95,
 "sensors":["mic","accel"],"features":{"audio_ratio":65.6,"accel_peak_g":0.247,"offset_s":0.003}}
```

* **Why JSON Lines:** each line is a complete record. If power is cut during a
  write, only the last line is damaged and every earlier event is still
  readable. `read_events()` skips a damaged line.
* **Rotation:** Python's standard `RotatingFileHandler`. At `max_file_mb`
  the file becomes `events.jsonl.1`, and only `backup_count` old files are
  kept, so the SD card cannot fill up.
* **Log first:** the local log is written before MQTT is even tried. It is
  the safest copy of the event.

### 7.4 Communication: `ambientsense/communication/`

* **MQTT in one sentence:** the Pi *publishes* messages to named *topics* on a
  *broker* (Mosquitto, running on the PC), and the dashboard *subscribes* to
  those topics. Neither side needs to know the other's address, only the
  broker's.
* **Events are reliable (store and forward).** Each event goes into a small
  SQLite database (the outbox) first, and is then published with QoS 1. The
  broker answers each QoS 1 message with an acknowledgement (PUBACK); only
  then is the row deleted. If the network is down, the event simply waits,
  even through a reboot, and is sent when the connection comes back. That is
  the brief's definition of "reliably".
* **At-least-once, not exactly-once.** If the connection drops after sending
  but before the acknowledgement arrives, the event is sent again. Every
  event has a unique `id`, so the dashboard shows it only once.
* **Backoff.** paho-mqtt's background thread reconnects by itself. It waits
  `retry_min_s` first, then doubles the wait up to `retry_max_s`, so a missing
  broker is not flooded with attempts.
* **Health status** (every `health.interval_s`): each sensor's
  status/samples/errors from the InputManager, CPU %, memory %, Pi temperature
  (from `/sys/class/thermal/...`; `null` on a laptop), MQTT state and how many
  messages wait in the outbox. Health is **not** queued: a 10-minute-old
  health report is useless, and the next one is only seconds away.
* **Online/offline with last will.** On connect the Pi publishes
  `{"online": true}` with *retain* (the broker keeps the last value for anyone
  who subscribes later). It also gives the broker a *last will*,
  `{"online": false}`, at connect time. If the Pi disappears without saying
  goodbye (power cut, Wi-Fi gone), the broker publishes the will by itself
  after the keepalive (30 s) runs out. On a clean stop the Pi sends "offline"
  itself.
* **Threads, one subtle point.** paho calls our acknowledgement callback while
  holding its own internal lock. So we never hold our own lock while calling
  `publish()`; otherwise the two threads could wait for each other forever
  (deadlock). There is a test for the hardest case: an acknowledgement that
  arrives before `publish()` has even returned.

### 7.5 Local Notification: `ambientsense/notification/notifier.py`

The same hardware-abstraction idea as the sensors. A *display* has one
method, `show(lines)`:

* `OledDisplay` draws on the SSD1306 with luma.oled (Pi);
* `ConsoleDisplay` prints the same lines in a box (laptop).

`notification.backend` in `config.yaml` picks one. The `Notifier` decides
what to show: "EVENT B1", the label from `notification.labels` (cut to
`max_label_chars`), and the local time. After `display_s` it goes back to
`idle_text`. A new event replaces the current one at once, because the latest
event is what matters.

### 7.6 PC dashboard: `pc_ui/`

* `pc_ui/dashboard.py` subscribes to the three topics and runs a tiny local
  web server (Python standard library only). The page
  `pc_ui/static/index.html` asks `/api/state` every `refresh_ms` and draws it.
* **Display only, as the brief requires.** `pc_ui/state.py` stores the last
  health report, the online flag and the event list, and nothing more. The
  only logic is bookkeeping: drop duplicate ids, and mark the Pi offline if
  it said so (or its last will arrived) or if no health report came for
  `health_stale_s`.
* The page shows: an online/offline dot, uptime, CPU, temperature, MQTT and
  outbox state, a sensor health table (unhealthy rows in red), and the event
  log, newest first, with local time, label, score, sensors and features.

*Presentation lines:* "Every event is logged locally first, then stored in a
SQLite outbox and published with MQTT QoS 1. It is deleted only after the
broker confirms, so a network outage loses nothing. A retained status with an
MQTT last will lets the dashboard show the Pi going offline even after a power
cut."

## 2. Run everything on your laptop (PowerShell)

### One-time setup

```powershell
cd C:\path\to\repo
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt     # now also installs paho-mqtt and psutil

# Mosquitto broker (Eclipse Foundation package)
winget install EclipseFoundation.Mosquitto
```

If `winget` is not available, use the Windows installer from
mosquitto.org/download. It installs to `C:\Program Files\mosquitto`.

### Run it: three PowerShell windows, all in the repo folder with the venv active

**Window 1: the broker**

```powershell
& "C:\Program Files\mosquitto\mosquitto.exe" -v
```

Expected: `mosquitto version 2.x.x running` and
`Opening ipv4 listen socket on port 1883`. With no config file, Mosquitto 2
listens on this PC only, which is all the laptop test needs.

**Window 2: the dashboard**

```powershell
python -m pc_ui.dashboard
```

Expected: `Dashboard: http://127.0.0.1:8080` and
`Connected to broker, subscribing to [...]`. Open http://127.0.0.1:8080. It
shows "Pi offline: no data from the Pi yet".

**Window 3: the edge node (simulated Pi)**

```powershell
python -m ambientsense.main --scenario scenarios\demo_all.yaml
```

The run takes 55 s in real time (`simulation.speed: 1`). Expected in the
terminal:

```
| AmbientSense ready   |
... INFO ...mqtt_publisher: MQTT connected to localhost:1883
| EVENT B1             |
| Knock on table       |
... INFO ambientsense: EVENT B1 (Knock on table) score=4.95 at ...      (about 3 s)
| EVENT A1             |
| Person approaching   |
... INFO ambientsense: EVENT A1 (Person approaching) score=1.03 at ...  (about 9 s)
| EVENT C5             |
| Light left on        |
... INFO ambientsense: EVENT C5 (Light left on) score=6.0 at ...        (about 49 s)
... INFO ...mqtt_publisher: MQTT disconnected (shutdown)
... INFO ambientsense: Done: 3 events, 0 still waiting in the outbox
```

The clap at 14 s is correctly ignored. In the browser, the dot turns green,
the sensor table fills (5 sensors `ok`), and the three events appear as they
happen. When the run ends, the dot turns red ("Pi reported offline").
`data\events.jsonl` holds the three events: `Get-Content data\events.jsonl`.

### Try the outage (the reliability demo)

1. Start window 3 again, and after the knock (about 5 s) press **Ctrl+C** in
   window 1 to stop the broker. Window 3 logs
   `WARNING ... MQTT disconnected ...; events will wait in the outbox`.
2. A1 still appears on the console box and in `data\events.jsonl`; the
   dashboard does not get it.
3. Restart the broker in window 1. Within `retry_max_s` (30 s) window 3 logs
   `MQTT connected`, and A1 appears on the dashboard: it was resent from the
   outbox.

If the run ends while the broker is down, the events stay in
`data\outbox.sqlite` and are sent at the start of the next run.

### Tests

```powershell
# Make mosquitto.exe findable for the two real-broker tests (this window only)
$env:Path += ";C:\Program Files\mosquitto"

python -m pytest tests\test_eventlog.py tests\test_communication.py tests\test_notification.py tests\test_dashboard.py tests\test_main.py -v
python -m pytest
```

Expected: the five files give `26 passed`. The whole suite gives `98 passed`
in about 35 s. If `mosquitto` is not on PATH, the two real-broker tests
(`test_real_broker_outage_and_resend`, `test_end_to_end_pi_to_dashboard_through_real_broker`)
show as `SKIPPED` and everything else still passes. The tests start their own
Mosquitto on a free port, so they do not clash with window 1.

How the outage test avoids a race: the broker runs the whole time and a small
TCP relay (`tests/netrelay.py`) between the publisher and the broker plays the
network. The test subscriber connects and waits for the broker's subscription
confirmation (SUBACK) first; only then does the relay come "up". The resent
event can therefore never arrive before anyone is listening. The dashboard
end-to-end test likewise waits for the dashboard's SUBACK
(`client.subscribed`) instead of sleeping.

What the tests cover, as you asked:

| Requirement | Test |
| --- | --- |
| Event logged correctly | `test_event_logged_with_all_required_fields`, rotation, damaged line |
| Outbox queues and resends | `test_event_queued_while_offline_then_sent_on_connect`, `test_unacknowledged_event_is_resent_after_reconnect`, `test_real_broker_outage_and_resend` |
| Health message format | `test_health_message_format` |
| Dashboard receives a simulated event | `test_dashboard_receives_a_simulated_event`, `test_http_api_serves_the_state`, `test_end_to_end_pi_to_dashboard_through_real_broker` |

### The most likely errors

1. **Mosquitto: `Error: Only one usage of each socket address ...` /
   `Address already in use`.** A Mosquitto Windows service is already
   running on port 1883. Either just use it (skip window 1) or stop it from an
   administrator PowerShell with `Stop-Service mosquitto`.
2. **Dashboard: `OSError: [WinError 10048]` on port 8080.** Another program
   uses 8080. Change `ui.http_port` in `config.yaml` (for example to 8081)
   and open that port in the browser.
3. **Edge node keeps logging nothing about MQTT and the dashboard stays
   empty.** The broker is not running or `communication.mqtt.host` is wrong.
   Events are not lost: check `Done: N events, N still waiting in the outbox`
   at the end, then start the broker.
4. **`ModuleNotFoundError: No module named 'paho'`.** Run
   `python -m pip install -r requirements-dev.txt` again: paho-mqtt and
   psutil were added to `requirements.txt`.
5. **`ModuleNotFoundError: No module named 'pc_ui'`.** Run the dashboard with
   `python -m pc_ui.dashboard` from the repo root, not
   `python pc_ui\dashboard.py`.

## 3. On the real Pi and PC (later)

* `config.yaml` on the Pi: `notification.backend: "oled"`,
  `communication.mqtt.host: "<PC IP on the hotspot>"`, `system.mode: "real"`.
* PC broker must accept the Pi: start it with
  `mosquitto -v -c pc_ui\mosquitto.conf` (listens on all interfaces, no
  passwords, for the closed demo hotspot only), and allow port 1883 through
  Windows Firewall when asked.
* Keep `ui.http_host: 127.0.0.1`; the dashboard is only for the PC itself.
* With `simulation.speed` other than 1, simulated time runs faster than real
  time, so event timestamps run ahead of the clock on the wall. Real mode
  always uses real time.
