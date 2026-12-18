# A1: person approaching the station

Code: `ambientsense/detection/features.py` (`UltrasonicCleaner`, `DistanceTrend`)
and `ambientsense/detection/a1_approach.py` (the state machine). Every number
comes from `config.yaml` (`events.A1`, `cleaning.ultrasonic`,
`sensors.ultrasonic.rate_hz`).

## 1. The features in simple English

### Ultrasonic: "is something getting closer?"

1. **Drop invalid readings.** No echo, or out of the 0.02-4 m range, arrives
   as `None` and is ignored.
2. **Median filter.** We keep the last 5 valid readings
   (`cleaning.ultrasonic.median_window`) and use their median. One crazy
   reading (an echo off a sleeve) cannot move a median. A real change, like a
   person stepping into the beam, takes over after 3 readings (0.15 s).
3. **Outlier rejection.** A raw reading more than 0.5 m (`max_jump_m`) away
   from that median is thrown away, so a spike never counts as evidence.
4. **Trend over the window.** We keep the cleaned distances from the last 3 s
   (`events.A1.window_s`) and compute:
   * **slope**: the best straight line through all the points, in m/s.
     Negative means getting closer. Because it uses every point, noise
     averages out.
   * **drop**: first distance minus last distance in the window.
   * **valid ratio**: readings kept divided by readings expected (3 s × 20 Hz
     = 60). If the beam keeps missing (soft clothes, bad angle), we do not trust
     the trend.

   The trend counts as "falling" when slope ≤ -0.15 m/s (`max_slope_mps`),
   valid ratio ≥ 0.6, and the window starts within 3.5 m
   (`max_start_distance_m`).

### PIR: "is it a person?"

The PIR only fires for a warm, moving body. We remember the last time it
reported motion. It confirms the approach if that was no more than 3 s ago
(`pir_lookback_s`). The lookback is needed because the PIR reacts best to
sideways movement. Someone walking straight at it may trigger it a bit before
or after the distance starts falling.

### Fusion: the state machine

```
            trend falling                     drop >= 0.8 m AND PIR within 3 s
  IDLE  ------------------->  APPROACHING  ----------------------------------->  ARRIVED
   ^                             |                                     (report A1)   |
   |   trend stops, not confirmed: rejected with reason                              |
   +-----------------------------+                                                   |
   +---------------- cooldown (5 s) passed AND distance no longer falling -----------+
```

* **IDLE → APPROACHING:** the ultrasonic trend is falling. Nothing is
  reported yet.
* **APPROACHING → ARRIVED:** the distance has dropped by at least 0.8 m
  (`min_distance_drop_m`) **and** the PIR saw motion in the lookback. A1 is
  reported here, once.
* **APPROACHING → IDLE:** the trend stopped before both were true. The
  reason is saved: "distance fell but no PIR motion (object, not a person)" or
  "distance fell only 0.4 m".
* **ARRIVED → IDLE:** only after the cooldown **and** once the distance stops
  falling. One walk can therefore never give two A1 events.

If the PIR fires but the distance never falls, the state never leaves IDLE.
When the motion ends, the reason "PIR motion but distance not falling" is
saved.

*Presentation lines:* "The ultrasonic says something is getting closer, the
PIR says it is a person. A rolling chair has no PIR, a person crossing the room
has no falling distance, so each alone is rejected. A state machine reports the
approach once per walk, not 20 times a second."

*Why rules and not ML:* approaching is a slope plus a yes/no from the PIR.
A threshold on each is fully explainable, and we have no labelled dataset.

## 2. Run it on Windows (PowerShell)

From the repo folder, with the venv already set up (see `docs/b1-knock.md`):

```powershell
.\.venv\Scripts\Activate.ps1

# A1 tests
python -m pytest tests\test_a1_approach.py -v

# Everything
python -m pytest

# The three A1 scenarios, summary lines only
foreach ($s in Get-ChildItem scenarios\a1_*.yaml) {
    Write-Host "== $($s.Name)"
    python tools\run_scenario.py $s.FullName | Select-String "DETECTED|A1|RESULT"
}
```

### Expected output

`pytest tests\test_a1_approach.py -v` gives `16 passed` (8 A1 cases plus 8
"no false A1" checks on the B1, C5 and fault scenarios). `python -m pytest`
gives `51 passed`.

The loop prints:

```
== a1_approach.yaml
  t= 3.350s  DETECTED A1 score=1.01 {'slope_mps': -0.253, 'start_m': 3.201, 'end_m': 2.392, 'drop_m': 0.809, 'valid_ratio': 1.0, 'pir_motion_ago_s': 0.05}
  A1 expected in 2.0-7.0 s: found at 3.350 s
RESULT: PASS (detectors written so far: A1, B1)
== a1_neg_object_no_pir.yaml
  t= 7.200s  A1: distance fell but no PIR motion (object, not a person)
RESULT: PASS (detectors written so far: A1, B1)
== a1_neg_pir_only.yaml
  t= 7.000s  A1: PIR motion but distance not falling (not towards the station)
RESULT: PASS (detectors written so far: A1, B1)
```

The score is about 1.0 because A1 is reported at the first moment both
conditions hold (1.35 s into the walk). That is good for reaction time on the
OLED.

### The 3 most likely errors

1. **`KeyError: 'A1'` or `KeyError: 'median_window'`.** Your `config.yaml`
   is older than the code. Use the `config.yaml` from this version of the repo.
2. **`A1 expected in 2.0-7.0 s: MISSING` after you change thresholds.** For
   example, `min_distance_drop_m` is now larger than the walk in the scenario
   (3.2 m → 0.6 m = 2.6 m). Print the rejection reasons: they say which
   condition failed.
3. **Tests pass alone but fail when run from another folder
   (`Scenario file not found`).** Run pytest from the repo root, where
   `pyproject.toml` is.

## 3. Tuning with real data when the kit arrives

### PIR field of view vs ultrasonic beam

The PIR sees a wide cone (about 110-120°, up to about 7 m). The ultrasonic
sees an almost straight line (about 15°). A1 needs both to see the same walk.

* Mount the PIR slightly to the side of the ultrasonic beam, as the brief
  says. A person walking down the beam then also moves sideways relative to
  the PIR, which is what the PIR detects best.
* Test: walk the approach path 10 times. In the saved samples, check the
  time between the first PIR motion and the start of the distance drop. Set
  `pir_lookback_s` to cover the largest gap you measured plus about 1 s.
* Also walk across the room outside the beam. The PIR must fire and A1 must
  not. That is the live true-negative case.
* Draw both cones on the room layout diagram. It is a required slide, and it
  explains why A1 works only along that path.

### Clothing absorbs ultrasound

Soft fabric absorbs the ping, and a tilted body reflects it away. You get
missing echoes (`None`) and some wild values. Our protections are the median
filter, the outlier rejection and `min_valid_ratio`.

* Test with a wool jumper or coat and with a T-shirt. For each walk, look at
  the `valid_ratio` and the noise of the cleaned distance.
* If coats give a valid ratio of about 0.5, lower `min_valid_ratio` to about
  0.4. Do not go much lower, or noise starts to look like a trend.
* If spikes still get through, make `median_window` bigger (7). The cost is a
  little more delay, about 0.1 s.
* Measure the empty-room distance (the wall) and write it down. C5 uses it
  too (`events.C5.empty_reference_m`).

### Walking speed

Record slow, normal and fast walks. The slowest walk gives the least negative
slope: set `max_slope_mps` about halfway between that slope and the noise
slope of an empty room (close to 0). Set `min_distance_drop_m` below the drop
a slow walker makes in one `window_s`.

### PIR warm-up time

The HC-SR501 needs about a minute after power-up to settle, and it can fire
falsely during that time. `sensors.pir.warmup_s` (60 s) covers this. The real
PIR driver will return no readings during the warm-up, so its health shows
`starting`, and A1 simply cannot be confirmed yet. On demo day, power the
station at least a minute before you start, and check on the dashboard that
the PIR shows `ok`. Also set the PIR's hold-time trimmer to its minimum (a few
seconds). A long hold keeps the output HIGH and makes the lookback
meaningless. The simulator's scenarios start after the warm-up.

Write the measured values and the reasons for them in DECISIONS.md.
