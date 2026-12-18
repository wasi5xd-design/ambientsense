"""7.3 Logging: python -m pytest tests/test_eventlog.py -v"""
import json

from ambientsense.detection.events import DetectedEvent
from ambientsense.eventlog import EventLogger
from ambientsense.eventlog.jsonl_logger import read_events
from ambientsense.input.clock import VirtualClock
from ambientsense.messages import event_message

LABELS = {"B1": "Knock on table"}


def knock(t=3.002):
    return DetectedEvent("B1", t, 4.95, ("mic", "accel"),
                         {"audio_ratio": 65.6, "accel_peak_g": 0.247, "offset_s": 0.003})


def test_event_logged_with_all_required_fields(cfg):
    clock = VirtualClock(start_wall=1_800_000_000.0)      # fixed wall time
    msg = event_message(knock(), clock, "station-x", LABELS)
    logger = EventLogger(cfg["logging"])
    logger.log(msg)
    logger.close()
    rows = read_events(cfg["logging"]["path"])
    assert len(rows) == 1
    r = rows[0]
    assert r["event"] == "B1" and r["label"] == "Knock on table"
    assert r["ts"] == "2027-01-15T08:00:03.002+00:00"    # wall time of t=3.002 s
    assert r["score"] == 4.95
    assert r["sensors"] == ["mic", "accel"]
    assert r["features"]["accel_peak_g"] == 0.247
    assert r["station_id"] == "station-x" and len(r["id"]) == 32


def test_one_json_object_per_line(cfg):
    clock = VirtualClock(start_wall=0.0)
    logger = EventLogger(cfg["logging"])
    for i in range(3):
        logger.log(event_message(knock(i), clock, "s", LABELS))
    logger.close()
    lines = open(cfg["logging"]["path"], encoding="utf-8").read().splitlines()
    assert len(lines) == 3
    assert all(json.loads(ln)["type"] == "event" for ln in lines)


def test_rotation_keeps_backup_count_files(cfg, tmp_path):
    cfg["logging"]["max_file_mb"] = 0.001          # about 1 KB, so a few events rotate
    cfg["logging"]["backup_count"] = 2
    clock = VirtualClock(start_wall=0.0)
    logger = EventLogger(cfg["logging"])
    for i in range(30):
        logger.log(event_message(knock(i), clock, "s", LABELS))
    logger.close()
    names = sorted(p.name for p in tmp_path.glob("events.jsonl*"))
    assert names == ["events.jsonl", "events.jsonl.1", "events.jsonl.2"]


def test_damaged_last_line_is_skipped(cfg):
    clock = VirtualClock(start_wall=0.0)
    logger = EventLogger(cfg["logging"])
    logger.log(event_message(knock(), clock, "s", LABELS))
    logger.close()
    with open(cfg["logging"]["path"], "a", encoding="utf-8") as f:
        f.write('{"type": "event", "eve')               # power cut mid-write
    assert len(read_events(cfg["logging"]["path"])) == 1
