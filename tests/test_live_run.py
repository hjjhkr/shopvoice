"""The background run behind both views: it records every step, survives redraws and becomes a turn when it ends."""
import threading

from voice_agent.ui import live


class FakeSession:
    def __init__(self, gate: threading.Event | None = None, fail: bool = False):
        self.gate, self.fail = gate, fail

    def stream_text(self, text, speak):
        yield {"event": "start", "node": "router"}
        yield {"event": "end", "node": "router", "update": {"x": 1}, "state": {"transcript": text}}
        if self.gate:
            self.gate.wait(5)
        if self.fail:
            raise RuntimeError("boom")
        yield {"event": "final", "state": {"transcript": text, "final_text": "done"}}


def test_run_is_visible_while_running_and_becomes_one_turn():
    gate = threading.Event()
    ss = {"session": FakeSession(gate), "turns": []}
    run = live.start(ss, "hello", None)
    assert live.start(ss, "second", None) is run                 # a second request does not start while one runs
    for _ in range(100):
        snap = run.snapshot()
        if snap.events:
            break
        run.wait(0.02)
    assert snap.events == [("router", {"x": 1})] and not snap.done
    assert live.collect(ss) is False and ss["turns"] == []       # still running: nothing stored yet
    gate.set()
    assert run.wait(5)
    assert live.collect(ss) is True and not live.busy(ss)
    assert ss["turns"] == [{"result": {"transcript": "hello", "final_text": "done"}, "events": [("router", {"x": 1})]}]
    assert ss["autoplay_turn"] == 0


def test_a_failing_run_reports_the_error_instead_of_hanging():
    ss = {"session": FakeSession(fail=True), "turns": []}
    run = live.start(ss, "hello", None)
    assert run.wait(5)
    assert live.collect(ss) is True
    assert "boom" in ss["run_error"] and len(ss["turns"]) == 1  # the steps that did run are kept for the developer view
    assert ss["turns"][0]["result"]["final_text"] == live.FAILED_REPLY
