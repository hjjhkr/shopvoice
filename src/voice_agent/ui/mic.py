"""A big, phone-friendly microphone button (a Streamlit v2 component).

Streamlit's own recorder is a small icon that is hard to hit on a phone and gives little feedback. This button:
  * tap to start, tap again to send, or press and hold, then release to send;
  * turns red and shows a timer while recording, with a cancel button; stops by itself after 30 s;
  * explains what is wrong when the microphone cannot be used (page not on HTTPS, permission denied).
The recording goes back to Python as a data URL (WebM/Opus in Chrome and Android, MP4/AAC in Safari and iOS);
the ASR decodes either with PyAV.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass

import streamlit as st

MAX_SECONDS = 30

HTML = """
<div class="sv-mic" data-state="idle">
  <button class="btn" type="button" aria-label="Record your question">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11z"/></svg>
  </button>
  <div class="txt">
    <div class="main">Tap to talk</div>
    <div class="sub">or press and hold, release to send</div>
  </div>
  <button class="cancel" type="button" aria-label="Cancel recording">✕</button>
</div>
"""

CSS = """
.sv-mic{display:flex;align-items:center;gap:14px;padding:8px 12px;border:2px solid #2a78d6;border-radius:20px;background:#fff;
  box-shadow:0 4px 18px rgba(42,120,214,.18);font-family:system-ui,-apple-system,"Segoe UI",sans-serif;
  -webkit-user-select:none;user-select:none;-webkit-touch-callout:none}
.btn{flex:none;width:68px;height:68px;border-radius:50%;border:0;background:#2a78d6;color:#fff;display:grid;place-items:center;
  cursor:pointer;touch-action:none;-webkit-tap-highlight-color:transparent;transition:transform .12s,background .2s}
.btn svg{width:32px;height:32px;fill:currentColor}
.btn:active{transform:scale(.94)}
.txt{flex:1;min-width:0}
.main{font-weight:700;font-size:1.05rem;color:#1b2430}
.sub{font-size:.85rem;color:#6b7482;margin-top:2px}
.cancel{display:none;flex:none;width:40px;height:40px;border-radius:50%;border:1px solid #d6dbe3;background:#fff;color:#6b7482;
  font-size:1rem;cursor:pointer}
.sv-mic[data-state="rec"]{border-color:#d03b3b;box-shadow:0 4px 18px rgba(208,59,59,.22)}
.sv-mic[data-state="rec"] .btn{background:#d03b3b;animation:pulse 1.2s ease-in-out infinite}
.sv-mic[data-state="rec"] .main{color:#d03b3b}
.sv-mic[data-state="rec"] .cancel{display:block}
.sv-mic[data-state="starting"] .btn,.sv-mic[data-state="sending"] .btn{background:#8fb5e6}
.sv-mic[data-state="off"]{border-color:#d6dbe3;box-shadow:none}
.sv-mic[data-state="off"] .btn{background:#c4cbd6;cursor:default}
.sv-mic[data-state="error"]{border-color:#e0a800}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 rgba(208,59,59,.45)}50%{box-shadow:0 0 0 12px rgba(208,59,59,0)}}
"""

JS = """
const HOLD_MS = 450;
const MAX_MS = __MAX_MS__;
const roots = new WeakMap();

function pickMime() {
  if (typeof MediaRecorder === "undefined") return "";
  for (const m of ["audio/webm;codecs=opus", "audio/mp4", "audio/webm", "audio/aac"]) {
    if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) return m;
  }
  return "";
}

export default function (component) {
  const { parentElement, data, setTriggerValue } = component;
  let st = roots.get(parentElement);
  if (!st) {
    const box = parentElement.querySelector(".sv-mic");
    st = { box, btn: box.querySelector(".btn"), main: box.querySelector(".main"), sub: box.querySelector(".sub"),
           cancel: box.querySelector(".cancel"), rec: null, stream: null, chunks: [], state: "idle",
           startedThisPress: false, downAt: 0, timer: null, t0: 0, stopWhenReady: false, discard: false,
           disabled: false };
    roots.set(parentElement, st);

    const show = (state, main, sub) => {
      st.state = state; st.box.dataset.state = state;
      if (main !== undefined) st.main.textContent = main;
      if (sub !== undefined) st.sub.textContent = sub;
    };
    st.show = show;
    const idle = () => st.disabled ? show("off", "One moment…", "I'm still answering your last question")
                                   : show("idle", "Tap to talk", "or press and hold, release to send");
    st.idle = idle;

    const release = () => {
      clearInterval(st.timer); st.timer = null;
      if (st.stream) st.stream.getTracks().forEach((t) => t.stop());   // turns the phone's mic indicator off
      st.stream = null; st.rec = null;
    };

    const start = async () => {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
        show("error", "The microphone is not available here",
             location.protocol === "https:" ? "This browser cannot record audio. Use Type instead."
                                            : "Open the https:// address of this page to use the mic.");
        return;
      }
      show("starting", "Starting the mic…", "");
      st.stopWhenReady = false; st.discard = false; st.chunks = [];
      try {
        st.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      } catch (e) {
        release();
        show("error", "Microphone access was blocked",
             "Allow the microphone for this site in the browser settings, then try again.");
        return;
      }
      const mime = pickMime();
      st.rec = mime ? new MediaRecorder(st.stream, { mimeType: mime }) : new MediaRecorder(st.stream);
      st.rec.ondataavailable = (e) => { if (e.data && e.data.size) st.chunks.push(e.data); };
      st.rec.onstop = () => {
        const type = (st.rec && st.rec.mimeType) || mime || "audio/webm";
        const blob = new Blob(st.chunks, { type });
        const tooShort = Date.now() - st.t0 < 500;
        const discard = st.discard;
        release();
        if (discard) { idle(); return; }
        if (tooShort || !blob.size) { show("idle", "That was too short", "Tap, speak, then tap again to send"); return; }
        show("sending", "Sending…", "");
        const reader = new FileReader();
        reader.onloadend = () => setTriggerValue("audio", reader.result);
        reader.readAsDataURL(blob);
      };
      st.rec.start(250);
      st.t0 = Date.now();
      show("rec", "Listening… 0:00", st.startedThisPress ? "Release to send, or tap ✕ to cancel" : "Tap to send");
      st.timer = setInterval(() => {
        const s = Math.floor((Date.now() - st.t0) / 1000);
        st.main.textContent = `Listening… ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
        if (Date.now() - st.t0 >= MAX_MS) stop();
      }, 250);
      if (st.stopWhenReady) stop();
    };

    const stop = () => {
      if (st.rec && st.rec.state === "recording") st.rec.stop();
      else if (st.state === "starting") st.stopWhenReady = true;
    };

    st.btn.addEventListener("contextmenu", (e) => e.preventDefault());
    st.btn.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      if (st.disabled || st.state === "sending" || st.state === "off") return;
      if (st.state === "rec" || st.state === "starting") { st.startedThisPress = false; return; }
      st.startedThisPress = true; st.downAt = Date.now();
      start();
    });
    const up = () => {
      if (st.state !== "rec" && st.state !== "starting") return;
      if (st.startedThisPress) {
        st.startedThisPress = false;
        if (Date.now() - st.downAt >= HOLD_MS) stop();          // press and hold: release sends
        else st.sub.textContent = "Tap to send, or ✕ to cancel"; // a tap: keep recording until the next tap
      } else {
        stop();                                                  // second tap: send
      }
    };
    st.btn.addEventListener("pointerup", up);
    st.btn.addEventListener("pointercancel", up);
    st.cancel.addEventListener("click", () => { st.discard = true; stop(); });
  }
  st.disabled = !!(data && data.disabled);
  if (st.state === "idle" || st.state === "off" || st.state === "sending" || st.state === "error") st.idle();
}
""".replace("__MAX_MS__", str(MAX_SECONDS * 1000))

_component = st.components.v2.component("shopvoice_mic", html=HTML, css=CSS, js=JS)


@dataclass
class Clip:
    data: bytes
    mime: str

    @property
    def suffix(self) -> str:
        return {"audio/mp4": ".m4a", "audio/aac": ".aac", "audio/mpeg": ".mp3", "audio/wav": ".wav"}.get(self.mime, ".webm")

    def getvalue(self) -> bytes:          # same interface as Streamlit's UploadedFile, for save_clip()
        return self.data

    @property
    def name(self) -> str:
        return f"mic{self.suffix}"


def mic(key: str, disabled: bool = False) -> Clip | None:
    """Draw the button. Returns the recording on the run right after the user sends one, else None."""
    result = _component(key=key, data={"disabled": disabled}, on_audio_change=lambda: None)
    return parse_data_url(getattr(result, "audio", None))


def parse_data_url(url: object) -> Clip | None:
    """'data:audio/webm;codecs=opus;base64,....' -> Clip(bytes, 'audio/webm'); anything else -> None."""
    if not isinstance(url, str) or not url.startswith("data:") or "," not in url:
        return None
    header, b64 = url.split(",", 1)
    mime = header.removeprefix("data:").split(";")[0] or "audio/webm"
    try:
        data = base64.b64decode(b64, validate=True)
    except ValueError:
        return None
    return Clip(data, mime) if data else None
