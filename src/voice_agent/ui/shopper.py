"""Shopper view: what a customer sees. Same service, same AgentSession, same conversation as the developer view.

The developer view shows every node, tool call and guardrail. A shopper needs none of that, but waiting 10-25 seconds
in silence is uncomfortable, so this view:
  * acknowledges the request at once and shows a plain-language checklist of what is happening (with a moving bar,
    so the page never looks frozen);
  * sends short interim replies as soon as a step has something worth saying: what is being looked for, which
    products are being compared (with photos), whether live prices are being checked;
  * ends with a friendly answer: spoken summary with audio, product cards, "good to know" notes and quick follow-ups.
Turns are stored in the same format as the developer view, so any request can be inspected there afterwards.
The request itself runs in the background (``live.py``): switching to the developer view mid-run shows the same run
live, step by step, and switching back shows the shopper's progress again.
"""
from __future__ import annotations

import html
import re
import tempfile
from pathlib import Path
from typing import Any

import streamlit as st

from voice_agent.catalog import PRICE_SNAPSHOT
from voice_agent.ui import live
from voice_agent.ui.mic import mic

CSS = """
<style>
.sh-wrap{max-width:980px;margin:0 auto}
.sh-hero{text-align:center;padding:1.6rem 1rem .6rem}
.sh-hero .logo{width:58px;height:58px;border-radius:18px;margin:0 auto .6rem;display:grid;place-items:center;font-size:28px;
  background:linear-gradient(135deg,#2a78d6,#5aa2f0);color:#fff;box-shadow:0 8px 24px rgba(42,120,214,.25)}
.sh-hero h1{font-size:1.9rem;margin:.2rem 0;letter-spacing:-.01em}
.sh-hero p{color:#5b6472;margin:.2rem 0 0;font-size:1.02rem}
.sh-cats{display:flex;flex-wrap:wrap;gap:.4rem;justify-content:center;margin:.9rem 0 .2rem}
.sh-cats span{background:#f1f5fb;border:1px solid #e1e8f3;border-radius:999px;padding:.22rem .7rem;font-size:.86rem;color:#3d4757}
.sh-msg{display:flex;gap:.7rem;margin:.9rem 0;align-items:flex-start}
.sh-msg.user{justify-content:flex-end}
.sh-av{width:34px;height:34px;border-radius:50%;flex:none;display:grid;place-items:center;font-size:17px;background:#e8f1fc}
.sh-bub{max-width:78%;padding:.7rem 1rem;border-radius:18px;line-height:1.5;font-size:1rem}
.sh-msg.user .sh-bub{background:#2a78d6;color:#fff;border-bottom-right-radius:6px}
.sh-msg.bot .sh-bub{background:#fff;border:1px solid #e6eaf0;border-bottom-left-radius:6px;box-shadow:0 2px 10px rgba(20,40,80,.05)}
.sh-msg.bot .sh-bub.safe{background:#fff8ec;border-color:#f3dfb8}
.sh-think{background:#fff;border:1px solid #e6eaf0;border-radius:18px;border-bottom-left-radius:6px;padding:.85rem 1rem;
  box-shadow:0 2px 10px rgba(20,40,80,.05);max-width:78%}
.sh-now{font-weight:600;display:flex;align-items:center;gap:.5rem}
.sh-dots span{display:inline-block;width:6px;height:6px;margin-left:3px;border-radius:50%;background:#2a78d6;animation:shb 1.2s infinite}
.sh-dots span:nth-child(2){animation-delay:.2s}.sh-dots span:nth-child(3){animation-delay:.4s}
@keyframes shb{0%,80%,100%{opacity:.25;transform:translateY(0)}40%{opacity:1;transform:translateY(-3px)}}
.sh-bar{height:6px;border-radius:6px;background:#edf1f6;margin:.6rem 0 .5rem;overflow:hidden;position:relative}
.sh-bar i{display:block;height:100%;border-radius:6px;background:linear-gradient(90deg,#2a78d6,#5aa2f0);transition:width .5s ease}
.sh-bar:after{content:"";position:absolute;inset:0;background:linear-gradient(90deg,transparent,rgba(255,255,255,.65),transparent);
  animation:shs 1.6s infinite;transform:translateX(-100%)}
@keyframes shs{to{transform:translateX(100%)}}
.sh-steps{display:flex;flex-wrap:wrap;gap:.35rem .9rem;font-size:.86rem;color:#7a8494;margin:.1rem 0 .2rem}
.sh-steps .done{color:#1f8a4c}.sh-steps .cur{color:#2a78d6;font-weight:600}
.sh-hint{font-size:.8rem;color:#8a93a2}
.sh-notes{margin:.5rem 0 0;padding:0;list-style:none}
.sh-notes li{margin:.28rem 0;padding-left:1.3rem;position:relative}
.sh-notes li:before{content:"💬";position:absolute;left:0;font-size:.85rem}
.sh-prev{display:flex;gap:.5rem;margin:.55rem 0 .1rem;flex-wrap:wrap}
.sh-prev div{display:flex;gap:.45rem;align-items:center;background:#f7f9fc;border:1px solid #e9eef5;border-radius:12px;padding:.3rem .55rem;
  font-size:.82rem;max-width:240px}
.sh-prev img{width:34px;height:34px;object-fit:contain;border-radius:6px;background:#fff}
.sh-card{background:#fff;border:1px solid #e6eaf0;border-radius:16px;padding:.8rem;height:100%;box-shadow:0 2px 12px rgba(20,40,80,.05);
  display:flex;flex-direction:column;gap:.35rem;position:relative}
.sh-card.top{border-color:#2a78d6;box-shadow:0 4px 18px rgba(42,120,214,.15)}
.sh-card .rib{position:absolute;top:.6rem;left:.6rem;background:#2a78d6;color:#fff;font-size:.72rem;font-weight:600;border-radius:999px;padding:.1rem .5rem}
.sh-card .img{height:150px;display:grid;place-items:center;background:#fafbfd;border-radius:12px}
.sh-card .img img{max-height:140px;max-width:92%;object-fit:contain}
.sh-card .nm{font-weight:600;font-size:.93rem;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:2.4em}
.sh-card .pr{font-size:1.35rem;font-weight:700;color:#1b2430}
.sh-card .pr small{font-size:.74rem;font-weight:500;color:#8a93a2;margin-left:.3rem}
.sh-card .live{font-size:.82rem;color:#1f8a4c;font-weight:600}
.sh-card .live.out{color:#b4561b}
.sh-card .st{font-size:.86rem;color:#3d4757}
.sh-card .st b{color:#e2a400;letter-spacing:.04em}
.sh-card .why{font-size:.85rem;color:#4b5563;line-height:1.4}
.sh-card .tags{display:flex;flex-wrap:wrap;gap:.25rem}
.sh-card .tags span{font-size:.72rem;background:#eef7f1;color:#1f6e43;border-radius:999px;padding:.08rem .5rem}
.sh-card .tags span.warn{background:#fdf1e7;color:#a3501a}
.sh-card a{font-size:.83rem;text-decoration:none;color:#2a78d6;font-weight:600;margin-top:auto}
.sh-cmp{background:#fff;border:1px solid #e6eaf0;border-radius:16px;padding:.9rem 1rem;margin:.8rem 0;box-shadow:0 2px 12px rgba(20,40,80,.05)}
.sh-cmp h4{margin:0 0 .5rem;font-size:1rem}
.sh-cmp .tbl{overflow-x:auto}
.sh-cmp table{border-collapse:collapse;width:100%;font-size:.84rem}
.sh-cmp th,.sh-cmp td{border-bottom:1px solid #eef1f5;padding:.35rem .5rem;text-align:left;vertical-align:top}
.sh-cmp th{color:#3d4757;font-weight:600;background:#fafbfd}
.sh-cmp td:first-child{color:#8a93a2;white-space:nowrap}
.sh-cmp ul{margin:.6rem 0 .2rem;padding-left:1.1rem;font-size:.9rem;color:#3d4757}
.sh-cmp .rec{background:#eef5fd;border-radius:12px;padding:.6rem .8rem;margin-top:.6rem;font-size:.92rem;color:#1b2430}
.sh-cmp .rev{font-size:.84rem;color:#4b5563;margin-top:.6rem}
.sh-cmp .rev a{color:#2a78d6;text-decoration:none;font-weight:600}
.sh-lab{font-size:.78rem;text-transform:uppercase;letter-spacing:.06em;color:#8a93a2;font-weight:600;margin:.7rem 0 .3rem}
</style>
"""

WELCOME = ["Recommend an eco-friendly stainless steel cleaner under fifteen dollars",
           "Find a fragrance free laundry detergent rated at least four and a half stars under twenty dollars",
           "What's the current price of the Easy-Off heavy duty oven cleaner?",
           "I need AA batteries that last, under fifteen dollars"]
CATEGORIES = ["🧽 Cleaning", "🧺 Laundry", "🍽 Dishwashing", "🧻 Paper & plastic", "🔋 Batteries", "🌸 Air fresheners", "🐜 Pest control"]

# What the shopper sees while each step runs, and the progress (0-1) once it is done.
NOW = {"asr": "Listening to your request", "input_guard": "Reading your request", "router": "Understanding what you need",
       "planner": "Deciding where to look", "retriever": "Searching 25,000 household products",
       "answerer": "Picking the best options for you", "critic": "Double-checking prices and facts",
       "finalize": "Putting your answer together", "respond_direct": "Writing a reply",
       "output_guard": "A final check", "tts": "Preparing the voice reply"}
DONE_AT = {"asr": .08, "input_guard": .12, "router": .25, "planner": .32, "retriever": .6, "answerer": .78, "critic": .88,
           "finalize": .92, "respond_direct": .9, "output_guard": .95, "tts": 1.0}
PHASES = [("Understand", {"asr", "input_guard", "router"}), ("Search", {"planner", "retriever"}),
          ("Compare", {"answerer", "critic", "finalize", "respond_direct"}), ("Reply", {"output_guard", "tts"})]
_ID = re.compile(r"\s*\[?(?:doc_id:\s*)?(?:hh23|amz20)-[0-9A-Za-z]+\]?")


def esc(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def money(v: Any) -> str:
    return "–" if v is None else f"${float(v):,.2f}"


def short(title: str, n: int = 60) -> str:
    t = re.split(r"\s[-–|,(]\s?|,\s", title or "")[0]
    return (t[: n - 1] + "…") if len(t) > n else t


def stars(r: float | None) -> str:
    if r is None:
        return ""
    full = int(round(r))
    return "★" * full + "☆" * (5 - full)


def bubble(role: str, inner: str, cls: str = "") -> str:
    av = "🛍" if role == "bot" else ""
    if role == "user":
        return f'<div class="sh-msg user"><div class="sh-bub">{inner}</div></div>'
    return f'<div class="sh-msg bot"><div class="sh-av">{av}</div><div class="sh-bub {cls}">{inner}</div></div>'


# ------------------------------------------------------------------ interim replies (what is said while waiting)
def interim(node: str, update: dict, state: dict) -> tuple[str | None, list[dict]]:
    """A short message for the shopper when a step has finished, and optional product previews."""
    intent = state.get("intent") or {}
    c = intent.get("constraints") or {}
    if node == "asr" and state.get("audio_in") and state.get("transcript"):
        return f"I heard: “{esc(state['transcript'])}”", []
    if node == "router" and intent.get("task") in ("product_search", "product_comparison", "product_question"):
        what = c.get("product_type") or intent.get("search_query") or "that"
        bits = [f"Looking for <b>{esc(what)}</b>"]
        if c.get("brand"):
            bits.append(f"from {esc(c['brand'])}")
        if c.get("max_price") is not None:
            bits.append(f"under {money(c['max_price'])}")
        if c.get("min_rating") is not None:
            bits.append(f"rated {c['min_rating']:g}★ or higher")
        prefs = [p for p in c.get("preferences") or [] if p]
        msg = " ".join(bits) + (f", ideally {esc(', '.join(prefs[:2]))}" if prefs else "") + "."
        return msg, []
    if node == "router" and intent.get("task") == "price_availability_check":
        name = (intent.get("named_products") or [intent.get("search_query") or "that"])[0]
        return f"Checking the latest price for <b>{esc(name)}</b>.", []
    if node == "planner" and (state.get("plan") or {}).get("use_web"):
        return "I'll also compare with live prices online.", []
    if node == "retriever":
        ev = update.get("evidence") or []
        if not ev:
            return "No exact match so far, so I'm checking what comes closest.", []
        live = [e for e in ev if (e.get("live") or {}).get("price") is not None]
        msg = f"Found <b>{len(ev)}</b> good match{'es' if len(ev) != 1 else ''}. Comparing ratings and prices"
        msg += f", with live prices from {len(live)} listing{'s' if len(live) != 1 else ''}…" if live else "…"
        return msg, ev[:3]
    if node == "critic" and (update.get("critique") or {}).get("verdict") == "revise":
        return "Double-checking one detail before I answer.", []
    return None, []


def thinking_html(done: list[str], running: str | None, notes: list[str], previews: list[dict], started: float) -> str:
    progress = max([DONE_AT.get(n, 0) for n in done] + [0.04])
    steps = []
    for label, nodes in PHASES:
        if running in nodes:
            steps.append(f'<span class="cur">● {label}</span>')
        elif nodes & set(done):
            steps.append(f'<span class="done">✓ {label}</span>')
        else:
            steps.append(f"<span>○ {label}</span>")
    now = NOW.get(running or "", "Working on it")
    prev = "".join(f'<div><img src="{esc(e.get("image") or "")}" alt=""><span>{esc(short(e["title"], 34))}<br>'
                   f'<b>{money(e.get("price"))}</b></span></div>' for e in previews if e.get("image"))
    note_html = "".join(f"<li>{n}</li>" for n in notes)
    return ('<div class="sh-msg bot"><div class="sh-av">🛍</div><div class="sh-think">'
            f'<div class="sh-now">{esc(now)}<span class="sh-dots"><span></span><span></span><span></span></span></div>'
            f'<div class="sh-bar"><i style="width:{progress * 100:.0f}%"></i></div>'
            f'<div class="sh-steps">{"".join(steps)}</div>'
            + (f'<ul class="sh-notes">{note_html}</ul>' if notes else "")
            + (f'<div class="sh-prev">{prev}</div>' if prev else "")
            + '<div class="sh-hint">Answers usually take 15–30 seconds. I will show what I find as I go.</div></div></div>')


# ------------------------------------------------------------------ final answer
def product_card(r: dict, rank: int, max_price: float | None) -> str:
    live = ""
    if r.get("live_price") is not None:
        out = r.get("live_availability") == "out_of_stock"
        live = (f'<div class="live{" out" if out else ""}">Today online {money(r["live_price"])}'
                f'{" · out of stock" if out else " · in stock" if r.get("live_availability") == "in_stock" else ""}</div>')
    tags = [f"<span>{esc(t.strip())}</span>" for t in (r.get("claims") or "").split(",")[:3] if t.strip()]
    if r.get("budget_note") or (max_price is not None and (r.get("price") or 0) > max_price):
        tags.insert(0, '<span class="warn">over your budget</span>')
    rating = (f'<div class="st"><b>{stars(r["rating"])}</b> {r["rating"]:.1f} · {r.get("rating_count") or 0:,} ratings</div>'
              if r.get("rating") is not None else "")
    img = f'<img src="{esc(r["image"])}" alt="">' if r.get("image") else "🧴"
    link = r.get("live_url") or r.get("catalog_url")
    why = _ID.sub("", r.get("why") or "")
    return (f'<div class="sh-card{" top" if rank == 1 else ""}">' + ('<div class="rib">Top pick</div>' if rank == 1 else "")
            + f'<div class="img">{img}</div><div class="nm" title="{esc(r["title"])}">{esc(r["title"])}</div>'
            f'<div class="pr">{money(r.get("price"))}<small>{PRICE_SNAPSHOT} catalog price</small></div>{live}{rating}'
            + (f'<div class="tags">{"".join(tags)}</div>' if tags else "")
            + f'<div class="why">{esc(why[:180])}</div>'
            + (f'<a href="{esc(link)}" target="_blank" rel="noopener">View product ↗</a>' if link else "") + "</div>")


def comparison_html(answer: dict, recs: list[dict]) -> str:
    """Side-by-side table (values copied from the catalog by code), the analysis, the recommendation and the web reviews."""
    table = answer.get("comparison_table") or {}
    if not table.get("rows"):
        return ""
    head = "".join(f"<th>{esc(c)}</th>" for c in [""] + table["columns"])
    body = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in table["rows"])
    points = "".join(f"<li>{esc(_ID.sub('', p))}</li>" for p in answer.get("comparison") or [])
    rec = answer.get("recommendation") or ""
    reviews = "".join(
        f'<div>“{esc(w["excerpt"][:180])}…” — <a href="{esc(w["url"])}" target="_blank" rel="noopener">{esc(w["source"])}</a>'
        f' <small>({esc(short(r["title"], 32))})</small></div>'
        for r in recs for w in r.get("web_reviews") or [])
    return ('<div class="sh-cmp"><h4>Side by side</h4>'
            f'<div class="tbl"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
            + (f"<ul>{points}</ul>" if points else "")
            + (f'<div class="rec">👉 {esc(_ID.sub("", rec))}</div>' if rec else "")
            + (f'<div class="rev"><b>What reviewers say online</b> (opinions from web pages, not catalog facts){reviews}</div>'
               if reviews else "")
            + "</div>")


def clean_note(text: str) -> str | None:
    """Notes a shopper can use; internal ones (doc ids, inferred brands, guard wording) are dropped."""
    t = _ID.sub("", text).strip()
    if not t or re.search(r"inferred from the (product )?title|doc_id|Not recommended:", t, re.I):
        return None
    return re.sub(r"https?://\S+", "", t).replace("( )", "").replace("()", "").strip(" .;:") + "."


def follow_ups(result: dict) -> list[str]:
    recs = (result.get("answer") or {}).get("recommendations") or []
    c = (result.get("intent") or {}).get("constraints") or {}
    out = []
    if recs:
        if len(recs) > 1 and not answer_has_comparison(result):
            out.append("Compare the top two")
        if len(recs) <= 3:
            out.append("Show me 6 options")
        out.append("Show me cheaper options")
        if recs[0].get("live_price") is None:
            out.append(f"What's the current price of the {short(recs[0]['title'], 40)}?")
    elif c.get("max_price") is not None:
        out.append(f"Try a budget of {money(c['max_price'] * 1.5)}")
    return out[:4]


def answer_has_comparison(result: dict) -> bool:
    return bool(((result.get("answer") or {}).get("comparison_table") or {}).get("rows"))


def render_turn(turn: dict, idx: int, latest: bool, autoplay: bool, busy: bool = False) -> None:
    result = turn["result"]
    said = result.get("transcript") or "(I didn't catch that)"
    st.markdown(bubble("user", esc(said)), unsafe_allow_html=True)
    answer = result.get("answer") or {}
    recs = answer.get("recommendations") or []
    spoken = result.get("spoken_summary") or result.get("final_text") or ""
    task = (result.get("intent") or {}).get("task")
    safe = task in ("unsafe", "out_of_scope") or result.get("input_guard_stop")
    if task in ("unsafe", "out_of_scope", "clarification_needed", "chitchat") or result.get("input_guard_stop"):
        spoken = result.get("final_text") or spoken      # fixed replies: show all of it (the spoken version is cut at 45 words)
    st.markdown(bubble("bot", esc(spoken), "safe" if safe else ""), unsafe_allow_html=True)
    audio = result.get("audio_out") or {}
    if audio.get("path") and Path(audio["path"]).exists():
        st.audio(audio["path"], autoplay=autoplay)
    if recs:
        max_price = ((result.get("intent") or {}).get("constraints") or {}).get("max_price")
        for start in range(0, len(recs), 3):      # three cards per row, as many rows as there are picks
            cols = st.columns(min(3, len(recs)), gap="medium")
            for j, r in enumerate(recs[start:start + 3]):
                cols[j].markdown(product_card(r, start + j + 1, max_price), unsafe_allow_html=True)
        cmp = comparison_html(answer, recs)
        if cmp:
            st.markdown(cmp, unsafe_allow_html=True)
    notes = [n for n in (clean_note(c) for c in answer.get("caveats") or []) if n]
    if notes:
        with st.expander("Good to know", expanded=False):
            st.markdown("\n".join(f"- {html.escape(n)}" for n in dict.fromkeys(notes)))
    if latest:
        sugg = follow_ups(result)
        if answer.get("follow_up_question"):
            st.markdown(f'<div class="sh-lab">{esc(answer["follow_up_question"])}</div>', unsafe_allow_html=True)
        if sugg:
            cols = st.columns(len(sugg))
            for i, s in enumerate(sugg):
                if cols[i].button(s, key=f"sug{idx}-{i}", width="stretch", disabled=busy):
                    st.session_state.pending_request = s
                    st.rerun()


# ------------------------------------------------------------------ page
def save_clip(clip: Any, settings: Any) -> str:
    """Write a recorded clip to the audio folder; every clip gets its own file, so users never share one."""
    settings.audio_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(getattr(clip, "name", "") or "rec.wav").suffix or ".wav"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir=settings.audio_dir) as f:
        f.write(clip.getvalue())
        return f.name


def composer(settings: Any, busy: bool) -> tuple[str | None, str | None]:
    """Voice first: the recorder is the main input, pinned to the bottom of the page. Typing is the alternative,
    one click away. Returns (typed text, saved audio path); at most one is set."""
    ss = st.session_state
    typed = audio = None
    with st.bottom:
        col_mic, col_type = st.columns([5, 1.4], vertical_alignment="center")
        with col_mic:
            # Our own big button (mic.py): tap to start and tap to send, or hold and release. Streamlit's recorder
            # was a small target on phones.
            clip = mic(key=live.mic_key(ss, "shop"), disabled=busy)
        with col_type:
            with st.popover("⌨️ Type instead", width="stretch", disabled=busy):
                with st.form("shop_type", clear_on_submit=True, border=False):
                    text = st.text_input("Type your question", placeholder="Ask about a product, a price, or a comparison…")
                    if st.form_submit_button("Send", type="primary", width="stretch") and text.strip():
                        typed = text.strip()
    if clip is not None and not busy and typed is None:
        audio = save_clip(clip, settings)
    return typed, audio


def render(settings: Any) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    ss = st.session_state
    turns = ss.turns
    busy = live.busy(ss)
    autoplay_turn = ss.get("autoplay_turn")
    ss.autoplay_turn = None
    typed, request_audio = composer(settings, busy)
    request_text = typed or ss.pop("pending_request", None)
    if request_text:
        request_audio = None
    if (request_text or request_audio) and not busy:
        live.start(ss, request_text, request_audio)
        st.rerun()                  # redraw at once with the inputs locked and the progress bubble showing

    if not turns and not busy:
        # One block, so that when a question is sent the progress bubble takes its place without leftovers.
        with st.container():
            st.markdown('<div class="sh-hero"><div class="logo">🎙</div><h1>Hi, I\'m ShopVoice</h1>'
                        '<p>Just ask out loud: tap the mic below and tell me what you need. I answer out loud too. '
                        'I compare 25,000 household products by price and rating, and can check live prices.</p>'
                        f'<div class="sh-cats">{"".join(f"<span>{c}</span>" for c in CATEGORIES)}</div></div>',
                        unsafe_allow_html=True)
            st.markdown('<div class="sh-lab" style="text-align:center">Or tap an example</div>', unsafe_allow_html=True)
            cols = st.columns(2)
            for i, ex in enumerate(WELCOME):
                if cols[i % 2].button(ex, key=f"w{i}", width="stretch"):
                    ss.pending_request = ex
                    st.rerun()

    for i, turn in enumerate(turns):
        render_turn(turn, i, latest=(i == len(turns) - 1), autoplay=(i == autoplay_turn), busy=busy)
    if ss.get("run_error") and not (turns and turns[-1]["result"].get("final_text") == live.FAILED_REPLY):
        st.markdown(bubble("bot", esc(live.FAILED_REPLY), "safe"), unsafe_allow_html=True)   # failed before any step
    if busy:
        live_panel()


def progress_html(snap: live.Snapshot) -> str:
    """The waiting bubble, rebuilt from everything the background run has recorded so far."""
    done = [n for n, _ in snap.events]
    notes: list[str] = []
    previews: list[dict] = []
    for (node, update), state in zip(snap.events, snap.states):
        msg, prev = interim(node, update, state)
        if msg and msg not in notes:
            notes.append(msg)
        if prev:
            previews = prev
    running = snap.running or (None if done else ("asr" if snap.audio else "input_guard"))
    return thinking_html(done, running, notes or ["Got it, one moment."], previews, snap.started)


@st.fragment(run_every=live.POLL_SECONDS)
def live_panel() -> None:
    """Redrawn twice a second while a request runs; when it ends, the page reruns and shows the answer."""
    if live.collect(st.session_state):
        st.rerun()
    run = st.session_state.get("live")
    if run is None:
        return
    snap = run.snapshot()
    st.markdown(bubble("user", esc(snap.text) if snap.text else "🎙 Voice message"), unsafe_allow_html=True)
    st.markdown(progress_html(snap), unsafe_allow_html=True)
