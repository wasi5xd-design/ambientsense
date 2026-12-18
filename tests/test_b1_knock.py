"""B1 single-knock detection on simulated sensors.
Run from the repo root:  python -m pytest tests/test_b1_knock.py -v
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
    """Run a scenario through Input + Detection. Return (events, rejections, scenario)."""
    clock = VirtualClock(start_wall=0.0)
    drivers, sc = build_drivers(cfg, clock, scenario_path)
    engine = DetectionEngine(cfg)
    events = []
    mgr = InputManager(drivers, clock, lambda s: events.extend(engine.process(s)),
                       health_timeouts(cfg))
    mgr.run_virtual(sc.duration_s)
    return events, engine.rejections, sc


def b1(events):
    return [e for e in events if e.event == "B1"]


def test_two_single_knocks_detected_twice_at_the_right_times(cfg):
    events, _, sc = detect(cfg, "scenarios/b1_knock.yaml")
    found = b1(events)
    assert len(found) == 2
    for e, exp in zip(found, sc.expected):
        assert exp["after_s"] <= e.t <= exp["before_s"]
        assert e.sensors == ("mic", "accel")
        assert e.score >= 1.0
        assert abs(e.features["offset_s"]) <= cfg["events"]["B1"]["max_offset_s"]


def test_clap_rejected_because_table_does_not_vibrate(cfg):
    events, rej, _ = detect(cfg, "scenarios/b1_neg_clap.yaml")
    assert b1(events) == []
    # The mic DID see the clap: rejected by fusion, not missed by the feature.
    assert any(r.reason == "sound without table vibration" for r in rej)


def test_table_bump_rejected_because_there_is_no_sound(cfg):
    events, rej, _ = detect(cfg, "scenarios/b1_neg_table_bump.yaml")
    assert b1(events) == []
    assert any(r.reason == "table vibration without sound" for r in rej)


def test_double_knock_is_not_a_single_knock(cfg):
    events, rej, _ = detect(cfg, "scenarios/b1_neg_double_knock.yaml")
    assert b1(events) == []
    not_single = [r for r in rej if r.reason.startswith("not single")]
    assert len(not_single) == 2      # both knocks paired, both rejected as a sequence


def test_knocks_far_apart_in_time_are_not_paired(cfg, tmp_path):
    """Sound and vibration 0.2 s apart (> max_offset_s) are two unrelated things."""
    text = open("scenarios/b1_knock.yaml", encoding="utf-8").read()
    text = text.replace("t: 3.002, sensor: mic", "t: 3.200, sensor: mic")
    p = tmp_path / "offset.yaml"
    p.write_text(text, encoding="utf-8")
    events, rej, _ = detect(cfg, p)
    assert len(b1(events)) == 1                       # only the knock at 7 s
    assert {r.reason for r in rej} >= {"sound without table vibration",
                                        "table vibration without sound"}


def test_thresholds_come_from_config(cfg):
    """Raise the accel threshold above the knock peaks: nothing detected.
    Proves the rule reads config.yaml and nothing is hardcoded."""
    cfg["events"]["B1"]["accel_peak_g"] = 0.5
    events, _, _ = detect(cfg, "scenarios/b1_knock.yaml")
    assert b1(events) == []


def test_disabled_event_produces_nothing(cfg):
    cfg["events"]["B1"]["enabled"] = False
    events, _, _ = detect(cfg, "scenarios/b1_knock.yaml")
    assert events == []


@pytest.mark.parametrize("path", [p for p in sorted(glob.glob("scenarios/*.yaml"))
                                  if "b1_" not in p and "demo_" not in p])
def test_no_false_b1_in_other_scenarios(cfg, path):
    events, _, _ = detect(cfg, path)
    assert b1(events) == []
