"""Whole edge node without a broker: python -m pytest tests/test_main.py -v"""
from ambientsense.eventlog.jsonl_logger import read_events
from ambientsense.main import App
from tests.fakes import FakeClient


def test_demo_scenario_logs_publishes_and_notifies_all_three_events(cfg, capsys):
    clients = []

    def factory(cid):
        clients.append(FakeClient(cid, auto_connect=True, auto_ack=True))
        return clients[-1]

    events = App(cfg, "scenarios/demo_all.yaml", client_factory=factory).run()
    assert [e["event"] for e in events] == ["B1", "A1", "C5"]
    assert [r["event"] for r in read_events(cfg["logging"]["path"])] == ["B1", "A1", "C5"]
    sent = [s for s in clients[0].sent if s[0].endswith("/events")]
    assert len(sent) == 3
    assert any(s[0].endswith("/health") for s in clients[0].sent)
    out = capsys.readouterr().out
    for label in ("Knock on table", "Person approaching", "Light left on"):
        assert label in out


def test_without_broker_events_wait_in_the_outbox(cfg):
    from ambientsense.communication.outbox import Outbox
    App(cfg, "scenarios/b1_knock.yaml", client_factory=lambda cid: FakeClient(cid)).run()
    ob = cfg["communication"]["outbox"]
    assert Outbox(ob["path"], ob["max_items"]).count() == 2      # both knocks kept for later


def test_every_scenario_gives_exactly_its_expected_events(cfg):
    """The same check as tools/run_scenario.py, for every scenario file."""
    import glob
    for path in sorted(glob.glob("scenarios/*.yaml")):
        app = App(cfg, path, client_factory=lambda cid: FakeClient(cid))
        got = app.run()
        exp = app.scenario.expected
        assert len(got) == len(exp), path
        for e, x in zip(got, exp):
            assert e["event"] == x["event"] and x["after_s"] <= e["t"] <= x["before_s"], path
