"""Build the right drivers from config.yaml: the only place that knows
whether we run on simulated or real hardware."""
from .clock import RealClock, VirtualClock
from .sim.drivers import SIM_CLASSES
from .sim.scenario import load_scenario

SUPPORTED = ("pir", "ultrasonic", "accel", "light", "mic")


def enabled_sensors(cfg):
    return [n for n in SUPPORTED if cfg["sensors"][n]["enabled"]]


def build_clock(cfg):
    if cfg["system"]["mode"] == "sim" and cfg["simulation"]["clock"] == "virtual":
        return VirtualClock()
    return RealClock()


def build_drivers(cfg, clock, scenario_path=None):
    """Return (drivers, scenario). scenario is None in real mode."""
    names = enabled_sensors(cfg)
    mode = cfg["system"]["mode"]
    if mode == "sim":
        sim = cfg["simulation"]
        scenario = load_scenario(scenario_path or sim["scenario"], names)
        seed = scenario.seed if sim["seed"] is None else sim["seed"]
        drivers = [SIM_CLASSES[n](cfg["sensors"][n], clock, scenario, seed) for n in names]
        return drivers, scenario
    if mode == "real":
        # Real drivers (smbus2, gpiozero, sounddevice) come next, one sensor
        # at a time. They will live in ambientsense/input/real/ and be built here.
        raise NotImplementedError("Real drivers are not written yet; use mode: sim")
    raise ValueError(f"system.mode must be 'sim' or 'real', not {mode!r}")


def health_timeouts(cfg):
    return {n: cfg["sensors"][n]["health_timeout_s"] for n in enabled_sensors(cfg)}
