"""A big, phone-friendly microphone button (a Streamlit v2 component).

Streamlit's own recorder is a small icon that is hard to hit on a phone and gives little feedback. This button:
  * tap to start, tap again to send, or press and hold, then release to send;
  * turns red and shows a timer while recording, with a cancel button; stops by itself after 30 s;
  * asks for the microphone permission first ("Allow the microphone"), so the browser's prompt never interrupts a
    recording; checks the permission when the page loads and, when it is blocked, says how to turn it back on
    (iPhone, Android, in-app browsers such as WeChat, pages not on HTTPS).
The recording goes back to Python as a data URL (WebM/Opus in Chrome and Android, MP4/AAC in Safari and iOS);
the ASR decodes either with PyAV.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass

import streamlit as st

from voice_agent.logging_utils import log_event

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
.sv-mic[data-state="error"] .main{color:#9a6400}
.sv-mic[data-state="ask"] .btn{background:#12885f}
.sv-mic[data-state="ask"]{border-color:#12885f;box-shadow:0 4px 18px rgba(18,136,95,.18)}
.sv-mic[data-state="asking"] .btn{background:#8fd1b5}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 rgba(208,59,59,.45)}50%{box-shadow:0 0 0 12px rgba(208,59,59,0)}}
"""

JS = r"""
const HOLD_MS = 450;
const MAX_MS = __MAX_MS__;
const roots = new WeakMap();
const UA = navigator.userAgent || "";
// Apps whose built-in browser usually refuses the microphone: WeChat, QQ, Weibo, DingTalk, Feishu, Alipay, Facebook...
const IN_APP = /MicroMessenger|WeChat|\bQQ\/|Weibo|DingTalk|Lark|Feishu|AlipayClient|FBAN|FBAV|Instagram|\bLine\//i.test(UA);
const IOS = /iPhone|iPad|iPod/.test(UA) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const ANDROID = /Android/i.test(UA);
const OPEN_IN_BROWSER = "This app's built-in browser blocks the microphone. Tap ··· at the top right and choose " +
                        "Open in Browser (在浏览器打开), then use the mic there.";

function pickMime() {
  if (typeof MediaRecorder === "undefined") return "";
  for (const m of ["audio/webm;codecs=opus", "audio/mp4", "audio/webm", "audio/aac"]) {
    if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) return m;
  }
  return "";
}

function canRecord() {
  return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia) && typeof MediaRecorder !== "undefined";
}

function noMicHelp() {
  if (location.protocol !== "https:" && location.hostname !== "localhost" && location.hostname !== "127.0.0.1")
    return ["The microphone needs a secure page", "Open the https:// address of this page, then tap the mic again."];
  if (IN_APP) return ["The microphone is blocked here", OPEN_IN_BROWSER];
  return ["This browser cannot record audio", "Try Safari or Chrome, or use Type instead."];
}

function deniedHelp() {
  if (IN_APP) return ["The microphone is blocked here", OPEN_IN_BROWSER];
  // On iPhone, Chrome, Firefox and Edge get the mic only if iOS allows that APP to use it. When iOS says no, the
  // browser refuses at once, with no prompt, while the site's own permission still reads "prompt".
  const iosApp = /CriOS/.test(UA) ? "Chrome" : /FxiOS/.test(UA) ? "Firefox" : /EdgiOS/.test(UA) ? "Edge" : "";
  if (IOS && iosApp)
    return [`Your iPhone blocks the microphone for ${iosApp}`,
            `Open the Settings app → Apps → ${iosApp} → turn on Microphone, then reload this page. ` +
            "Or open this page in Safari."];
  if (IOS)
    return ["Microphone access is off", "Tap aA in the address bar → Website Settings → Microphone → Allow. " +
            "If it is still off: Settings app → Apps → Safari → Microphone → Allow. Then reload this page."];
  if (ANDROID)
    return ["Microphone access is off", "Tap the icon left of the address → Permissions → Microphone → Allow, then reload this page."];
  return ["Microphone access is off", "Click the icon left of the address bar, allow the microphone, then reload this page."];
}

function errorHelp(e) {
  const name = (e && e.name) || "Error";
  if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") return deniedHelp();
  if (name === "NotFoundError" || name === "DevicesNotFoundError" || name === "OverconstrainedError")
    return ["No microphone found", "Connect or enable a microphone, or use Type instead."];
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError")
    return ["The microphone is busy", "Another app (a call, a voice memo) is using it. Close that app and tap again."];
  if (name === "NoMediaDevices") return noMicHelp();
  return ["The microphone could not start", "Tap to try again, or use Type instead."];
}

export default function (component) {
  const { parentElement, data, setTriggerValue } = component;
  let st = roots.get(parentElement);
  if (!st) {
    const box = parentElement.querySelector(".sv-mic");
    st = { box, btn: box.querySelector(".btn"), main: box.querySelector(".main"), sub: box.querySelector(".sub"),
           cancel: box.querySelector(".cancel"), rec: null, stream: null, chunks: [], state: "idle",
           startedThisPress: false, downAt: 0, timer: null, t0: 0, stopWhenReady: false, discard: false,
           disabled: false, perm: window.__svMicGranted ? "granted" : "unknown" };
    roots.set(parentElement, st);

    const show = (state, main, sub) => {
      st.state = state; st.box.dataset.state = state;
      if (main !== undefined) st.main.textContent = main;
      if (sub !== undefined) st.sub.textContent = sub;
    };
    const showError = (help, code) => show("error", help[0], help[1] + (code ? ` (${code})` : ""));
    // Tell the server what happened (logs/mic_events.jsonl), so a failure on someone's phone can be diagnosed.
    // Never while recording: each report reruns the page.
    const report = (kind, extra) => {
      try { setTriggerValue("event", JSON.stringify({ kind, perm: st.perm, inApp: IN_APP, ua: UA, ...(extra || {}) })); }
      catch (e) { /* diagnostics must never break the button */ }
    };
    st.report = report;

    // What the button offers when nothing is happening, given what we know about the microphone permission.
    const idle = () => {
      if (st.disabled) return show("off", "One moment…", "I'm still answering your last question");
      if (!canRecord()) return showError(noMicHelp());
      if (st.perm === "denied") return showError(deniedHelp());
      if (st.perm === "granted") return show("idle", "Tap to talk", "or press and hold, release to send");
      return show("ask", "Allow the microphone",
                  IN_APP ? "Tap here and choose Allow. If nothing happens: ··· → Open in Browser (在浏览器打开)."
                         : "Tap here, then choose Allow when your browser asks. You only do this once.");
    };
    st.idle = idle;
    const setPerm = (state) => {
      st.perm = state;
      if (state === "granted") window.__svMicGranted = true;
      if (["idle", "ask", "error", "off"].includes(st.state)) idle();
    };

    // Ask the browser now, before any recording: this is what makes it show its "Allow microphone?" prompt.
    if (navigator.permissions && navigator.permissions.query) {
      navigator.permissions.query({ name: "microphone" }).then((p) => {
        setPerm(p.state);                          // "granted" | "denied" | "prompt"
        p.onchange = () => setPerm(p.state);
        if (p.state !== "granted") report("load", { state: p.state });
      }).catch((e) => report("load", { state: "query failed", error: String(e) }));   // Safari < 16, Firefox
    } else {
      report("load", { state: "no permissions api", canRecord: canRecord() });
    }

    const getMic = async () => {
      if (!canRecord()) throw { name: "NoMediaDevices" };
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      setPerm("granted");
      return stream;
    };

    const askPermission = async () => {
      show("asking", "Waiting for your answer…", "Choose Allow in the browser's prompt.");
      const asked = Date.now();
      try {
        const s = await getMic();
        s.getTracks().forEach((t) => t.stop());   // only asking: the phone's mic indicator goes off again
        show("idle", "Microphone ready", "Tap to talk, or press and hold, release to send");
        report("ask granted");
      } catch (e) {
        showError(errorHelp(e), e && e.name);
        report("ask failed", { error: (e && e.name) || String(e), message: (e && e.message) || "",
                               ms: Date.now() - asked });   // well under 1 s: refused without showing a prompt
      }
    };

    const release = () => {
      clearInterval(st.timer); st.timer = null;
      if (st.stream) st.stream.getTracks().forEach((t) => t.stop());
      st.stream = null; st.rec = null;
    };

    const start = async () => {
      show("starting", "Starting the mic…", "");
      st.stopWhenReady = false; st.discard = false; st.chunks = [];
      try {
        st.stream = await getMic();
      } catch (e) {
        release();
        showError(errorHelp(e), e && e.name);
        report("start failed", { error: (e && e.name) || String(e), message: (e && e.message) || "" });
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
      if (st.disabled || ["sending", "off", "asking"].includes(st.state)) return;
      if (st.state === "rec" || st.state === "starting") { st.startedThisPress = false; return; }
      if (st.perm !== "granted") { st.startedThisPress = false; return; }   // the click handler below asks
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
    st.btn.addEventListener("click", () => {
      if (st.perm === "granted" || st.disabled || ["asking", "sending", "off", "rec", "starting"].includes(st.state)) return;
      askPermission();       // inside the tap gesture, so iPhone browsers show "Allow microphone?"
    });
  }
  const wasDisabled = st.disabled, fresh = !st.drawn;
  st.disabled = !!(data && data.disabled);
  st.drawn = true;
  if (fresh || (wasDisabled !== st.disabled && ["idle", "ask", "off", "sending", "error"].includes(st.state))) st.idle();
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
    result = _component(key=key, data={"disabled": disabled}, on_audio_change=lambda: None,
                        on_event_change=lambda: None)
    log_mic_event(getattr(result, "event", None))
    return parse_data_url(getattr(result, "audio", None))


def log_mic_event(raw: object) -> None:
    """Diagnostics the button reports (permission state, refusals and their error names, user agent)."""
    if not isinstance(raw, str) or len(raw) > 2000:
        return
    try:
        event = json.loads(raw)
    except ValueError:
        return
    if isinstance(event, dict):
        log_event("mic_events", {k: str(v)[:400] for k, v in event.items()})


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
