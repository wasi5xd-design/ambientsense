"""Per-sensor feature extraction (R2: cleaning and features).

Each extractor eats raw Samples of one sensor and outputs Impulse objects:
"something sharp happened at time t, this strong". Fusion rules then
combine impulses from different sensors.
"""
from collections import deque
from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class Impulse:
    sensor: str      # "mic" or "accel"
    t: float         # time of the strongest point (shared clock)
    start: float
    end: float
    peak: float      # mic: frame RMS; accel: gravity-free magnitude in g
    ratio: float     # mic: peak / noise floor; accel: peak / threshold

    @property
    def duration(self):
        return self.end - self.start


class _Grouper:
    """Joins consecutive 'loud' points into one impulse. A group ends when no
    loud point arrives for merge_s seconds."""

    def __init__(self, merge_s):
        self.merge_s = merge_s
        self.cur = None    # [start, end, peak_t, peak, ratio]

    def loud(self, t_start, t_end, t_peak, value, ratio):
        if self.cur is None:
            self.cur = [t_start, t_end, t_peak, value, ratio]
        else:
            self.cur[1] = t_end
            if value > self.cur[3]:
                self.cur[2:] = [t_peak, value, ratio]

    def quiet(self, t):
        """Return the finished group (or None) if the gap is long enough."""
        if self.cur is not None and t - self.cur[1] > self.merge_s:
            done, self.cur = self.cur, None
            return done
        return None


class AudioImpulseDetector:
    """Microphone feature: short-window energy compared with the background.

    1. Cut audio into frames of frame_ms and compute RMS (loudness) per frame.
    2. Noise floor = median RMS of recent quiet frames. Median ignores the
       odd loud frame, so the floor follows the room, not the knocks.
    3. A frame is 'loud' if RMS / floor > audio_rms_ratio. Using a ratio, not
       an absolute level, keeps working when the room gets noisier.
    4. Loud frames close together form one impulse. Impulses longer than
       audio_max_duration_s (speech, music) are not knocks and are dropped.
    """

    def __init__(self, clean_cfg, b1_cfg):
        self.frame_s = clean_cfg["frame_ms"] / 1000.0
        self.floor_window_s = clean_cfg["noise_floor_window_s"]
        self.floor_min_s = clean_cfg["noise_floor_min_s"]
        self.ratio_thr = b1_cfg["audio_rms_ratio"]
        self.max_dur = b1_cfg["audio_max_duration_s"]
        self.group = _Grouper(clean_cfg["impulse_merge_s"])
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_t = None            # time of buf[0]
        self.quiet_frames = deque()  # (t, rms) of quiet frames for the noise floor
        self.too_long = []           # loud sounds dropped for being too long
        self.covered_until = -math.inf

    def process(self, sample):
        pcm, rate = sample.data["pcm"], sample.data["rate_hz"]
        n = max(1, int(round(self.frame_s * rate)))
        if self.buf_t is None or self.buf.size == 0:
            self.buf_t = sample.t
        self.buf = np.concatenate([self.buf, pcm])      # leftovers from last block first
        self.covered_until = sample.t + pcm.size / rate
        out = []
        while self.buf.size >= n:
            frame, self.buf = self.buf[:n], self.buf[n:]
            t = self.buf_t
            self.buf_t += n / rate
            out += self._frame(t, float(np.sqrt(np.mean(frame.astype(np.float64) ** 2))))
        return out

    def _frame(self, t, rms):
        q = self.quiet_frames
        while q and t - q[0][0] > self.floor_window_s:
            q.popleft()
        if not q or t - q[0][0] < self.floor_min_s:
            q.append((t, rms))       # still learning the background
            return []
        floor = max(float(np.median([r for _, r in q])), 1e-9)
        ratio = rms / floor
        if ratio > self.ratio_thr:
            self.group.loud(t, t + self.frame_s, t + self.frame_s / 2, rms, ratio)
            return []
        q.append((t, rms))
        g = self.group.quiet(t)
        if g is None:
            return []
        imp = Impulse("mic", g[2], g[0], g[1], g[3], g[4])
        if imp.duration > self.max_dur:
            self.too_long.append(imp)
            return []
        return [imp]


class AccelPeakDetector:
    """Accelerometer feature: vibration peak with gravity removed.

    1. Gravity is (almost) constant, vibration is fast. The average of the last
       gravity_window_s of samples estimates gravity on each axis.
    2. Subtract it and take the 3-axis magnitude: what is left is vibration,
       whatever way the sensor is mounted.
    3. Magnitude > accel_peak_g is 'loud'; close loud samples form one peak.
    """

    def __init__(self, clean_cfg, b1_cfg):
        self.window_s = clean_cfg["gravity_window_s"]
        self.thr = b1_cfg["accel_peak_g"]
        self.group = _Grouper(clean_cfg["peak_merge_s"])
        self.hist = deque()          # (t, ax, ay, az)
        self.sums = [0.0, 0.0, 0.0]
        self.count = 0
        self.covered_until = -math.inf

    def process(self, sample):
        d = sample.data
        t, a = sample.t, (d["ax_g"], d["ay_g"], d["az_g"])
        self.covered_until = t
        out = []
        h = self.hist
        if h and t - h[0][0] >= self.window_s:          # gravity estimate is ready
            g = [s / len(h) for s in self.sums]
            mag = math.sqrt(sum((a[i] - g[i]) ** 2 for i in range(3)))
            if mag > self.thr:
                self.group.loud(t, t, t, mag, mag / self.thr)
            else:
                done = self.group.quiet(t)
                if done is not None:
                    out.append(Impulse("accel", done[2], done[0], done[1], done[3], done[4]))
        h.append((t, *a))
        for i in range(3):
            self.sums[i] += a[i]
        while t - h[0][0] > self.window_s:
            old = h.popleft()
            for i in range(3):
                self.sums[i] -= old[i + 1]
        self.count += 1
        if self.count % 100000 == 0:   # stop float rounding piling up over hours
            self.sums = [sum(x[i + 1] for x in h) for i in range(3)]
        return out


class UltrasonicCleaner:
    """Ultrasonic cleaning (R2): turns raw HC-SR04 readings into trustworthy ones.

    1. None (no echo, out of range) is dropped.
    2. Median filter: the output is the median of the last median_window valid
       readings. One wild reading cannot move a median, but a real change
       (a person stepping into the beam) takes over after a few readings.
    3. Outlier rejection: a raw reading further than max_jump_m from that
       median is discarded, so a spike never counts as valid evidence.
    process() returns the filtered distance, or None if the reading was rejected.
    """

    def __init__(self, clean_cfg):
        self.raw = deque(maxlen=clean_cfg["median_window"])
        self.max_jump = clean_cfg["max_jump_m"]

    def process(self, distance_m):
        if distance_m is None:
            return None
        self.raw.append(distance_m)
        med = float(np.median(self.raw))
        if abs(distance_m - med) > self.max_jump:
            return None
        return med


class DistanceTrend:
    """Sliding window of cleaned distances and its trend features.

    slope:  least-squares line through (t, distance): metres per second,
            negative = getting closer. Uses every point, so it is robust to noise.
    drop:   first minus last distance in the window (metres moved closer).
    valid_ratio: accepted readings / readings expected in the window. Low ratio
            = the beam is not seeing a solid target (soft clothing, bad angle).
    """

    def __init__(self, window_s, rate_hz):
        self.window_s = window_s
        self.expected = window_s * rate_hz
        self.points = deque()        # (t, cleaned distance)

    def add(self, t, d):
        if d is not None:
            self.points.append((t, d))
        while self.points and self.points[0][0] < t - self.window_s:
            self.points.popleft()

    def features(self):
        p = self.points
        if len(p) < 3:
            return None
        ts = np.array([x[0] for x in p])
        ds = np.array([x[1] for x in p])
        tm = ts - ts.mean()
        slope = float(np.sum(tm * (ds - ds.mean())) / np.sum(tm ** 2))
        return {"slope_mps": slope, "start_m": float(ds[0]), "end_m": float(ds[-1]),
                "drop_m": float(ds[0] - ds[-1]), "valid_ratio": min(1.0, len(p) / self.expected)}
