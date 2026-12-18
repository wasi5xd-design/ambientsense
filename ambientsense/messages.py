"""The JSON message formats shared by Logging (7.3), Communication (7.4),
Notification (7.5) and the PC dashboard (7.6). Defined once, here, so the Pi
and the PC always agree on field names.
"""
import uuid
from datetime import datetime, timezone

SCHEMA_VERSION = 1


def iso(wall_s):
    """Unix seconds -> ISO 8601 UTC string with milliseconds."""
    return datetime.fromtimestamp(wall_s, tz=timezone.utc).isoformat(timespec="milliseconds")


def event_message(ev, clock, station_id, labels):
    """DetectedEvent -> dict. 'id' is unique, so a message delivered twice
    (MQTT QoS 1 = at least once) can be recognised and shown once."""
    return {
        "type": "event",
        "schema": SCHEMA_VERSION,
        "id": uuid.uuid4().hex,
        "station_id": station_id,
        "event": ev.event,
        "label": labels.get(ev.event, ev.event),
        "ts": iso(clock.wall(ev.t)),
        "t": round(ev.t, 3),          # shared-clock time, for ordering
        "score": ev.score,
        "sensors": list(ev.sensors),
        "features": ev.features,
    }


def health_message(clock, station_id, started_t, sensors, system, comms):
    """Periodic health status (R5).
    sensors: InputManager.health(); system: cpu/temperature; comms: mqtt/outbox."""
    now = clock.now()
    return {
        "type": "health",
        "schema": SCHEMA_VERSION,
        "station_id": station_id,
        "ts": iso(clock.wall(now)),
        "uptime_s": round(now - started_t, 1),
        "sensors": sensors,
        "system": system,
        "comms": comms,
    }


def status_message(station_id, online, wall_s):
    """Retained online/offline flag. The offline version is also the MQTT
    last will, sent by the broker if the Pi disappears without saying goodbye."""
    return {"type": "status", "schema": SCHEMA_VERSION, "station_id": station_id,
            "online": online, "ts": iso(wall_s)}
