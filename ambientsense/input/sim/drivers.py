"""Simulated drivers: same SensorDriver interface and same Sample format as
the real drivers, but readings come from a Scenario instead of hardware.

Each driver keeps its own random generator seeded from the scenario seed,
so the same scenario always produces exactly the same data.
"""
import numpy as np

from ..base import SensorDriver, SensorError
from ..sample import Sample
from . import signals

# Fixed order so every sensor gets a different but repeatable random stream.
SENSOR_ORDER = ("pir", "ultrasonic", "accel", "light", "mic")


class SimDriver(SensorDriver):
    def __init__(self, name, period_s, clock, scenario, seed):
        super().__init__(name, period_s, clock)
        self.base = scenario.baseline[name]
        self.events = scenario.events_for(name)
        self.rng = np.random.default_rng([seed, SENSOR_ORDER.index(name)])

    def read(self):
        t = self.clock.now()
        # 'offline' behaves like a real bus error: the driver raises.
        for e in self.events:
            if e.type == "offline" and signals.active(t, e):
                raise SensorError(f"{self.name}: simulated offline")
        return [Sample(self.name, t, self.value_at(t))]

    def value_at(self, t):
        raise NotImplementedError


class SimPIR(SimDriver):
    """HC-SR501: output HIGH while motion is seen. The real module also holds
    HIGH for a trimmer-set time; write that into the event's duration_s."""

    def __init__(self, cfg, clock, scenario, seed):
        super().__init__("pir", 1.0 / cfg["poll_hz"], clock, scenario, seed)

    def value_at(self, t):
        motion = bool(self.base["motion"])
        for e in self.events:
            if e.type == "motion" and signals.active(t, e):
                motion = True
        return {"motion": motion}


class SimUltrasonic(SimDriver):
    """HC-SR04: noisy distance; out of range or 'dropout' gives None,
    exactly like a real echo timeout."""

    def __init__(self, cfg, clock, scenario, seed):
        super().__init__("ultrasonic", 1.0 / cfg["rate_hz"], clock, scenario, seed)
        self.min_m = cfg["min_distance_m"]
        self.max_m = cfg["max_distance_m"]

    def value_at(self, t):
        for e in self.events:
            if e.type == "dropout" and signals.active(t, e):
                return {"distance_m": None}
            # An outlier replaces exactly one reading (the first one at or after e.t).
            if e.type == "outlier" and e.t <= t < e.t + self.period_s:
                return {"distance_m": float(e.params["distance_m"])}
        d = signals.level_at(t, self.base["distance_m"], self.events, "distance_m", "to_m")
        d += self.rng.normal(0.0, self.base["noise_m"])
        if not (self.min_m <= d <= self.max_m):
            return {"distance_m": None}
        return {"distance_m": float(d)}


class SimAccel(SimDriver):
    """MPU-6050: gravity on the axes as mounted, plus noise and transients."""

    AXES = {"x": "ax_g", "y": "ay_g", "z": "az_g"}

    def __init__(self, cfg, clock, scenario, seed):
        super().__init__("accel", 1.0 / cfg["sample_rate_hz"], clock, scenario, seed)

    def value_at(self, t):
        b = self.base
        out = {k: b[k] + self.rng.normal(0.0, b["noise_g"]) for k in self.AXES.values()}
        for e in self.events:
            if e.type != "offline":
                out[self.AXES[e.params.get("axis", "z")]] += signals.accel_transient(t, e)
        for k in ("gx_dps", "gy_dps", "gz_dps"):
            out[k] = self.rng.normal(0.0, b["gyro_noise_dps"])
        return {k: float(v) for k, v in out.items()}


class SimLight(SimDriver):
    """VEML7700: lux, rounded to the sensor's resolution (lux_per_count)."""

    def __init__(self, cfg, clock, scenario, seed):
        super().__init__("light", 1.0 / cfg["rate_hz"], clock, scenario, seed)
        self.lux_per_count = cfg["lux_per_count"]

    def value_at(self, t):
        lux = signals.level_at(t, self.base["lux"], self.events, "lux", "to_lux")
        lux = max(0.0, lux + self.rng.normal(0.0, self.base["noise_lux"]))
        return {"lux": round(lux / self.lux_per_count) * self.lux_per_count}


class SimMic(SimDriver):
    """INMP441: returns one block of mono audio per read, like a
    sounddevice stream. The block covers [now - block duration, now)."""

    def __init__(self, cfg, clock, scenario, seed):
        self.rate = cfg["sample_rate_hz"]
        self.frames = cfg["block_frames"]
        super().__init__("mic", self.frames / self.rate, clock, scenario, seed)

    def read(self):
        now = self.clock.now()
        t0 = now - self.period_s
        for e in self.events:
            if e.type == "offline" and signals.active(now, e):
                raise SensorError("mic: simulated offline")
        times = t0 + np.arange(self.frames) / self.rate
        pcm = signals.mic_block(times, [e for e in self.events if e.type != "offline"],
                                self.base["noise_rms"], self.rng)
        return [Sample("mic", t0, {"pcm": pcm, "rate_hz": self.rate})]


SIM_CLASSES = {"pir": SimPIR, "ultrasonic": SimUltrasonic, "accel": SimAccel,
               "light": SimLight, "mic": SimMic}
