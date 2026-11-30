"""A request that keeps running while the page is redrawn, so the two views can be switched mid-run.

Streamlit stops the running script whenever a widget changes, including the view switch. If the agent ran inside the
script, switching views would cancel the request. Instead it runs on a background thread and records every event; each
view redraws its own rendering of that record a few times a second (an ``st.fragment`` with ``run_every``). Switching
views only changes which rendering is drawn: the run itself never notices.

The thread never calls Streamlit. When it ends, ``collect`` turns the record into a turn in the same format as before
(``{"result": final state, "events": [(node, update), ...]}``).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, MutableMapping

POLL_SECONDS = 0.5
FAILED_REPLY = "Sorry, something went wrong on my side. Please try again in a moment."


@dataclass
class Snapshot:
    text: str | None
    audio: str | None
    started: float
    running: str | None                       # node currently running, if any
    events: list[tuple[str, dict]]            # finished nodes, in order
    states: list[dict]                        # graph state right after each finished node
    state: dict                               # latest state
    done: bool
    error: str | None


@dataclass
class LiveRun:
    session: Any
    text: str | None = None
    audio: str | None = None
    speak: bool = True
    started: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._running: str | None = None
        self._events: list[tuple[str, dict]] = []
        self._states: list[dict] = []
        self._state: dict = {}
        self._done = False
        self._error: str | None = None
        self._thread = threading.Thread(target=self._run, name="shopvoice-run", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            stream = (self.session.stream_audio(self.audio, self.speak) if self.audio
                      else self.session.stream_text(self.text or "", self.speak))
            for ev in stream:
                with self._lock:
                    if ev["event"] == "start":
                        self._running = ev["node"]
                    elif ev["event"] == "end":
                        self._events.append((ev["node"], ev["update"]))
                        self._states.append(ev["state"])
                        self._state = ev["state"]
                        self._running = None
                    else:
                        self._state = dict(ev["state"])
        except Exception as e:  # noqa: BLE001 - shown in the page instead of killing the thread silently
            with self._lock:
                self._error = f"{type(e).__name__}: {e}"
        finally:
            with self._lock:
                self._running = None
                self._done = True

    def snapshot(self) -> Snapshot:
        with self._lock:
            return Snapshot(self.text, self.audio, self.started, self._running, list(self._events), list(self._states),
                            self._state, self._done, self._error)

    def wait(self, timeout: float | None = None) -> bool:
        self._thread.join(timeout)
        return not self._thread.is_alive()


def start(ss: MutableMapping, text: str | None, audio: str | None) -> LiveRun:
    """Start a request unless one is already running (the inputs are disabled meanwhile, this is a second guard)."""
    if ss.get("live") is None:
        ss["live"] = LiveRun(ss["session"], text, audio, ss.get("speak", True))
        ss["run_error"] = None
        ss["mic_round"] = ss.get("mic_round", 0) + 1     # both views key their recorder on this: a fresh mic per question
    return ss["live"]


def mic_key(ss: MutableMapping, view: str) -> str:
    """Widget key of the recorder in `view`. It changes after every request, so the next question starts from an
    empty recorder instead of the last clip (which would also have to be recognised as already sent)."""
    return f"{view}_mic_{ss.get('mic_round', 0)}"


def busy(ss: MutableMapping) -> bool:
    return ss.get("live") is not None


def collect(ss: MutableMapping) -> bool:
    """If the running request has ended, store it as a turn and return True (the caller then reruns the page)."""
    live: LiveRun | None = ss.get("live")
    if live is None:
        return False
    snap = live.snapshot()
    if not snap.done:
        return False
    ss["live"] = None
    if snap.error:
        ss["run_error"] = snap.error
    if snap.events:
        result = snap.state
        if snap.error and not result.get("final_text"):
            result = {**result, "final_text": FAILED_REPLY}
        ss["turns"].append({"result": result, "events": snap.events})
        ss["autoplay_turn"] = len(ss["turns"]) - 1
    return True
