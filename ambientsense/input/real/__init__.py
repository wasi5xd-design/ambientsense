"""Real hardware drivers for the Raspberry Pi 3 (system.mode: real).

Hardware libraries (gpiozero/lgpio, smbus2, sounddevice) are imported only
when a driver opens its device, so this package imports on any laptop. A
missing library or device becomes a SensorError, never a crash.
"""
from .gpio_sensors import PirDriver, UltrasonicDriver
from .inmp441 import MicDriver
from .mpu6050 import Mpu6050Driver
from .veml7700 import Veml7700Driver

REAL_CLASSES = {"pir": PirDriver, "ultrasonic": UltrasonicDriver,
                "accel": Mpu6050Driver, "light": Veml7700Driver, "mic": MicDriver}
