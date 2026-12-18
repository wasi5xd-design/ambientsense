"""Output types of the Detection and Fusion module."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DetectedEvent:
    """A recognized event. This is what gets logged (R4), sent (R5) and shown (R6)."""
    event: str          # "A1", "B1", "C5"
    t: float            # shared-clock time of the event
    score: float        # margin over the thresholds: 1.0 = just passed, higher = clearer
    sensors: tuple      # sensors that contributed, e.g. ("mic", "accel")
    features: dict = field(default_factory=dict)   # summary values used for the decision


@dataclass(frozen=True)
class Rejection:
    """A candidate that was seen but correctly NOT reported, with the reason.
    Useful to explain true negatives in the demo and when tuning."""
    event: str
    t: float
    reason: str
    features: dict = field(default_factory=dict)
