"""Tests for the hardware abstraction and the simulated Input module.
Run from the repo root:  python -m pytest -v
"""
import numpy as np
import pytest

from ambientsense.config import load_config
from ambientsense.input.base import SensorDriver
from ambientsense.input.clock import RealClock, VirtualClock
from ambientsense.input.factory import build_drivers, health_timeouts
from ambientsense.input.manager import InputManager
from ambientsense.input.sample import Sample
from ambientsense.input.sim.scenario import ScenarioError, load_scenario

EXPECTED_KEYS = {
    "pir": {"motion"},
    "ultrasonic": {"distance_m"},
    "accel": {"ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"},
    "light": {"lux"},
    "mic": {"pcm", "rate_hz"},
}


@pytest.fixture
def cfg():
    c = load_config("config/config.yaml")
    c["system"]["mode"] = "sim"
    return c


def run(cfg, scenario_path, until=None):
    """Run a scenario on a virtual clock; return (samples by sensor, manager)."""
    clock = VirtualClock(start_wall=0.0)
    drivers, sc = build_drivers(cfg, clock, scenario_path)
    out = []
    mgr = InputManager(drivers, clock, out.append, health_timeouts(cfg))
    mgr.run_virtual(until or sc.duration_s)
    by = {}
    for s in out:
        by.setdefault(s.sensor, []).append(s)
    return by, mgr


def test_every_sim_driver_has_the_real_interface(cfg):
    drivers, _ = build_drivers(cfg, VirtualClock(), "scenarios/b1_knock.yaml")
    for d in drivers:
        assert isinstance(d, SensorDriver)
        d.start()
        samples = d.read()
        assert all(isinstance(s, Sample) for s in samples)
        assert set(samples[0].data) == EXPECTED_KEYS[d.name]


def test_same_scenario_gives_identical_data(cfg):
    a, _ = run(cfg, "scenarios/a1_approach.yaml")
    b, _ = run(cfg, "scenarios/a1_approach.yaml")
    for name in a:
        for x, y in zip(a[name], b[name]):
            assert x.t == y.t
            if name == "mic":
                assert np.array_equal(x.data["pcm"], y.data["pcm"])
            else:
                assert x.data == y.data


def test_rates_match_config_and_time_only_moves_forward(cfg):
    by, _ = run(cfg, "scenarios/b1_neg_clap.yaml")     # 8 s long
    s = cfg["sensors"]
    assert len(by["accel"]) == 8 * s["accel"]["sample_rate_hz"]
    assert len(by["ultrasonic"]) == 8 * s["ultrasonic"]["rate_hz"]
    assert len(by["light"]) == 8 * s["light"]["rate_hz"]
    for ss in by.values():
        ts = [x.t for x in ss]
        assert ts == sorted(ts)


def test_knock_shows_on_both_sensors_at_the_same_time(cfg):
    by, _ = run(cfg, "scenarios/b1_knock.yaml", until=4.0)
    acc = max(by["accel"], key=lambda x: abs(x.data["az_g"] - 1.0))
    mic = max(by["mic"], key=lambda x: np.abs(x.data["pcm"]).max())
    peak_i = int(np.abs(mic.data["pcm"]).argmax())
    t_mic = mic.t + peak_i / mic.data["rate_hz"]
    assert abs(acc.data["az_g"] - 1.0) > cfg["events"]["B1"]["accel_peak_g"]
    assert abs(t_mic - acc.t) < cfg["events"]["B1"]["max_offset_s"]


def test_clap_has_sound_but_no_table_vibration(cfg):
    by, _ = run(cfg, "scenarios/b1_neg_clap.yaml")
    peak = max(abs(x.data["az_g"] - 1.0) for x in by["accel"])
    assert peak < cfg["events"]["B1"]["accel_peak_g"]
    assert max(np.abs(x.data["pcm"]).max() for x in by["mic"]) > 0.2


def test_approach_distance_and_pir(cfg):
    by, _ = run(cfg, "scenarios/a1_approach.yaml")
    end = [x.data["distance_m"] for x in by["ultrasonic"][-10:]]
    assert all(abs(d - 0.60) < 0.05 for d in end)
    first_on = next(x.t for x in by["pir"] if x.data["motion"])
    assert 2.3 <= first_on < 2.5


def test_dropout_gives_none_like_an_echo_timeout(cfg):
    by, _ = run(cfg, "scenarios/c5_light_left_on.yaml", until=21.0)
    window = [x.data["distance_m"] for x in by["ultrasonic"] if 20.0 <= x.t < 20.5]
    assert window and all(d is None for d in window)


def test_offline_sensor_is_reported_unresponsive_then_recovers(cfg):
    _, mgr = run(cfg, "scenarios/fault_mic_offline.yaml", until=4.0)
    h = mgr.health()
    assert h["mic"]["status"] == "unresponsive" and h["mic"]["errors"] > 0
    assert h["accel"]["status"] == "ok"
    _, mgr = run(cfg, "scenarios/fault_mic_offline.yaml")
    assert mgr.health()["mic"]["status"] == "ok"


def test_bad_scenario_gives_a_clear_error(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "name: x\nduration_s: 1\nseed: 0\nbaseline:\n  pir: {motion: false}\n"
        "events:\n  - {t: 0, sensor: pir, type: knock}\n")
    with pytest.raises(ScenarioError, match="type 'knock' not valid for pir"):
        load_scenario(bad, ["pir"])


def test_threaded_mode_runs_sim_drivers_in_real_time(cfg):
    """The Pi path (one thread per sensor, real clock) works with sim drivers."""
    clock = RealClock()
    drivers, _ = build_drivers(cfg, clock, "scenarios/b1_neg_clap.yaml")
    out = []
    mgr = InputManager(drivers, clock, out.append, health_timeouts(cfg))
    mgr.run_threaded(duration_s=1.0)
    n_light = sum(1 for s in out if s.sensor == "light")
    assert 4 <= n_light <= 7
    assert all(h["status"] == "ok" for h in mgr.health().values())


@pytest.mark.parametrize("path", sorted(__import__("glob").glob("scenarios/*.yaml")))
def test_every_scenario_file_is_valid(cfg, path):
    from ambientsense.input.factory import enabled_sensors
    sc = load_scenario(path, enabled_sensors(cfg))
    assert sc.duration_s > 0
