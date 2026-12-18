"""7.5 Local Notification: python -m pytest tests/test_notification.py -v"""
from ambientsense.detection.events import DetectedEvent
from ambientsense.input.clock import VirtualClock
from ambientsense.messages import event_message
from ambientsense.notification import Notifier, make_display
from ambientsense.notification.notifier import ConsoleDisplay


class FakeTime:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def msg(event="B1", labels=None):
    labels = labels or {"B1": "Knock on table"}
    ev = DetectedEvent(event, 3.0, 2.0, ("mic", "accel"), {})
    return event_message(ev, VirtualClock(start_wall=1_800_000_000.0), "s", labels)


def test_console_backend_shows_label_then_returns_to_idle(cfg, capsys):
    now = FakeTime()
    n = Notifier(cfg["notification"], make_display(cfg), now=now)
    n.notify(msg())
    out = capsys.readouterr().out
    assert cfg["notification"]["idle_text"] in out
    assert "EVENT B1" in out and "Knock on table" in out
    now.t = cfg["notification"]["display_s"] - 0.1
    n.tick()
    assert capsys.readouterr().out == ""              # still showing the event
    now.t = cfg["notification"]["display_s"] + 0.1
    n.tick()
    assert cfg["notification"]["idle_text"] in capsys.readouterr().out


def test_labels_come_from_config_and_fit_the_screen(cfg):
    for label in cfg["notification"]["labels"].values():
        assert len(label) <= cfg["notification"]["max_label_chars"]


def test_too_long_label_is_cut(cfg):
    shown = []

    class Recorder:
        def show(self, lines):
            shown.append(lines)

    n = Notifier(cfg["notification"], Recorder())
    n.notify(msg(labels={"B1": "A very very long label for the OLED"}))
    assert len(shown[-1][1]) == cfg["notification"]["max_label_chars"]


def test_make_display_console(cfg):
    assert isinstance(make_display(cfg), ConsoleDisplay)
