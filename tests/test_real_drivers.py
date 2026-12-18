"""Real Pi drivers tested on the laptop with fake buses, pins and audio.
Run from the repo root:  python -m pytest tests/test_real_drivers.py -v
"""
import os
import struct

import numpy as np
import pytest

from ambientsense.input.base import SensorError
from ambientsense.input.clock import RealClock, VirtualClock
from ambientsense.input.real.gpio_sensors import PirDriver, UltrasonicDriver, echo_to_distance
from ambientsense.input.real.inmp441 import MicDriver, find_input_device
from ambientsense.input.real.mpu6050 import (ACCEL_CONFIG, ACCEL_XOUT_H, CONFIG, GYRO_CONFIG,
                                             PWR_MGMT_1, SMPLRT_DIV, WHO_AM_I, Mpu6050Driver,
                                             decode_burst, range_config, ACCEL_RANGES,
                                             sample_rate_divider)
from ambientsense.input.real.veml7700 import ALS, ALS_CONF, ID, Veml7700Driver, als_conf_word

ON_A_PI = os.path.exists("/dev/gpiochip0") and os.path.exists("/dev/i2c-1")


# ---------------------------------------------------------------- fakes
class FakeBus:
    """Records I2C writes and answers reads from a register dict."""

    def __init__(self, regs=None, block=None):
        self.regs = dict(regs or {})       # (addr, reg) -> value
        self.block = block or [0] * 14
        self.writes = []                   # (kind, addr, reg, value)
        self.fail = False
        self.closed = False

    def _check(self):
        if self.fail:
            raise OSError(121, "Remote I/O error")   # what a NACK looks like on Linux

    def read_byte_data(self, addr, reg):
        self._check()
        return self.regs.get((addr, reg), 0)

    def read_word_data(self, addr, reg):
        self._check()
        return self.regs.get((addr, reg), 0)

    def write_byte_data(self, addr, reg, value):
        self._check()
        self.writes.append(("byte", addr, reg, value))

    def write_word_data(self, addr, reg, value):
        self._check()
        self.writes.append(("word", addr, reg, value))

    def read_i2c_block_data(self, addr, reg, length):
        self._check()
        assert (reg, length) == (ACCEL_XOUT_H, 14)
        return self.block

    def close(self):
        self.closed = True


class FakePin:
    def __init__(self):
        self.function = self.pull = self.edges = None
        self.state = False
        self.when_changed = None
        self.closed = False

    def close(self):
        self.closed = True


class FakeTrigPin(FakePin):
    """Falling edge of the trigger pulse 'sends' a ping; the fake echo pin
    reports rise and fall edges with ticks echo_s apart."""

    def __init__(self, echo, echo_s):
        self._echo, self.echo_s, self.pings = echo, echo_s, 0
        self._state = False
        super().__init__()

    @property
    def state(self):
        return self._state

    @state.setter
    def state(self, value):
        falling = self._state and not value
        self._state = value
        if falling:
            self.pings += 1
            if self.echo_s is not None and self._echo.when_changed:
                self._echo.when_changed(100.0, True)
                self._echo.when_changed(100.0 + self.echo_s, False)


class FakeFactory:
    def __init__(self, trig_pin, echo_pin, echo_s):
        self.echo = FakePin()
        self.trig = FakeTrigPin(self.echo, echo_s)
        self.pins = {trig_pin: self.trig, echo_pin: self.echo}

    def pin(self, n):
        return self.pins[n]

    def ticks_diff(self, later, earlier):
        return later - earlier


@pytest.fixture
def scfg(cfg):
    return cfg["sensors"]


# ---------------------------------------------------------------- MPU-6050
def test_mpu_register_values_from_config():
    assert sample_rate_divider(500, 1) == (1, 500.0)       # 1 kHz / (1 + 1)
    assert sample_rate_divider(1000, 0) == (7, 1000.0)     # DLPF off: 8 kHz / 8
    assert range_config(ACCEL_RANGES, 4, "accel_range_g") == (0x08, 8192.0)
    with pytest.raises(ValueError):
        sample_rate_divider(2, 1)                          # divider would be 499
    with pytest.raises(ValueError):
        sample_rate_divider(500, 9)


def test_mpu_start_wakes_chip_and_writes_config(scfg):
    c = scfg["accel"]
    bus = FakeBus({(c["address"], WHO_AM_I): 0x68})
    d = Mpu6050Driver(c, 1, VirtualClock(), 0, bus_factory=lambda n: bus)
    d.start()
    assert d.is_open
    a = c["address"]
    assert bus.writes == [("byte", a, PWR_MGMT_1, 0x00), ("byte", a, CONFIG, 1),
                          ("byte", a, SMPLRT_DIV, 1), ("byte", a, GYRO_CONFIG, 0x00),
                          ("byte", a, ACCEL_CONFIG, 0x00)]


def test_mpu_burst_decoding_to_g_and_dps():
    raw = struct.pack(">7h", 0, 16384, -8192, 1234, 131, -262, 0)   # ax ay az temp gx gy gz
    d = decode_burst(list(raw), 16384.0, 131.0)
    assert d == {"ax_g": 0.0, "ay_g": 1.0, "az_g": -0.5,
                 "gx_dps": 1.0, "gy_dps": -2.0, "gz_dps": 0.0}


def test_mpu_read_returns_sample(scfg):
    c = scfg["accel"]
    raw = list(struct.pack(">7h", 0, 0, 16384, 0, 0, 0, 0))
    bus = FakeBus({(c["address"], WHO_AM_I): 0x68}, block=raw)
    d = Mpu6050Driver(c, 1, VirtualClock(), 0, bus_factory=lambda n: bus)
    d.start()
    s = d.read()[0]
    assert s.sensor == "accel" and s.data["az_g"] == 1.0


def test_mpu_wrong_chip_fails_cleanly(scfg):
    c = scfg["accel"]
    bus = FakeBus({(c["address"], WHO_AM_I): 0x00})
    d = Mpu6050Driver(c, 1, VirtualClock(), 0, bus_factory=lambda n: bus)
    d.start()                                               # must not raise
    assert not d.is_open and bus.closed
    with pytest.raises(SensorError, match="WHO_AM_I is 0x00"):
        d.read()


def test_bus_error_closes_and_device_reopens(scfg):
    c = scfg["accel"]
    bus = FakeBus({(c["address"], WHO_AM_I): 0x68})
    d = Mpu6050Driver(c, 1, VirtualClock(), retry_s=0, bus_factory=lambda n: bus)
    d.start()
    bus.fail = True                                         # wire pulled
    with pytest.raises(SensorError, match="Remote I/O error"):
        d.read()
    assert not d.is_open
    bus.fail = False                                        # wire back
    assert d.read()[0].sensor == "accel" and d.is_open


# ---------------------------------------------------------------- VEML7700
def test_veml_conf_word():
    assert als_conf_word(1, 100) == 0x0000
    assert als_conf_word(2, 800) == (0b01 << 11) | (0b0011 << 6)
    assert als_conf_word(0.125, 25) == (0b10 << 11) | (0b1100 << 6)
    with pytest.raises(ValueError):
        als_conf_word(3, 100)


def test_veml_id_check_config_and_lux(scfg):
    c = scfg["light"]
    a = c["address"]
    bus = FakeBus({(a, ID): 0xC481, (a, ALS): 1000})        # high byte is not checked
    d = Veml7700Driver(c, 1, VirtualClock(), 0, bus_factory=lambda n: bus)
    d.start()
    assert bus.writes == [("word", a, ALS_CONF, 0x0000)]
    assert d.read()[0].data["lux"] == pytest.approx(1000 * c["lux_per_count"])
    d.stop()
    assert bus.writes[-1] == ("word", a, ALS_CONF, 0x0001)  # shutdown bit on close


def test_veml_wrong_id_fails_cleanly(scfg):
    c = scfg["light"]
    bus = FakeBus({(c["address"], ID): 0x12})
    d = Veml7700Driver(c, 1, VirtualClock(), 0, bus_factory=lambda n: bus)
    d.start()
    with pytest.raises(SensorError, match="ID is 0x12"):
        d.read()


def test_veml_integration_longer_than_period_is_a_config_error(scfg):
    c = dict(scfg["light"], integration_ms=400)             # 5 Hz = 200 ms period
    with pytest.raises(ValueError):
        Veml7700Driver(c, 1, VirtualClock(), 0)


# ---------------------------------------------------------------- HC-SR04
def test_echo_time_to_distance():
    assert echo_to_distance(0.01, 343.0, 0.02, 4.0) == pytest.approx(1.715)
    assert echo_to_distance(0.03, 343.0, 0.02, 4.0) is None      # 5.1 m: beyond range
    assert echo_to_distance(0.00005, 343.0, 0.02, 4.0) is None   # 8.6 mm: too close


def make_us(scfg, echo_s, timeout=None):
    c = dict(scfg["ultrasonic"])
    if timeout is not None:
        c["echo_timeout_s"] = timeout
    f = FakeFactory(c["trigger_pin"], c["echo_pin"], echo_s)
    d = UltrasonicDriver(c, VirtualClock(), 0, factory=f)
    d.start()
    return d, f


def test_ultrasonic_ping_and_distance(scfg):
    d, f = make_us(scfg, echo_s=0.01)
    assert f.trig.function == "output" and f.echo.edges == "both"
    assert d.read()[0].data["distance_m"] == pytest.approx(1.715)
    assert f.trig.pings == 1 and f.trig.state is False


def test_ultrasonic_no_echo_gives_none(scfg):
    d, f = make_us(scfg, echo_s=None, timeout=0.01)
    assert d.read()[0].data["distance_m"] is None


def test_ultrasonic_does_not_ping_while_echo_still_high(scfg):
    d, f = make_us(scfg, echo_s=0.01)
    f.echo.state = True
    assert d.read()[0].data["distance_m"] is None
    assert f.trig.pings == 0


# ---------------------------------------------------------------- PIR
def test_pir_warmup_then_motion(scfg):
    mock = pytest.importorskip("gpiozero.pins.mock")
    factory = mock.MockFactory()
    clock = VirtualClock()
    d = PirDriver(scfg["pir"], clock, 0, factory=factory)
    d.start()
    assert d.read() == []                                   # warming up: no data
    clock.sleep_until(scfg["pir"]["warmup_s"] + 1)
    assert d.read()[0].data["motion"] is False
    factory.pin(scfg["pir"]["pin"]).drive_high()
    assert d.read()[0].data["motion"] is True
    d.stop()


# ---------------------------------------------------------------- INMP441
class FakeStream:
    def __init__(self, **kw):
        self.kw, self.active = kw, False

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        pass


class FakeSD:
    def __init__(self, devices):
        self.devices = devices
        self.stream = None

    def query_devices(self):
        return self.devices

    def InputStream(self, **kw):
        self.stream = FakeStream(**kw)
        return self.stream


DEVICES = [{"name": "bcm2835 Headphones", "max_input_channels": 0},
           {"name": "snd_rpi_googlevoicehat_soundcar: Google voiceHAT", "max_input_channels": 2}]


def test_find_input_device():
    assert find_input_device(DEVICES, "googlevoicehat") == 1
    with pytest.raises(SensorError, match="inputs found"):
        find_input_device(DEVICES, "usb mic")


def test_mic_stream_settings_and_block_timestamp(scfg):
    c = scfg["mic"]
    clock = VirtualClock()
    sd = FakeSD(DEVICES)
    d = MicDriver(c, clock, 0, sd_module=sd)
    d.start()
    kw = sd.stream.kw
    assert (kw["device"], kw["samplerate"], kw["channels"], kw["blocksize"], kw["dtype"]) == \
           (1, c["sample_rate_hz"], c["channels"], c["block_frames"], "float32")
    clock.sleep_until(10.0)
    block = np.zeros((c["block_frames"], c["channels"]), dtype=np.float32)
    block[:, c["channel_index"]] = 0.5                       # left channel = the microphone
    kw["callback"](block, c["block_frames"], None, None)
    s = d.read()[0]
    assert s.t == pytest.approx(10.0 - c["block_frames"] / c["sample_rate_hz"] + c["timestamp_offset_s"])
    assert s.data["pcm"].shape == (c["block_frames"],) and float(s.data["pcm"][0]) == 0.5
    assert d.read() == []                                    # nothing new yet


def test_mic_missing_device_fails_cleanly(scfg):
    d = MicDriver(scfg["mic"], VirtualClock(), 0, sd_module=FakeSD(DEVICES[:1]))
    d.start()
    with pytest.raises(SensorError, match="no input device"):
        d.read()


def test_mic_stopped_stream_is_an_error(scfg):
    sd = FakeSD(DEVICES)
    d = MicDriver(scfg["mic"], VirtualClock(), 0, sd_module=sd)
    d.start()
    sd.stream.active = False
    with pytest.raises(SensorError, match="stopped"):
        d.read()


# ---------------------------------------------------------------- whole system, no hardware
@pytest.mark.skipif(ON_A_PI, reason="this checks behaviour WITHOUT hardware")
def test_real_mode_on_a_laptop_fails_cleanly(cfg):
    from ambientsense.input.factory import build_drivers, health_timeouts
    from ambientsense.input.manager import InputManager
    cfg["system"]["mode"] = "real"
    clock = RealClock()
    drivers, scenario = build_drivers(cfg, clock)
    assert scenario is None and [d.name for d in drivers] == ["pir", "ultrasonic", "accel", "light", "mic"]
    mgr = InputManager(drivers, clock, lambda s: None, health_timeouts(cfg))
    mgr.run_threaded(duration_s=0.3)                         # must not raise
    for name, h in mgr.health().items():
        assert h["status"] == "unresponsive" and h["errors"] > 0, name
        assert h["last_error"].startswith(name + ":")


@pytest.mark.skipif(ON_A_PI, reason="this checks behaviour WITHOUT hardware")
def test_missing_oled_falls_back_to_console(cfg):
    from ambientsense.notification import make_display
    from ambientsense.notification.notifier import ConsoleDisplay
    cfg["notification"]["backend"] = "oled"
    assert isinstance(make_display(cfg), ConsoleDisplay)
