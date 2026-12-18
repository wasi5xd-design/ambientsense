"""The shared clock (R2 synchronization).

All drivers get the same Clock object and stamp samples with clock.now().
RealClock follows real time. VirtualClock is moved forward by the
InputManager, so a 60 s scenario can run in under a second in tests and
always gives the same timestamps.
"""
import time
from abc import ABC, abstractmethod


class Clock(ABC):
    @abstractmethod
    def now(self):
        """Seconds since an arbitrary start; only differences matter."""

    @abstractmethod
    def wall(self, t):
        """Convert a clock time t into Unix time (for logs and JSON events)."""

    @abstractmethod
    def sleep_until(self, t):
        """Block (real) or jump (virtual) until clock time t."""


class RealClock(Clock):
    """time.monotonic() never jumps when NTP corrects the wall clock,
    so timestamps stay ordered even if the Pi syncs its time mid-run."""

    def __init__(self):
        self._offset = time.time() - time.monotonic()

    def now(self):
        return time.monotonic()

    def wall(self, t):
        return t + self._offset

    def sleep_until(self, t):
        delay = t - time.monotonic()
        if delay > 0:
            time.sleep(delay)


class VirtualClock(Clock):
    """Simulated time. Starts at 0 and only moves when advanced."""

    def __init__(self, start_wall=None):
        self._t = 0.0
        self._start_wall = time.time() if start_wall is None else start_wall

    def now(self):
        return self._t

    def wall(self, t):
        return self._start_wall + t

    def sleep_until(self, t):
        if t > self._t:          # time never goes backwards
            self._t = t
