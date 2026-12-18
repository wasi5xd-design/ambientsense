"""Load and check a scenario file.

A scenario is a script of what happens in the room: a baseline per sensor
(what it reads when nothing happens) plus timed events (a knock, a ramp of
distance, the PIR firing). Each simulated driver turns it into readings.
"""
from dataclasses import dataclass
from pathlib import Path

import yaml

# Which event types each sensor understands, and their required parameters.
EVENT_TYPES = {
    "pir":        {"motion": ["duration_s"]},
    "ultrasonic": {"set": ["distance_m"], "ramp": ["to_m", "duration_s"],
                   "outlier": ["distance_m"], "dropout": ["duration_s"]},
    "light":      {"set": ["lux"], "ramp": ["to_lux", "duration_s"]},
    "accel":      {"impulse": ["amp_g", "freq_hz", "decay_s"],
                   "bump": ["amp_g", "duration_s"],
                   "vibration": ["amp_g", "freq_hz", "duration_s"]},
    "mic":        {"impulse": ["amp", "decay_s"],
                   "noise": ["amp", "duration_s"],
                   "tone": ["amp", "freq_hz", "duration_s"]},
}
COMMON_TYPES = {"offline": ["duration_s"]}   # any sensor can stop answering

BASELINE_KEYS = {
    "pir": ["motion"],
    "ultrasonic": ["distance_m", "noise_m"],
    "light": ["lux", "noise_lux"],
    "accel": ["ax_g", "ay_g", "az_g", "noise_g", "gyro_noise_dps"],
    "mic": ["noise_rms"],
}


class ScenarioError(Exception):
    pass


@dataclass(frozen=True)
class Event:
    t: float          # start time, seconds from scenario start
    sensor: str
    type: str
    params: dict


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    duration_s: float
    seed: int
    baseline: dict    # {sensor: {key: value}}
    events: tuple     # Event, sorted by t
    expected: tuple   # [{"event": "B1", "after_s": 3, "before_s": 4}], for detection tests

    def events_for(self, sensor):
        return [e for e in self.events if e.sensor == sensor]


def load_scenario(path, sensors):
    """sensors: names of the enabled sensors; each needs a baseline."""
    path = Path(path)
    if not path.is_file():
        raise ScenarioError(f"Scenario file not found: {path}")
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    where = path.name

    for key in ("name", "duration_s", "seed", "baseline"):
        if key not in raw:
            raise ScenarioError(f"{where}: missing '{key}'")

    baseline = raw["baseline"]
    for s in sensors:
        if s not in baseline:
            raise ScenarioError(f"{where}: no baseline for enabled sensor '{s}'")
        missing = [k for k in BASELINE_KEYS[s] if k not in baseline[s]]
        if missing:
            raise ScenarioError(f"{where}: baseline.{s} missing {missing}")

    events = []
    for n, e in enumerate(raw.get("events") or []):
        e = dict(e)
        try:
            t, sensor, etype = float(e.pop("t")), e.pop("sensor"), e.pop("type")
        except KeyError as k:
            raise ScenarioError(f"{where}: event #{n} missing {k}") from None
        allowed = {**EVENT_TYPES.get(sensor, {}), **COMMON_TYPES}
        if sensor not in EVENT_TYPES:
            raise ScenarioError(f"{where}: event #{n} unknown sensor '{sensor}'")
        if etype not in allowed:
            raise ScenarioError(f"{where}: event #{n} type '{etype}' not valid "
                                f"for {sensor}; use one of {sorted(allowed)}")
        missing = [p for p in allowed[etype] if p not in e]
        if missing:
            raise ScenarioError(f"{where}: event #{n} ({sensor}.{etype}) missing {missing}")
        events.append(Event(t, sensor, etype, e))

    events.sort(key=lambda ev: ev.t)
    return Scenario(name=raw["name"], description=raw.get("description", ""),
                    duration_s=float(raw["duration_s"]), seed=int(raw["seed"]),
                    baseline=baseline, events=tuple(events),
                    expected=tuple(raw.get("expected") or []))
