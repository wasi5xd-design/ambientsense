"""The one data type that leaves the Input module."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Sample:
    """One timestamped reading.

    sensor: config name of the sensor ("pir", "ultrasonic", "accel", "light", "mic").
    t:      seconds on the shared Clock (monotonic). Same clock for all sensors,
            so detection can compare times across sensors directly.
    data:   the reading in physical units, keys fixed per sensor:
              pir        {"motion": bool}
              ultrasonic {"distance_m": float or None}   None = no valid echo
              accel      {"ax_g","ay_g","az_g","gx_dps","gy_dps","gz_dps"}
              light      {"lux": float}
              mic        {"pcm": numpy float32 array in [-1, 1], "rate_hz": int}
                         t is the time of the FIRST audio frame in the block.
    """
    sensor: str
    t: float
    data: dict = field(default_factory=dict)
