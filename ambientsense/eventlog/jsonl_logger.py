"""Module 7.3 Logging (R4): every recognized event, one JSON object per line.

JSON Lines: each line is a complete JSON document. If the Pi loses power in
the middle of a write, only the last line is damaged; every earlier event is
still readable. Rotation uses Python's standard RotatingFileHandler: when the
file reaches max_file_mb it becomes events.jsonl.1, and only backup_count old
files are kept, so the SD card can never fill up.
"""
import json
import logging
import logging.handlers
from pathlib import Path


class EventLogger:
    def __init__(self, log_cfg):
        if log_cfg["format"] != "jsonl":
            raise ValueError(f"logging.format {log_cfg['format']!r} not supported; use 'jsonl'")
        self.path = Path(log_cfg["path"])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A private logger object, not the root logger: console messages
        # never end up in the event file and events never on the console.
        self._log = logging.getLogger(f"ambientsense.events.{self.path.resolve()}")
        self._log.setLevel(logging.INFO)
        self._log.propagate = False
        self._handler = logging.handlers.RotatingFileHandler(
            self.path, maxBytes=int(log_cfg["max_file_mb"] * 1024 * 1024),
            backupCount=log_cfg["backup_count"], encoding="utf-8")
        self._handler.setFormatter(logging.Formatter("%(message)s"))   # the line is just the JSON
        self._log.addHandler(self._handler)

    def log(self, message):
        """message: dict from messages.event_message()."""
        self._log.info(json.dumps(message, separators=(",", ":")))
        self._handler.flush()             # on disk now, not when the buffer fills

    def close(self):
        self._log.removeHandler(self._handler)
        self._handler.close()


def read_events(path):
    """Read a JSON Lines file back; skips a damaged last line."""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out
