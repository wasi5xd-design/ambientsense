"""The hardware abstraction: one interface for every sensor driver.

A real driver (smbus2, gpiozero, sounddevice) and a simulated driver
(scenario file) both subclass SensorDriver. The rest of the system only
calls start(), read() and stop(), so it cannot tell them apart.
"""
from abc import ABC, abstractmethod


class SensorError(Exception):
    """A read failed (bus error, timeout, device missing).

    Drivers raise it; the InputManager catches it, counts it and marks the
    sensor unhealthy, so one broken sensor never stops the whole system.
    """


class SensorDriver(ABC):
    def __init__(self, name, period_s, clock):
        self.name = name            # config key, e.g. "accel"
        self.period_s = period_s    # how often the InputManager calls read()
        self.clock = clock          # the shared Clock

    def start(self):
        """Open the bus / pin / stream. Default: nothing to do."""

    @abstractmethod
    def read(self):
        """Return a list of Sample. Usually one; a PIR poll or an audio
        block is still one Sample. An empty list means 'nothing new'.
        Raise SensorError on failure."""

    def stop(self):
        """Release the hardware. Default: nothing to do."""
