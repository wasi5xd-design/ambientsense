"""VEML7700 ambient light sensor over I2C, register by register.

Its registers are 16 bits, sent low byte first, which is exactly what SMBus
"word" reads and writes do, so read_word_data/write_word_data fit directly.
  ALS_CONF (0x00): gain in bits 12:11, integration time in bits 9:6,
                   bit 0 = shutdown (0 = on). Interrupts stay off.
  ALS      (0x04): the light count.
  ID       (0x07): low byte 0x81 identifies the chip.
lux = count x lux_per_count. The factor depends on gain and integration time
and differs between datasheet revisions, so it comes from config.yaml and must
be updated if gain or integration_ms change.
"""
from ..base import SensorError
from ..sample import Sample
from .base import RealDriver
from .i2c import open_smbus

ALS_CONF, ALS, ID = 0x00, 0x04, 0x07
GAIN_BITS = {1: 0b00, 2: 0b01, 0.125: 0b10, 0.25: 0b11}
IT_BITS = {25: 0b1100, 50: 0b1000, 100: 0b0000, 200: 0b0001, 400: 0b0010, 800: 0b0011}


def als_conf_word(gain, integration_ms):
    """Build the ALS_CONF register value (power on, no interrupts, persistence 1)."""
    if gain not in GAIN_BITS:
        raise ValueError(f"sensors.light.gain must be one of {sorted(GAIN_BITS)}, not {gain}")
    if integration_ms not in IT_BITS:
        raise ValueError(f"sensors.light.integration_ms must be one of {sorted(IT_BITS)}, "
                         f"not {integration_ms}")
    return (GAIN_BITS[gain] << 11) | (IT_BITS[integration_ms] << 6)


class Veml7700Driver(RealDriver):
    def __init__(self, cfg, i2c_bus, clock, retry_s, bus_factory=open_smbus):
        super().__init__("light", 1.0 / cfg["rate_hz"], clock, retry_s)
        if cfg["integration_ms"] > 1000.0 / cfg["rate_hz"]:
            raise ValueError("sensors.light.integration_ms is longer than one reading period")
        self.addr = cfg["address"]
        self.bus_number = i2c_bus
        self.conf = als_conf_word(cfg["gain"], cfg["integration_ms"])
        self.lux_per_count = cfg["lux_per_count"]
        self.expected_id = cfg["expected_id"]
        self._bus_factory = bus_factory
        self.bus = None

    def _open_hw(self):
        self.bus = self._bus_factory(self.bus_number)
        ident = self.bus.read_word_data(self.addr, ID) & 0xFF
        if ident != self.expected_id:
            raise SensorError(f"ID is 0x{ident:02X}, expected 0x{self.expected_id:02X}")
        self.bus.write_word_data(self.addr, ALS_CONF, self.conf)

    def _read_hw(self):
        t = self.clock.now()
        count = self.bus.read_word_data(self.addr, ALS)
        return [Sample("light", t, {"lux": count * self.lux_per_count})]

    def _close_hw(self):
        if self.bus is not None:
            try:
                self.bus.write_word_data(self.addr, ALS_CONF, self.conf | 0x0001)   # shut down
            except OSError:
                pass
            self.bus.close()
            self.bus = None
