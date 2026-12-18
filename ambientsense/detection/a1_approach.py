"""A1: person approaching the station (ultrasonic + PIR).

Decision-level fusion inside a state machine:

  IDLE --(distance trend falling)--> APPROACHING
  APPROACHING --(drop big enough AND PIR motion within lookback)--> ARRIVED: report A1
  APPROACHING --(trend stops without confirmation)--> IDLE: rejected, with reason
  ARRIVED --(cooldown passed AND distance no longer falling)--> IDLE

The ultrasonic sensor says "something is getting closer"; the PIR says "it is a
warm moving body". Either one alone is rejected: a rolling chair has no PIR,
a person walking across the room has no falling distance.
"""
import math

from .events import DetectedEvent, Rejection
from .features import DistanceTrend, UltrasonicCleaner

IDLE, APPROACHING, ARRIVED = "idle", "approaching", "arrived"


class ApproachDetector:
    event = "A1"
    sensors = ("ultrasonic", "pir")

    def __init__(self, cfg):
        a1 = cfg["events"]["A1"]
        self.max_start = a1["max_start_distance_m"]
        self.min_drop = a1["min_distance_drop_m"]
        self.max_slope = a1["max_slope_mps"]
        self.min_valid = a1["min_valid_ratio"]
        self.lookback = a1["pir_lookback_s"]
        self.cooldown = a1["cooldown_s"]
        self.cleaner = UltrasonicCleaner(cfg["cleaning"]["ultrasonic"])
        self.trend = DistanceTrend(a1["window_s"], cfg["sensors"]["ultrasonic"]["rate_hz"])
        self.state = IDLE
        self.last_motion_t = -math.inf      # last time the PIR reported motion
        self.pir_on = False
        self.pir_episode_had_approach = False
        self.best = None                    # strongest trend seen while APPROACHING
        self.last_event_t = -math.inf
        self.rejections = []
        self.transitions = []               # (t, from, to): to show and test the state machine

    # -- inputs ---------------------------------------------------------------
    def process(self, sample):
        if sample.sensor == "pir":
            self._pir(sample.t, sample.data["motion"])
            return []
        if sample.sensor == "ultrasonic":
            d = self.cleaner.process(sample.data["distance_m"])
            self.trend.add(sample.t, d)
            return self._step(sample.t)
        return []

    def _pir(self, t, motion):
        if motion:
            self.last_motion_t = t
            if not self.pir_on:
                self.pir_on, self.pir_episode_had_approach = True, False
        elif self.pir_on:
            # Motion episode over. If the distance never fell during it, say so.
            self.pir_on = False
            if not self.pir_episode_had_approach and self.state == IDLE:
                self.rejections.append(Rejection(
                    "A1", t, "PIR motion but distance not falling (not towards the station)"))

    # -- state machine --------------------------------------------------------
    def _falling(self, f):
        """Trend conditions from the ultrasonic sensor alone."""
        return (f is not None and f["valid_ratio"] >= self.min_valid
                and f["slope_mps"] <= self.max_slope and f["start_m"] <= self.max_start)

    def _go(self, t, new):
        self.transitions.append((round(t, 3), self.state, new))
        self.state = new

    def _step(self, t):
        f = self.trend.features()
        falling = self._falling(f)
        if self.state == IDLE:
            if falling:
                self.best = f
                self._go(t, APPROACHING)
        elif self.state == APPROACHING:
            if self.pir_on or t - self.last_motion_t <= self.lookback:
                self.pir_episode_had_approach = True
            if falling:
                if f["drop_m"] > self.best["drop_m"]:
                    self.best = f
                pir_ok = t - self.last_motion_t <= self.lookback
                if f["drop_m"] >= self.min_drop and pir_ok:
                    self._go(t, ARRIVED)
                    return self._report(t, f)
            else:
                self._reject(t)
                self._go(t, IDLE)
        elif self.state == ARRIVED:
            if t - self.last_event_t >= self.cooldown and not falling:
                self._go(t, IDLE)
        return []

    def _feats(self, f, t):
        out = {k: round(v, 3) for k, v in f.items()}
        out["pir_motion_ago_s"] = (round(t - self.last_motion_t, 2)
                                   if self.last_motion_t > -math.inf else None)
        return out

    def _report(self, t, f):
        if t - self.last_event_t < self.cooldown:
            self.rejections.append(Rejection("A1", t, "cooldown", self._feats(f, t)))
            return []
        self.last_event_t = t
        # Score = weaker of the two distance margins (1.0 = just passed).
        score = min(f["drop_m"] / self.min_drop, f["slope_mps"] / self.max_slope)
        return [DetectedEvent("A1", t, round(score, 2), self.sensors, self._feats(f, t))]

    def _reject(self, t):
        f = self.best
        if f["drop_m"] < self.min_drop:
            reason = f"distance fell only {f['drop_m']:.2f} m (need {self.min_drop})"
        else:
            reason = "distance fell but no PIR motion (object, not a person)"
        self.rejections.append(Rejection("A1", t, reason, self._feats(f, t)))
