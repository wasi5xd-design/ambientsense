"""C5 light-left-on-in-empty-room detection on simulated sensors.
Run from the repo root:  python -m pytest tests/test_c5_light_left_on.py -v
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


def c5(events):
    return [e for e in events if e.event == "C5"]


def c5_reasons(engine):
    return [r.reason for r in engine.rejections if r.event == "C5"]


def with_events(tmp_path, base, extra):
    """Copy a scenario and add events, for edge cases."""
    text = open(base, encoding="utf-8").read().replace("events:\n", "events:\n" + extra, 1)
    p = tmp_path / "variant.yaml"
    p.write_text(text, encoding="utf-8")
    return p


LEFT_ON = "scenarios/c5_light_left_on.yaml"


def test_light_left_on_detected_once_after_the_window(cfg):
    events, _, sc = detect(cfg, LEFT_ON)
    found = c5(events)
    assert len(found) == 1                                   # once per episode
    e, exp = found[0], sc.expected[0]
    assert exp["after_s"] <= e.t <= exp["before_s"]
    assert e.sensors == ("light", "pir", "ultrasonic")
    assert e.features["empty_for_s"] >= cfg["events"]["C5"]["window_s"]
    assert e.features["lux"] > cfg["events"]["C5"]["lux_on"]


def test_light_switched_off_rejected(cfg):
    events, engine, _ = detect(cfg, "scenarios/c5_neg_light_off.yaml")
    assert c5(events) == []
    assert "light switched off (nothing left on)" in c5_reasons(engine)


def test_person_sitting_still_rejected_by_ultrasonic(cfg):
    """PIR is silent (no movement) but the beam still sees the person."""
    events, engine, _ = detect(cfg, "scenarios/c5_neg_person_still.yaml")
    assert c5(events) == []
    assert any(r.startswith("ultrasonic sees something at 0.9") for r in c5_reasons(engine))


def test_hysteresis_keeps_light_on_between_thresholds(cfg, tmp_path):
    """45 lux is below lux_on (50) but above lux_off (35): still ON."""
    p = with_events(tmp_path, LEFT_ON, "  - {t: 20.0, sensor: light, type: set, lux: 45.0}\n")
    events, _, _ = detect(cfg, p)
    assert len(c5(events)) == 1


def test_dimming_below_lux_off_counts_as_off(cfg, tmp_path):
    p = with_events(tmp_path, LEFT_ON, "  - {t: 20.0, sensor: light, type: set, lux: 30.0}\n")
    events, _, _ = detect(cfg, p)
    assert c5(events) == []


def test_silent_pir_because_offline_is_not_an_empty_room(cfg, tmp_path):
    """Absence of data is not evidence of absence: a dead PIR breaks the window."""
    p = with_events(tmp_path, LEFT_ON, "  - {t: 25.0, sensor: pir, type: offline, duration_s: 20.0}\n")
    events, engine, _ = detect(cfg, p)
    assert c5(events) == []
    assert "pir gives no data: cannot prove the room is empty" in c5_reasons(engine)


def test_short_echo_dropouts_do_not_reset_the_window(cfg):
    """The scenario has a 0.5 s dropout and a spike inside the window."""
    events, _, _ = detect(cfg, LEFT_ON)
    assert len(c5(events)) == 1


def test_someone_coming_back_starts_a_new_episode(cfg, tmp_path):
    """Person returns at 45 s and leaves again: a second, separate C5 episode
    (needs a 30 s window after 47 s, so we shorten the window for this test)."""
    cfg["events"]["C5"]["window_s"] = 10.0
    p = with_events(tmp_path, LEFT_ON, "  - {t: 45.0, sensor: pir, type: motion, duration_s: 2.0}\n")
    events, _, _ = detect(cfg, p)
    assert len(c5(events)) == 2


def test_renotify_repeats_within_one_episode(cfg):
    cfg["events"]["C5"]["renotify_s"] = 8.0
    events, _, _ = detect(cfg, LEFT_ON)
    assert len(c5(events)) >= 2


def test_window_comes_from_config(cfg):
    cfg["events"]["C5"]["window_s"] = 55.0          # empty from 10 s -> would need 65 s
    events, _, _ = detect(cfg, LEFT_ON)
    assert c5(events) == []


@pytest.mark.parametrize("path", [p for p in sorted(glob.glob("scenarios/*.yaml"))
                                  if "c5_" not in p and "demo_" not in p])
def test_no_false_c5_in_a1_b1_and_fault_scenarios(cfg, path):
    events, _, _ = detect(cfg, path)
    assert c5(events) == []


@pytest.mark.parametrize("path", ["scenarios/a1_approach.yaml", "scenarios/a1_neg_pir_only.yaml"])
def test_no_c5_with_people_even_with_a_short_window(cfg, path):
    """A1 scenarios are shorter than the 30 s window, so also check with a 3 s
    window: a person in the beam or moving must still block C5."""
    cfg["events"]["C5"]["window_s"] = 3.0
    events, _, _ = detect(cfg, path)
    blocked = [e for e in c5(events) if 2.0 <= e.t <= 8.0]
    assert blocked == []
