"""System part of the health status: CPU load and Raspberry Pi temperature."""
from pathlib import Path

try:
    import psutil          # in requirements.txt; optional so a missing install is not fatal
except ImportError:        # pragma: no cover
    psutil = None


def cpu_temperature_c(path):
    """The Pi kernel writes the SoC temperature in millidegrees to this file.
    On a laptop the file does not exist: return None."""
    try:
        return round(int(Path(path).read_text().strip()) / 1000.0, 1)
    except (OSError, ValueError):
        return None


def system_status(cpu_temp_path):
    return {
        # interval=None: load since the previous call, so it never blocks.
        "cpu_percent": psutil.cpu_percent(interval=None) if psutil else None,
        "memory_percent": psutil.virtual_memory().percent if psutil else None,
        "cpu_temp_c": cpu_temperature_c(cpu_temp_path),
    }
