"""Module 7.7 Configuration (R7): load the single YAML file all modules share."""
from pathlib import Path

import yaml

REQUIRED_SECTIONS = ("system", "sensors", "events", "logging",
                     "communication", "notification")


class ConfigError(Exception):
    """Raised when config.yaml is missing or incomplete."""


def load_config(path="config/config.yaml"):
    """Read config.yaml and check that every top-level section exists.

    We fail at start-up, with a clear message, instead of crashing later
    in the middle of a demo because one key was missing.
    """
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")
    with path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)      # safe_load never executes code from the file
    if not isinstance(cfg, dict):
        raise ConfigError(f"{path} is empty or not a YAML mapping")
    missing = [s for s in REQUIRED_SECTIONS if s not in cfg]
    if missing:
        raise ConfigError(f"{path} is missing sections: {', '.join(missing)}")
    return cfg
