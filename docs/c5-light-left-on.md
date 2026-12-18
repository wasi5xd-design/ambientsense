# C5: light left on in an empty room

Code: `ambientsense/detection/c5_light_left_on.py`. Every number comes from
`config.yaml` (`events.C5`, `cleaning.ultrasonic`, and each sensor's
`health_timeout_s`).

## 1. The logic in simple English

C5 is reported when **three conditions hold together, without a break, for
`window_s` seconds** (30 s in the demo config):

1. **Light on, with hysteresis.** The light becomes ON above `lux_on` (50 lux)
   and only becomes OFF again below `lux_off` (35 lux). Between 35 and 50 it
   keeps its last state. *Why:* without hysteresis, a reading wobbling around a
   single 50 lux line (noise, a cloud) would flip ON/OFF/ON and restart the
   30 s window every time.
2. **PIR silent.** The PIR reports no motion.
3. **Beam empty.** The cleaned ultrasonic distance (same median filter and
   spike rejection as A1) is within `empty_tolerance_m` (0.15 m) of
   `empty_reference_m` (3.20 m, the wall). If something is in the beam, it is
   closer than the wall.

**The window.** The moment all three are true, a timer starts. If any one
breaks (someone moves, someone is in the beam, the light goes off), the timer
resets to zero. When the timer reaches `window_s`, C5 is reported.

**Once per episode.** An episode is one unbroken stretch of "light on, room
empty". It is notified once. A new episode, and a new notification, starts
only after something breaks the conditions, for example someone comes back in
and leaves again. `renotify_s > 0` adds a reminder every N seconds within one
episode (0 = off).

**Lost echoes.** A missing ultrasonic reading (`None`) neither confirms nor
breaks "empty". We keep the last good value, so a 0.5 s dropout does not
restart 30 s of waiting.

**Every rejection has a reason:** "light switched off", "PIR motion: someone
is moving", "ultrasonic sees something at 0.90 m (empty room = 3.20 m)",
"pir gives no data: cannot prove the room is empty". A reason is recorded once
each time the failing condition changes.

## 2. Why absence-of-signal fusion is harder than A1 and B1

A1 and B1 look for something that **happens**: a falling distance, a knock.
C5 has to prove that something is **not** there. That is harder in four ways:

1. **Silence can mean "nobody" or "broken".** A PIR with a loose wire is also
   silent. So silence only counts while the sensor is alive. If a sensor sends
   nothing for longer than its `health_timeout_s`, the state is "unknown" and
   the window resets. *Absence of data is not evidence of absence.* (There is
   a test for exactly this: PIR offline → no C5.)
2. **Each sensor is blind to something.** The PIR does not see a person who
   sits still. The ultrasonic sees only a thin line. C5 therefore needs both,
   and the ultrasonic must positively see the empty-room reference, not just
   "nothing". Remaining blind spot: a person sitting still *outside* the beam
   is invisible to both. That is a limitation to put on the limitations slide.
3. **Proving a negative takes time.** You cannot decide from one sample. You
   have to watch for the whole window, so one glitch can throw away 30 s of
   evidence. That is why we need hysteresis on the light, a median filter on
   the distance, and tolerance for lost echoes.
4. **Slow drifts matter.** Over minutes, daylight changes and the reference
   distance can change if a chair is moved. A1 and B1 are over in seconds;
   C5's inputs have time to drift.

*Presentation line:* "C5 is the only event that fuses three sensors and
decides on the absence of a signal. We require every sensor to be alive and
the ultrasonic to positively see the empty-room wall, so a dead sensor or a
person sitting still cannot be mistaken for an empty room."

*Why rules and not ML:* the event is a definition ("light on AND nobody
there for N seconds"), so a rule states it exactly. There would be nothing
for a model to learn that the rule doesn't already say.

## 3. Run it on Windows (PowerShell)

From the repo folder, with the venv active:

```powershell
.\.venv\Scripts\Activate.ps1

# C5 tests
python -m pytest tests\test_c5_light_left_on.py -v

# Everything
python -m pytest

# The three C5 scenarios, summary lines only
foreach ($s in Get-ChildItem scenarios\c5_*.yaml) {
    Write-Host "== $($s.Name)"
    python tools\run_scenario.py $s.FullName | Select-String "DETECTED|  t=.*C5|RESULT"
}
```

### Expected output

`pytest tests\test_c5_light_left_on.py -v` gives `20 passed`. `python -m pytest`
gives `71 passed` (it takes about 20 s, because the C5 scenarios simulate 60 s
each).

The loop prints:

```
== c5_light_left_on.yaml
  t=40.000s  DETECTED C5 score=5.0 {'lux': 250.2, 'distance_m': 3.199, 'empty_for_s': 30.0, 'pir_silent_for_s': 30.1}
  t= 0.200s  C5: PIR motion: someone is moving
  t=10.000s  C5: ultrasonic sees something at 3.03 m (empty room = 3.20 m)
RESULT: PASS (detectors written so far: A1, B1, C5)
== c5_neg_light_off.yaml
  t= 0.200s  C5: PIR motion: someone is moving
  t= 9.600s  C5: light switched off (nothing left on)
RESULT: PASS (detectors written so far: A1, B1, C5)
== c5_neg_person_still.yaml
  t= 0.200s  C5: PIR motion: someone is moving
  t= 5.000s  C5: ultrasonic sees something at 0.90 m (empty room = 3.20 m)
RESULT: PASS (detectors written so far: A1, B1, C5)
```

The "rejected" lines in the positive scenario are normal: they are the reasons
C5 was not counting yet while the person was still there. The score for C5 is
`lux / lux_on`, so it shows how clearly the light is on.

### The 3 most likely errors

1. **C5 never fires and the reason says "ultrasonic gives no data: cannot
   prove the room is empty"** (or pir / light). That sensor is disabled in
   `config.yaml`, or on the Pi it is not wired or not answering. C5 needs all
   three sensors alive. Check the health lines at the end of `run_scenario.py`,
   and re-enable the sensor or set `events.C5.enabled: false`.
2. **C5 is `MISSING` after you change `window_s`.** The scenario's
   `expected` range was written for 30 s: the person leaves at about 10 s, so
   C5 is due at 10 + `window_s`. Update `after_s` and `before_s` in
   `c5_light_left_on.yaml`, and keep `duration_s` longer than 10 + `window_s`.
3. **The pytest run looks stuck.** It isn't: the C5 scenarios are 60 s of
   simulated data, and the full suite takes about 20 s. Run only one file with
   `python -m pytest tests\test_c5_light_left_on.py`.

## 4. Tuning with real data when the kit arrives

### Measuring the empty-room reference distance

1. Fix the station in its final place and point the ultrasonic at a large,
   flat, hard surface (a wall or a cupboard door, not a curtain).
2. Leave the room empty for 2 minutes with `logging.record_raw: true`.
3. Compute the median and the spread of the cleaned distance. Set
   `empty_reference_m` to the median. Set `empty_tolerance_m` to about 3 times
   the spread, but at least 0.05 m. A smaller tolerance lets a person
   standing against the wall count as "empty"; a larger one makes noise look
   like a person.
4. Measure again on demo day in the seminar room. The reference is a property
   of the room and the layout, which is why it lives in `config.yaml`. Draw
   the beam and the reference wall on the room layout slide.

### Daylight vs artificial light

The VEML7700 measures all the light that reaches it. It cannot tell a lamp
from the sun. On a sunny afternoon, daylight alone can be above `lux_on`, and
C5 would then report "light left on" for an empty room with all the lamps off.

* Point the sensor at the lamp and away from the window (the brief also says
  this). Shield it from the side if needed.
* Measure four cases: lamp on/off at night, lamp on/off at midday. Pick
  `lux_on` and `lux_off` between "lamp off at midday" and "lamp on at night".
  If those two overlap, no single threshold can work. Say so honestly and use
  one of these:
  * close the blinds for the demo;
  * (possible extension) only arm C5 when the light went on as a sudden step,
    because a lamp jumps in under 1 s while daylight changes over minutes.
* Note that the VEML7700 averages over its integration time (100 ms). It
  cannot see the 100 Hz flicker of mains lamps, so flicker is not a usable cue
  with this sensor.

### Choosing the window: demo vs real use

* **Real use:** a room is not really "left with the light on" after 30 s.
  Someone may just have stepped out. A sensible value is 10 to 15 minutes
  (`window_s: 600`-`900`). The longer the window, the fewer false alarms, but
  the later the notification.
* **Demo and video:** a video is at most 60 s and must show 2 detections and
  1 true negative. With `window_s: 30`, two episodes take over 60 s, so you
  would have to speed the video up (with a visible clock and the factor
  stated). With `window_s: 10` everything fits in real time.
* Because it is one config value, you can use a short window for the demo and
  state the real-use value in the presentation. Put a comment next to
  `window_s` saying which one the submitted file uses and why.

Write the measured values and the reasons for them in DECISIONS.md.
