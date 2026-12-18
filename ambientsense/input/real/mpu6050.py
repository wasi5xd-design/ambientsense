"""GY-521 / MPU-6050 accelerometer + gyroscope over I2C, register by register.

Start-up (all values from config.yaml):
  1. WHO_AM_I (0x75) must read 0x68, otherwise wrong chip or bad wiring.
  2. PWR_MGMT_1 (0x6B) = 0: the chip powers up ASLEEP and reads all zeros
     until this bit is cleared.
  3. CONFIG (0x1A) = dlpf_cfg: digital low-pass filter. With the filter on
     (1..6) the internal rate is 1 kHz; off (0 or 7) it is 8 kHz.
  4. SMPLRT_DIV (0x19): output rate = internal rate / (1 + divider).
  5. GYRO_CONFIG (0x1B) and ACCEL_CONFIG (0x1C): range in bits 4:3.
Reading: one 14-byte burst from ACCEL_XOUT_H (0x3B) gives ax, ay, az,
temperature, gx, gy, gz as big-endian signed 16-bit numbers, all from the
same instant. Divide by the sensitivity of the chosen range to get g and deg/s.
"""
import struct
import time

from ..base import SensorError
from ..sample import Sample
from .base import RealDriver
from .i2c import open_smbus

SMPLRT_DIV, CONFIG, GYRO_CONFIG, ACCEL_CONFIG = 0x19, 0x1A, 0x1B, 0x1C
ACCEL_XOUT_H, PWR_MGMT_1, WHO_AM_I = 0x3B, 0x6B, 0x75

ACCEL_RANGES = {2: (0, 16384.0), 4: (1, 8192.0), 8: (2, 4096.0), 16: (3, 2048.0)}   # g: (bits, counts/g)
GYRO_RANGES = {250: (0, 131.0), 500: (1, 65.5), 1000: (2, 32.8), 2000: (3, 16.4)}    # dps: (bits, counts/dps)


def sample_rate_divider(rate_hz, dlpf_cfg):
    """Divider for SMPLRT_DIV and the rate it really gives."""
    if not 0 <= dlpf_cfg <= 7:
        raise ValueError(f"sensors.accel.dlpf_cfg must be 0-7, not {dlpf_cfg}")
    base = 1000.0 if 1 <= dlpf_cfg <= 6 else 8000.0
    div = int(round(base / rate_hz)) - 1
    if not 0 <= div <= 255:
        raise ValueError(f"sensors.accel.sample_rate_hz {rate_hz} not reachable "
                         f"(internal rate {base:.0f} Hz, divider 0-255)")
    return div, base / (1 + div)


def range_config(table, value, key):
    if value not in table:
        raise ValueError(f"sensors.accel.{key} must be one of {sorted(table)}, not {value}")
    bits, sens = table[value]
    return bits << 3, sens                     # range bits sit at 4:3 in the register


def decode_burst(block, accel_sens, gyro_sens):
    """14 raw bytes -> Sample data in physical units."""
    ax, ay, az, _temp, gx, gy, gz = struct.unpack(">7h", bytes(block))
    return {"ax_g": ax / accel_sens, "ay_g": ay / accel_sens, "az_g": az / accel_sens,
            "gx_dps": gx / gyro_sens, "gy_dps": gy / gyro_sens, "gz_dps": gz / gyro_sens}


class Mpu6050Driver(RealDriver):
    def __init__(self, cfg, i2c_bus, clock, retry_s, bus_factory=open_smbus):
        super().__init__("accel", 1.0 / cfg["sample_rate_hz"], clock, retry_s)
        self.addr = cfg["address"]
        self.bus_number = i2c_bus
        self.who_am_i = cfg["expected_who_am_i"]
        self.dlpf = cfg["dlpf_cfg"]
        # Check the config now (ValueError = config mistake, fix the YAML).
        self.divider, self.actual_rate_hz = sample_rate_divider(cfg["sample_rate_hz"], self.dlpf)
        self.accel_reg, self.accel_sens = range_config(ACCEL_RANGES, cfg["accel_range_g"], "accel_range_g")
        self.gyro_reg, self.gyro_sens = range_config(GYRO_RANGES, cfg["gyro_range_dps"], "gyro_range_dps")
        self._bus_factory = bus_factory
        self.bus = None

    def _open_hw(self):
        self.bus = self._bus_factory(self.bus_number)
        ident = self.bus.read_byte_data(self.addr, WHO_AM_I)
        if ident != self.who_am_i:
            raise SensorError(f"WHO_AM_I is 0x{ident:02X}, expected 0x{self.who_am_i:02X}")
        self.bus.write_byte_data(self.addr, PWR_MGMT_1, 0x00)        # wake up
        time.sleep(0.1)                                              # let the clock settle
        self.bus.write_byte_data(self.addr, CONFIG, self.dlpf)
        self.bus.write_byte_data(self.addr, SMPLRT_DIV, self.divider)
        self.bus.write_byte_data(self.addr, GYRO_CONFIG, self.gyro_reg)
        self.bus.write_byte_data(self.addr, ACCEL_CONFIG, self.accel_reg)

    def _read_hw(self):
        t = self.clock.now()
        block = self.bus.read_i2c_block_data(self.addr, ACCEL_XOUT_H, 14)
        return [Sample("accel", t, decode_burst(block, self.accel_sens, self.gyro_sens))]

    def _close_hw(self):
        if self.bus is not None:
            self.bus.close()
            self.bus = None
