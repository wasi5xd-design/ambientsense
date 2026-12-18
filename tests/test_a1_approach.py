"""A1 person-approaching detection on simulated sensors.
Run from the repo root:  python -m pytest tests/test_a1_approach.py -v
"""
import glob

import pytest

from ambientsense.config import load_config
from ambientsense.detection.engine import DetectionEngine
from ambientsense.input.clock import VirtualClock
from ambientsense.input.factory import build_drivers, health_timeouts
from ambientsense.input.manager import InputManager


@pytest.fixture
def cfg():
    c = load_config("config/config.yaml")
    c["system"]["mode"] = "sim"
    return c


def detect(cfg, scenario_path):
    """Run a scenario through Input + Detection. Return (events, engine, scenario)."""
    clock = VirtualClock(start_wall=0.0)
    drivers, sc = build_drivers(cfg, clock, scenario_path)
    engine = DetectionEngine(cfg)
    events = []
    mgr = InputManager(drivers, clock, lambda s: events.extend(engine.process(s)),
                       health_timeouts(cfg))
    mgr.run_virtual(sc.duration_s)
    return events, engine, sc


def a1(events):
    return [e for e in events if e.event == "A1"]


def a1_detector(engine):
    return next(d for d in engine.detectors if d.event == "A1")


def variant(tmp_path, base, *replacements, extra_events=""):
    """Copy a scenario file with small text changes, for edge-case tests."""
    text = open(base, encoding="utf-8").read()
    for old, new in replacements:
        assert old in text
        text = text.replace(old, new)
    text = text.replace("events:\n", "events:\n" + extra_events, 1)
    p = tmp_path / "variant.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_person_approaching_detected_once_in_time(cfg):
    events, engine, sc = detect(cfg, "scenarios/a1_approach.yaml")
    found = a1(events)
    assert len(found) == 1                       # cooldown/ARRIVED stop repeats
    e, exp = found[0], sc.expected[0]
    assert exp["after_s"] <= e.t <= exp["before_s"]
    assert e.sensors == ("ultrasonic", "pir")
    assert e.features["drop_m"] >= cfg["events"]["A1"]["min_distance_drop_m"]
    assert e.features["slope_mps"] <= cfg["events"]["A1"]["max_slope_mps"]
    assert e.features["pir_motion_ago_s"] <= cfg["events"]["A1"]["pir_lookback_s"]


def test_state_machine_goes_idle_approaching_arrived_idle(cfg):
    _, engine, _ = detect(cfg, "scenarios/a1_approach.yaml")
    path = [(a, b) for _, a, b in a1_detector(engine).transitions]
    assert path == [("idle", "approaching"), ("approaching", "arrived"), ("arrived", "idle")]


def test_object_without_pir_rejected(cfg):
    events, engine, _ = detect(cfg, "scenarios/a1_neg_object_no_pir.yaml")
    assert a1(events) == []
    reasons = [r.reason for r in engine.rejections if r.event == "A1"]
    assert "distance fell but no PIR motion (object, not a person)" in reasons


def test_pir_without_falling_distance_rejected(cfg):
    events, engine, _ = detect(cfg, "scenarios/a1_neg_pir_only.yaml")
    assert a1(events) == []
    det = a1_detector(engine)
    assert det.transitions == []                 # never even started "approaching"
    assert any(r.reason.startswith("PIR motion but distance not falling")
               for r in det.rejections)


def test_spikes_do_not_fake_an_approach(cfg, tmp_path):
    """Bad echoes (e.g. off clothing) while the PIR fires must not create A1."""
    spikes = "".join(f"  - {{t: {t}, sensor: ultrasonic, type: outlier, distance_m: 0.4}}\n"
                     for t in (2.5, 3.5, 4.5, 5.5))
    p = variant(tmp_path, "scenarios/a1_neg_pir_only.yaml", extra_events=spikes)
    events, _, _ = detect(cfg, p)
    assert a1(events) == []


def test_too_many_lost_echoes_means_no_decision(cfg, tmp_path):
    """Soft clothing absorbing the ping: below min_valid_ratio we do not decide."""
    drops = "".join(f"  - {{t: {t / 10:.1f}, sensor: ultrasonic, type: dropout, duration_s: 0.07}}\n"
                    for t in range(15, 90, 2))   # lose every other reading 1.5-9 s
    p = variant(tmp_path, "scenarios/a1_approach.yaml", extra_events=drops)
    cfg["events"]["A1"]["min_valid_ratio"] = 0.7
    events, _, _ = detect(cfg, p)
    assert a1(events) == []


def test_pir_too_long_ago_is_not_enough(cfg, tmp_path):
    """PIR motion ends at 0.5 s, the distance only starts falling at 5 s:
    the motion is older than pir_lookback_s, so it cannot confirm the approach."""
    p = variant(tmp_path, "scenarios/a1_approach.yaml",
                ("{t: 2.3, sensor: pir,        type: motion, duration_s: 6.0}",
                 "{t: 0.0, sensor: pir,        type: motion, duration_s: 0.5}"),
                ("{t: 2.0, sensor: ultrasonic, type: ramp", "{t: 5.0, sensor: ultrasonic, type: ramp"))
    events, _, _ = detect(cfg, p)
    assert a1(events) == []


def test_thresholds_come_from_config(cfg):
    cfg["events"]["A1"]["min_distance_drop_m"] = 3.0    # more than the 2.6 m walked
    events, _, _ = detect(cfg, "scenarios/a1_approach.yaml")
    assert a1(events) == []


@pytest.mark.parametrize("path", [p for p in sorted(glob.glob("scenarios/*.yaml"))
                                  if "a1_" not in p and "demo_" not in p])
def test_no_false_a1_in_b1_c5_and_fault_scenarios(cfg, path):
    events, _, _ = detect(cfg, path)
    assert a1(events) == []
