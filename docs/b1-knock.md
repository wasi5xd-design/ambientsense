# B1: single knock on the table

Code: `ambientsense/detection/features.py` (features), `ambientsense/detection/b1_knock.py`
(fusion rule). Every number below comes from `config.yaml`
(`events.B1`, `cleaning.mic`, `cleaning.accel`).

## 1. The features in simple English

### Microphone: "was there a short, sudden sound?"

1. **Short windows.** Audio arrives at 48,000 numbers per second. We cut it
   into 10 ms frames (`cleaning.mic.frame_ms`) and compute the **RMS** of each
   frame. RMS is the "average loudness" of the frame: square every value, take
   the mean, take the square root. A knock lasts a few tens of ms, so it fills
   1 to 3 frames.
2. **Background level (noise floor).** We keep the RMS of the quiet frames
   from the last 2 s (`noise_floor_window_s`) and take their **median**. The
   median ignores a few loud frames, so the floor follows the room, not the
   knocks.
3. **Impulse.** A frame is loud when `RMS / floor > audio_rms_ratio` (6).
   A ratio adapts to the room by itself: in a noisier room the floor goes up
   and so does the level needed to trigger.
4. **Short only.** Loud frames closer than `impulse_merge_s` form one impulse.
   If it lasts longer than `audio_max_duration_s` (0.15 s), it is speech or
   music, not a knock, and it is dropped.

*Presentation line:* "We compare short-window audio energy with an adaptive
noise floor, so the detector works in a quiet lab and a noisy seminar room
without retuning an absolute level."

### Accelerometer: "did the table itself get hit?"

1. **Remove gravity.** At rest the sensor reads about 1 g on the vertical axis.
   Gravity is constant and vibration is fast, so the average of the last
   0.2 s (`cleaning.accel.gravity_window_s`) on each axis is our gravity
   estimate. We subtract it.
2. **Magnitude.** We combine what is left on the three axes:
   `sqrt(dx² + dy² + dz²)`. Using the magnitude means it works however the
   board is stuck to the table.
3. **Peak.** Magnitude above `accel_peak_g` (0.05 g) is a peak. Samples above
   the threshold closer than `peak_merge_s` are one peak; its time is the
   strongest sample. At 500 Hz that time is accurate to 2 ms.

*Presentation line:* "Subtracting a moving average removes gravity, so we
measure only the vibration, and the magnitude makes it independent of how the
sensor is mounted."

### Fusion: the time-correlation rule (decision-level fusion)

Each sensor first decides on its own ("I saw an impulse at time t"). Then
one rule combines them:

1. **Pair.** A mic impulse and an accelerometer peak no more than
   `max_offset_s` (80 ms) apart are one knock candidate.
   *Clap:* sound only, no pair, rejected. *Leaning on the table:* vibration
   only, no pair, rejected.
2. **Single.** No other impulse on either sensor within `isolation_s` (0.6 s)
   before or after. *Two knocks 0.3 s apart* are a sequence (event B2), so both
   are rejected as "not single".
3. **Cooldown.** No second B1 within `cooldown_s`.

Because of rule 2, the system has to wait 0.6 s after a knock to be sure no
second knock follows. The B1 notification appears about 0.7 s after the knock,
but the event's timestamp is the knock time itself.

Each detection carries a **score**: the weaker sensor's margin over its
threshold (1.0 = just passed). Each rejection carries its **reason**. The
reasons are useful for the true-negative part of the demo.

*Why rules and not ML (brief option A):* a knock is a short impulse on two
sensors at the same moment. That is exactly what a threshold on each sensor
plus a time window describes. It needs no training data, runs in
microseconds, and every decision can be explained.

## 2. Run it on Windows (PowerShell)

Run these from the repo folder (the one that contains `README.md`):

```powershell
cd C:\path\to\repo
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt

# All B1 tests
python -m pytest tests\test_b1_knock.py -v

# Everything
python -m pytest

# One scenario with full output
python tools\run_scenario.py scenarios\b1_knock.yaml

# All four B1 scenarios, summary lines only
foreach ($s in Get-ChildItem scenarios\b1_*.yaml) {
    Write-Host "== $($s.Name)"
    python tools\run_scenario.py $s.FullName | Select-String "DETECTED|B1:|RESULT"
}
```

### Expected output

`pytest tests\test_b1_knock.py -v` gives 14 tests, all `PASSED`, ending with
`14 passed`. The full suite gives `35 passed`.

The `foreach` loop prints:

```
== b1_knock.yaml
  t= 3.002s  DETECTED B1 score=5.0 {'audio_peak_rms': 0.2275, 'audio_ratio': 75.6, 'accel_peak_g': 0.25, 'offset_s': 0.003}
  t= 7.006s  DETECTED B1 score=2.99 {'audio_peak_rms': 0.1892, 'audio_ratio': 63.1, 'accel_peak_g': 0.149, 'offset_s': -0.001}
RESULT: PASS (detectors written so far: B1)
== b1_neg_clap.yaml
  t= 3.005s  B1: sound without table vibration
RESULT: PASS (detectors written so far: B1)
== b1_neg_double_knock.yaml
  t= 3.002s  B1: not single: 2 other impulse(s) within 0.6 s
  t= 3.302s  B1: not single: 2 other impulse(s) within 0.6 s
RESULT: PASS (detectors written so far: B1)
== b1_neg_table_bump.yaml
  t= 3.128s  B1: table vibration without sound
  t= 3.386s  B1: table vibration without sound
RESULT: PASS (detectors written so far: B1)
```

`run_scenario.py` exits with code 0 on PASS and 1 on FAIL (`$LASTEXITCODE`).

### The 3 most likely errors

1. **`Activate.ps1 cannot be loaded because running scripts is disabled`.**
   Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, answer `Y`,
   then activate again.
2. **`'python' is not recognized` or `No module named pytest`.** Either the
   venv is not active (the prompt should start with `(.venv)`) or step 4 was
   skipped. Use `py` instead of `python` if only the launcher is installed.
3. **`Config file not found: config\config.yaml`.** You are not in the repo
   root. `cd` to the folder that contains `README.md` and run the command again.

## 3. Tuning with real sensors when the kit arrives

The simulator numbers are educated guesses. The real thresholds must come from
measurements in the room where we demo. The method:

1. **Record, don't guess.** With the station in its final place, record about
   2 minutes of each situation: silence, normal talking, 20 single knocks
   (soft to hard), 10 claps, 10 times leaning on the table, 10 double knocks.
   (`logging.record_raw: true` will save raw samples to `data/raw/`; that
   recorder is the next small piece of code to write.) Recordings go in the
   repo: the brief asks for tuning data.
2. **Look at the features, not the raw signal.** For every recording, print
   the mic ratio (RMS / floor) and the accelerometer peak for each impulse.
   You get two lists: values from real knocks, and values from things that are
   not knocks.
3. **Put the threshold in the gap.** Example: soft knocks give accel peaks
   from 0.09 g upwards, and walking near the table gives at most 0.02 g. Then
   0.05 g sits in the middle of the gap with margin on both sides. Do the
   same for `audio_rms_ratio`. If the two lists overlap, the other sensor
   resolves it; that is the whole point of fusion.
4. **Measure the time offset.** On the real Pi the audio goes through a
   buffer, so its timestamps can lag the accelerometer by a constant amount.
   Plot `offset_s` over the 20 knocks. If it is, for example, always about
   +25 ms, correct for it (a `timestamp_offset_s` setting in the mic driver)
   and set `max_offset_s` to cover the remaining spread with margin.
5. **Turn recordings into scenarios.** Copy the measured amplitudes, decay
   times and noise levels into the scenario files. The tests then guard the
   real-world thresholds: if anyone changes `config.yaml`, `pytest` says
   at once whether all true positives and true negatives still pass.
6. **Check in the demo room.** On 20 January (9:30-13:30) record 1 minute of
   background in the seminar room. The adaptive noise floor handles most of the
   difference, but confirm that a knock still clears the thresholds with the
   room's noise and table.

Write down the final values and the data that justify them in DECISIONS.md.
"Why 0.05 g?" is a likely question in the oral discussion, and the answer is
"because our soft knocks start at 0.09 g and walking reaches 0.02 g: here is
the data".
