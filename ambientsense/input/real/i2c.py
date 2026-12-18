"""Open an I2C bus with smbus2 (decision D1: direct register access)."""


def open_smbus(bus_number):
    from smbus2 import SMBus        # Linux only; ImportError/OSError -> SensorError upstream
    return SMBus(bus_number)
