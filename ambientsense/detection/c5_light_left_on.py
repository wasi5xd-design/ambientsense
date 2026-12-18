"""C5: light left on in an empty room (light sensor + PIR + ultrasonic).

Absence-of-signal fusion. Three conditions must ALL hold, continuously, for
window_s seconds:
  1. Light ON   - lux above lux_on; it only counts as OFF again below lux_off
                  (hysteresis, so a value wobbling around one threshold
                  cannot switch the state back and forth).
  2. PIR silent - no motion reported.
  3. Beam empty - cleaned ultrasonic distance within empty_tolerance_m of
                  empty_reference_m (the wall), i.e. nobody in the beam.
Silence only counts if the sensor is alive: a sensor that sends nothing for
longer than its health_timeout_s gives "unknown", which breaks the window.
Absence of data is not evidence of absence.
One notification per episode; an episode ends when any condition breaks.
"""
import math

from .events import DetectedEvent, Rejection
from .features import UltrasonicCleaner


class LightLeftOnDetector:
    event = "C5"
    sensors = ("light", "pir", "ultrasonic")

    def __init__(self, cfg):
        c5 = cfg["events"]["C5"]
        s = cfg["sensors"]
        self.lux_on, self.lux_off = c5["lux_on"], c5["lux_off"]
        self.ref, self.tol = c5["empty_reference_m"], c5["empty_tolerance_m"]
        self.window = c5["window_s"]
        self.renotify = c5["renotify_s"]
        self.timeout = {n: s[n]["health_timeout_s"] for n in self.sensors}
        self.cleaner = UltrasonicCleaner(cfg["cleaning"]["ultrasonic"])

        self.light_on = False
        self.lux = None
        self.motion = False
        self.distance = None              # last cleaned (valid) distance
        self.last_seen = {n: -math.inf for n in self.sensors}   # last useful reading
        self.last_motion_t = -math.inf

        self.since = None                 # time all three conditions became true
        self.last_notify_t = None         # None = not notified in this episode
        self.blocked = None               # key of the condition currently failing
        self.rejections = []

    def process(self, sample):
        t, d = sample.t, sample.data
        if sample.sensor == "light":
            self.lux = d["lux"]
            self.last_seen["light"] = t
            was_on = self.light_on
            if self.lux > self.lux_on:
                self.light_on = True
            elif self.lux < self.lux_off:
                self.light_on = False
            if was_on and not self.light_on:
                self.rejections.append(Rejection(
                    "C5", t, "light switched off (nothing left on)", {"lux": self.lux}))
        elif sample.sensor == "pir":
            self.motion = d["motion"]
            self.last_seen["pir"] = t
            if self.motion:
                self.last_motion_t = t
        elif sample.sensor == "ultrasonic":
            dist = self.cleaner.process(d["distance_m"])
            if dist is not None:          # lost echoes neither confirm nor break "empty"
                self.distance = dist
                self.last_seen["ultrasonic"] = t
        else:
            return []
        return self._step(t)

    def _why_not(self, t):
        """None if all conditions hold, else (condition key, readable reason)
        for the first condition that fails."""
        for n in self.sensors:
            if t - self.last_seen[n] > self.timeout[n]:
                return (f"no_{n}", f"{n} gives no data: cannot prove the room is empty")
        if not self.light_on:
            return ("light_off", "light off")
        if self.motion:
            return ("pir", "PIR motion: someone is moving")
        if abs(self.distance - self.ref) > self.tol:
            return ("beam", f"ultrasonic sees something at {self.distance:.2f} m "
                            f"(empty room = {self.ref:.2f} m)")
        return None

    def _step(self, t):
        why = self._why_not(t)
        if why is not None:
            key, reason = why
            # Episode broken: restart the window, allow a new notification later.
            self.since, self.last_notify_t = None, None
            # Record why, once each time the failing condition changes, and only
            # while the light is on (light off is normal, not a rejected candidate).
            if key != self.blocked and self.light_on:
                self.rejections.append(Rejection("C5", t, reason, self._feats(t)))
            self.blocked = key
            return []
        self.blocked = None
        if self.since is None:
            self.since = t
        if t - self.since < self.window:
            return []
        due = (self.last_notify_t is None or
               (self.renotify > 0 and t - self.last_notify_t >= self.renotify))
        if not due:
            return []
        self.last_notify_t = t
        return [DetectedEvent("C5", t, round(self.lux / self.lux_on, 2),
                              self.sensors, self._feats(t))]

    def _feats(self, t):
        return {"lux": None if self.lux is None else round(self.lux, 1),
                "distance_m": None if self.distance is None else round(self.distance, 3),
                "empty_for_s": None if self.since is None else round(t - self.since, 1),
                "pir_silent_for_s": (None if self.last_motion_t == -math.inf
                                     else round(t - self.last_motion_t, 1))}
