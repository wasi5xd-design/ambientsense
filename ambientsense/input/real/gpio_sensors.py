"""GPIO sensors through gpiozero on the lgpio backend.

lgpio talks to the Linux GPIO character device (/dev/gpiochip0), the method
supported on current Raspberry Pi OS. Its edge callbacks carry a timestamp
taken by the kernel at the moment of the edge, in nanoseconds. That is what
makes HC-SR04 timing usable from Python: the measurement does not depend on
when Python gets round to running our callback.
"""
import threading
import time

from ..base import SensorError
from ..sample import Sample
from .base import RealDriver

_factory = None
_factory_lock = threading.Lock()


def lgpio_factory():
    """One gpiozero pin factory (one open gpiochip) shared by all GPIO drivers."""
    global _factory
    with _factory_lock:
        if _factory is None:
            from gpiozero.pins.lgpio import LGPIOFactory     # needs python3-lgpio (apt)
            _factory = LGPIOFactory()
        return _factory


class PirDriver(RealDriver):
    """HC-SR501: digital output, HIGH while it sees motion (plus its hold time).

    gpiozero's DigitalInputDevice reads the pin with the pull-down enabled, so
    an unplugged wire reads 'no motion' rather than floating randomly.
    For warmup_s after opening, readings are suppressed: the module gives
    false triggers for about a minute after power-up. Health shows 'starting'.
    """

    def __init__(self, cfg, clock, retry_s, factory=None):
        super().__init__("pir", 1.0 / cfg["poll_hz"], clock, retry_s)
        self.pin = cfg["pin"]
        self.warmup_s = cfg["warmup_s"]
        self._factory = factory
        self.device = None
        self.opened_t = None

    def _open_hw(self):
        from gpiozero import DigitalInputDevice
        self.device = DigitalInputDevice(self.pin, pull_up=False,
                                         pin_factory=self._factory or lgpio_factory())
        self.opened_t = self.clock.now()

    def _read_hw(self):
        t = self.clock.now()
        if t - self.opened_t < self.warmup_s:
            return []                         # still warming up: no data yet
        return [Sample("pir", t, {"motion": bool(self.device.value)})]

    def _close_hw(self):
        if self.device is not None:
            self.device.close()
            self.device = None


def echo_to_distance(echo_s, speed_of_sound_mps, min_m, max_m):
    """Echo pulse length -> distance. The sound travels to the target AND back,
    so distance = time x speed / 2. Outside the sensor's range -> None."""
    d = echo_s * speed_of_sound_mps / 2.0
    if not (min_m <= d <= max_m):
        return None
    return d


class UltrasonicDriver(RealDriver):
    """HC-SR04: a 10 us pulse on TRIG sends 8 ultrasonic clicks; ECHO then goes
    HIGH for as long as the sound took to come back.

    We use gpiozero's pin layer (factory.pin) instead of its DistanceSensor
    class, because DistanceSensor pings on its own fixed 60 ms schedule, keeps
    returning the previous value when an echo is lost, and caps far readings at
    max_distance. We need one ping per read(), at rate_hz, and None when there
    is no valid echo, so the cleaning in module 7.2 can count lost echoes.
    """

    TRIGGER_PULSE_S = 10e-6                   # HC-SR04 datasheet minimum

    def __init__(self, cfg, clock, retry_s, factory=None):
        super().__init__("ultrasonic", 1.0 / cfg["rate_hz"], clock, retry_s)
        self.trig_pin, self.echo_pin = cfg["trigger_pin"], cfg["echo_pin"]
        self.speed = cfg["speed_of_sound_mps"]
        self.timeout = cfg["echo_timeout_s"]
        self.min_m, self.max_m = cfg["min_distance_m"], cfg["max_distance_m"]
        self._factory = factory
        self.trig = self.echo = None
        self._rise = self._fall = None
        self._done = threading.Event()

    def _open_hw(self):
        f = self._factory or lgpio_factory()
        self.factory = f
        self.trig = f.pin(self.trig_pin)
        self.trig.function = "output"
        self.trig.state = False
        self.echo = f.pin(self.echo_pin)
        self.echo.function = "input"
        self.echo.pull = "floating"           # ECHO is actively driven (through the divider)
        self.echo.edges = "both"
        self.echo.when_changed = self._edge

    def _edge(self, ticks, state):
        """Runs in the lgpio callback thread; ticks = kernel edge timestamp."""
        if state:
            self._rise = ticks
        elif self._rise is not None:
            self._fall = ticks
            self._done.set()

    def _read_hw(self):
        t = self.clock.now()
        if self.echo.state:                   # previous echo still HIGH: do not ping over it
            return [Sample("ultrasonic", t, {"distance_m": None})]
        self._rise = self._fall = None
        self._done.clear()
        self.trig.state = True
        time.sleep(self.TRIGGER_PULSE_S)
        self.trig.state = False
        if not self._done.wait(self.timeout):
            dist = None                       # no echo in time: nothing in range
        else:
            dist = echo_to_distance(self.factory.ticks_diff(self._fall, self._rise),
                                    self.speed, self.min_m, self.max_m)
        return [Sample("ultrasonic", t, {"distance_m": dist})]

    def _close_hw(self):
        for p in (self.echo, self.trig):
            if p is not None:
                try:
                    p.when_changed = None
                    p.close()
                except Exception:
                    pass
        self.trig = self.echo = None
