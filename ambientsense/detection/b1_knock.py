"""B1: single knock on the table (microphone + accelerometer).

Decision-level fusion with a rule:
  1. Pair: a mic impulse and an accel peak within max_offset_s of each other
     = one knock candidate. Sound alone (clap) or vibration alone (leaning on
     the table) never forms a pair.
  2. Single: no other impulse on either sensor within isolation_s before or
     after the candidate. Two knocks 0.3 s apart are a sequence (B2), not B1.
  3. Cooldown: no second B1 within cooldown_s.
Because of rule 2, the decision is made isolation_s after the knock, once
both sensors have delivered data up to that time.
"""
import math

from .events import DetectedEvent, Rejection
from .features import AccelPeakDetector, AudioImpulseDetector


class KnockDetector:
    event = "B1"
    sensors = ("mic", "accel")

    def __init__(self, cfg):
        b1 = cfg["events"]["B1"]
        clean = cfg["cleaning"]
        self.max_offset = b1["max_offset_s"]
        self.iso = b1["isolation_s"]
        self.cooldown = b1["cooldown_s"]
        self.audio_thr = b1["audio_rms_ratio"]
        self.accel_thr = b1["accel_peak_g"]
        self.mic = AudioImpulseDetector(clean["mic"], b1)
        self.acc = AccelPeakDetector(clean["accel"], b1)
        # An impulse is final this long after it happened (merge gap + one frame).
        self.final_s = (max(clean["mic"]["impulse_merge_s"], clean["accel"]["peak_merge_s"])
                        + clean["mic"]["frame_ms"] / 1000.0)
        self.impulses = []      # every recent impulse, paired or not (for isolation)
        self.paired = set()     # ids of impulses already used in a candidate
        self.reported = set()   # ids of unpaired impulses already explained
        self.candidates = []    # (t, audio Impulse, accel Impulse) waiting for a decision
        self.last_event_t = -math.inf
        self.rejections = []

    def process(self, sample):
        if sample.sensor == "mic":
            self.impulses += self.mic.process(sample)
        elif sample.sensor == "accel":
            self.impulses += self.acc.process(sample)
        else:
            return []
        now = min(self.mic.covered_until, self.acc.covered_until)   # both sensors have data up to here
        self._pair()
        self._explain_unpaired(now)
        out = self._decide(now)
        self._prune(now)
        return out

    def _pair(self):
        audio = [i for i in self.impulses if i.sensor == "mic" and id(i) not in self.paired]
        accel = [i for i in self.impulses if i.sensor == "accel" and id(i) not in self.paired]
        for a in audio:
            near = [v for v in accel if id(v) not in self.paired
                    and abs(a.t - v.t) <= self.max_offset]
            if near:
                v = min(near, key=lambda v: abs(a.t - v.t))
                self.paired |= {id(a), id(v)}
                # Accel time is the knock time: 2 ms resolution vs 10 ms audio frames.
                self.candidates.append((v.t, a, v))

    def _explain_unpaired(self, now):
        """An impulse with no partner after max_offset_s will never pair: say why."""
        for i in self.impulses:
            if (id(i) in self.paired or id(i) in self.reported
                    or now < i.t + self.max_offset + self.final_s):
                continue
            self.reported.add(id(i))
            reason = ("sound without table vibration" if i.sensor == "mic"
                      else "table vibration without sound")
            self.rejections.append(Rejection("B1", i.t, reason,
                                             {"sensor": i.sensor, "peak": round(i.peak, 4)}))

    def _decide(self, now):
        out, waiting = [], []
        for c in self.candidates:
            t, a, v = c
            if now < t + self.iso + self.max_offset + self.final_s:
                waiting.append(c)            # the isolation window is not complete yet
                continue
            feats = {"audio_peak_rms": round(a.peak, 4), "audio_ratio": round(a.ratio, 1),
                     "accel_peak_g": round(v.peak, 3), "offset_s": round(a.t - v.t, 4)}
            others = [i for i in self.impulses
                      if i is not a and i is not v and abs(i.t - t) <= self.iso]
            if others:
                self.rejections.append(Rejection(
                    "B1", t, f"not single: {len(others)} other impulse(s) within "
                             f"{self.iso} s", feats))
            elif t - self.last_event_t < self.cooldown:
                self.rejections.append(Rejection("B1", t, "cooldown", feats))
            else:
                self.last_event_t = t
                # Score = the weaker sensor's margin over its threshold.
                score = min(a.ratio / self.audio_thr, v.peak / self.accel_thr)
                out.append(DetectedEvent("B1", t, round(score, 2), self.sensors, feats))
        self.candidates = waiting
        return out

    def _prune(self, now):
        """Forget impulses too old to matter for any future decision."""
        keep_s = 2 * self.iso + self.max_offset + self.final_s
        old = [i for i in self.impulses if i.t < now - keep_s]
        if old:
            self.impulses = [i for i in self.impulses if i.t >= now - keep_s]
            for i in old:
                self.paired.discard(id(i))
                self.reported.discard(id(i))
