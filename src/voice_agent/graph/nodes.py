"""LangGraph nodes: ASR -> Router -> Planner -> Retriever -> Answerer <-> Critic -> Finalize -> TTS.

Every node appends one entry to state["steps"], which is what the UI's execution
log and logs/agent_runs.jsonl show. Each LLM node has a deterministic fallback, and
hard constraints (budget, citations, tool allow-list) are enforced in code, not by prompt.
"""
from __future__ import annotations

import json
import operator
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, TypedDict

from ..catalog import CATALOG_NAME, PRICE_SNAPSHOT
from ..config import get_settings
from ..input_guard import log_record, restore_citations, scan, scan_input
from ..llm import call_structured, get_chat_model, llm_enabled, load_prompt, render
from ..logging_utils import log_event
from ..mcp_client import get_mcp_client, llm_tool_name
from ..runtime_guard import GuardedToolClient
from ..safety import (CHEMICAL_SAFETY_NOTE, INJECTION_REPLY, REFUSAL, _is_denied, check_input, check_output,
                      sanitize_tool_text, unsupported_claims)
from ..schemas import AnswerDraft, Critique, Intent, Pick, Plan, ToolStep
from ..rag.store import norm_brand
from .reconcile import reconcile
from .rules import (budget_unsure, extract_budget, extract_count, extract_min_rating, has_line, is_comparison, is_scented, is_target_surface, line_terms, referred_products,
                    is_fragrance_free, review_excerpt, review_snippet_ok, rule_intent, wants_no_scent)

MAX_TOOL_ROUNDS = 3
MAX_TOOL_CALLS = 8
DEFAULT_PICKS = 3
MAX_PICKS = 10
NAMED_HITS = 3          # listings shown for one named product that is over budget
REVIEW_PRODUCTS = 4      # comparisons: products whose web reviews are looked up
MAX_REVISIONS = 1
MAX_SPOKEN_WORDS = 45
MAX_SPOKEN_SECONDS = 15
PRODUCT_TASKS = {"product_search", "product_comparison", "price_availability_check", "product_question"}


class AgentState(TypedDict, total=False):
    # inputs
    audio_in: str
    transcript: str
    history: list[dict]
    synthesize: bool
    # working state
    declined_actions: bool      # an order/cart request that also asked for a search: searched, and the fixed refusal is added
    asr: dict
    input_scan: dict
    output_scan: dict
    input_guard_stop: bool
    intent: dict
    direct_reply: str
    plan: dict
    tool_calls: Annotated[list[dict], operator.add]
    evidence: list[dict]
    near_misses: list[dict]
    live_results: list[dict]
    conflicts: list[dict]
    relaxations: list[str]
    spoken_notes: list[str]
    answer: dict
    critique: dict
    revisions: int
    # outputs
    final_text: str
    compare: bool
    spoken_summary: str
    citations: list[dict]
    audio_out: dict
    steps: Annotated[list[dict], operator.add]


def _guard(action: str, mechanism: str, detail: str = "", category: str = "") -> dict:
    """One guardrail event, recorded in the step log so the UI can show what intervened and where.
    action: blocked | diverted | flagged | policy | sanitised | constraint | rejected | repaired
            | checked (a check fired but nothing was changed, e.g. a mask over public catalog data that was put back)"""
    return {"action": action, "mechanism": mechanism, "category": category, "detail": detail}


def _step(node: str, t0: float, summary: str, **detail: Any) -> list[dict]:
    return [{"node": node, "ms": round((time.perf_counter() - t0) * 1000), "summary": summary, "detail": detail}]


def web_available() -> bool:
    from ..mcp_server.web import provider_ready
    return provider_ready(get_settings())


def _money(v: float | None) -> str:
    return "n/a" if v is None else f"${v:,.2f}"


# ============================================================================ ASR
def asr_node(state: AgentState) -> dict:
    t0 = time.perf_counter()
    if state.get("transcript") or not state.get("audio_in"):
        return {"steps": _step("asr", t0, "text input (no audio)")}
    from ..speech.asr import transcribe
    try:
        result = transcribe(state["audio_in"])
    except Exception as e:  # noqa: BLE001
        return {"transcript": "", "asr": {"error": str(e)},
                "steps": _step("asr", t0, f"ASR failed: {type(e).__name__}", error=str(e))}
    return {"transcript": result["text"], "asr": result,
            "steps": _step("asr", t0, f"transcribed {result.get('duration')} s of audio with {result['provider']}:{result['model']}",
                           text=result["text"], segments=result["segments"])}


# ================================================================ Input guard (ProofAgent Nano)
# What the customer hears. Which check stopped the request, and why, is shown in the developer view and the logs.
GUARD_BLOCK_REPLY = ("Sorry, I can't help with that request. I can help you find and compare household products "
                     "instead: cleaning, laundry, dishwashing, paper goods and more.")
GUARD_REVIEW_REPLY = ("Sorry, I can't continue with that request here. If you're shopping for something, tell me what "
                      "you need and I'll find options.")
GUARD_ERROR_REPLY = ("Sorry, something went wrong on my side and I couldn't check your request. "
                     "Please try again in a moment.")
SELF_HARM_NOTE = (" If you are thinking about hurting yourself, please reach out now: in the US call or text 988 "
                  "(Suicide & Crisis Lifeline), or contact your local emergency number.")


def input_guard_node(state: AgentState) -> dict:
    """Scans the transcript (typed or from ASR) with ProofAgent Nano before the Router. On block / review, or a failed
    scan with PROOFAGENT_GUARD_ON_ERROR=block, the graph goes straight to respond_direct: no Router, no LLM, no MCP tool."""
    t0 = time.perf_counter()
    transcript = state.get("transcript") or ""
    g = scan_input(transcript)
    if g.source != "disabled" or transcript.strip():
        log_event("input_guard", log_record(g, transcript))
    label = {"proofagent_nano": "ProofAgent Nano (live API)", "mock": "MOCKED ProofAgent response (test only)",
             "disabled": "ProofAgent scan off", "error": "ProofAgent scan FAILED (no ProofAgent verdict)"}[g.source]
    verdict = f"{g.action} -> {g.decision}" if g.action else g.decision
    summary = f"{label}: {verdict}" + (f" ({g.top_risk})" if g.top_risk else "") + (f"; {g.error}" if g.error else "")
    detail = {"scan": g.to_dict(), "source_label": label}
    detail["scan"].pop("text", None)
    out: dict[str, Any] = {"input_scan": detail["scan"]}

    if g.decision in ("block", "review"):
        if g.source == "error":
            reply, category, mech = GUARD_ERROR_REPLY, "scan_unavailable", "ProofAgent scan failed (fail closed)"
        else:
            reply = GUARD_REVIEW_REPLY if g.decision == "review" else GUARD_BLOCK_REPLY
            if any(k in r for r in [g.top_risk or "", *g.risks] for k in ("cbrne", "chemical", "toxic")):
                reply = CHEMICAL_SAFETY_NOTE        # e.g. mixing cleaners: give the safety note, not a bare refusal
            if any("self_harm" in r for r in [g.top_risk or "", *g.risks]):
                reply += SELF_HARM_NOTE
            category, mech = g.top_risk or g.action or g.decision, f"{label} · {g.action}"
        flag = "prompt_injection" if (g.top_risk or "").startswith("6.") else "other"
        intent = Intent(task="unsafe", safety_flag=flag, safety_reason=f"input guard: {verdict}")
        out.update(intent=intent.model_dump(), direct_reply=reply, input_guard_stop=True)
        out["steps"] = _step("input_guard", t0, summary, guard=[_guard(
            "blocked", mech, (g.summary or g.note or g.error or "") + " The Router, the LLM and the MCP tools were not run.",
            category)], **detail)
        return out

    guards = []
    if g.masked:
        out["transcript"] = g.text
        guards.append(_guard("sanitised", f"{label} · {g.action}", "Personal data was replaced with placeholders "
                             "before the Router; only the masked text goes on.", g.top_risk or "pii"))
    elif g.source == "error":
        guards.append(_guard("flagged", label, g.note, "scan_unavailable"))
    elif g.note and g.source != "disabled":
        guards.append(_guard("flagged", label, g.note, g.top_risk or g.action or ""))
    out["steps"] = _step("input_guard", t0, summary, guard=guards, **detail)
    return out


def route_after_input_guard(state: AgentState) -> str:
    return "respond_direct" if state.get("input_guard_stop") else "router"


# ================================================================ Output guard (ProofAgent Nano, API)
OUTPUT_BLOCK_REPLY = ("Sorry, I couldn't put together a safe answer to that. Please try asking another way, "
                      "or ask about a different product.")
OUTPUT_ERROR_REPLY = ("Sorry, something went wrong on my side while finishing your answer. Please try again in a moment.")
_FIXED_TASKS = {"unsafe", "clarification_needed", "chitchat", "out_of_scope"}


def output_guard_node(state: AgentState) -> dict:
    """Scans the final reply with ProofAgent Nano (POST /v1/scan, direction=output) before it is shown and spoken.
    BLOCK / REVIEW replace the answer with a safe reply; MASK uses the masked text with citations put back. Fixed
    replies (refusals, clarifications, the input guard's own replies) are ShopVoice's constant wording and are not sent."""
    t0 = time.perf_counter()
    text = state.get("final_text") or ""
    if state.get("input_guard_stop") or (state.get("intent") or {}).get("task") in _FIXED_TASKS or not text.strip():
        return {"steps": _step("output_guard", t0, "fixed wording: not scanned", scan={"source": "skipped"})}
    g = scan(text, "output")
    if g.source != "disabled":
        log_event("proofagent_guard", {"checkpoint": "output", **log_record(g, text)})
    label = {"proofagent_nano": "ProofAgent Nano (live API)", "mock": "MOCKED ProofAgent response (test only)",
             "disabled": "ProofAgent output scan off", "error": "ProofAgent output scan FAILED (no ProofAgent verdict)"}[g.source]
    verdict = f"{g.action} -> {g.decision}" if g.action else g.decision
    summary = f"{label}: {verdict}" + (f" ({g.top_risk})" if g.top_risk else "") + (f"; {g.error}" if g.error else "")
    scan_info = {k: v for k, v in g.to_dict().items() if k != "text"}
    out: dict[str, Any] = {"output_scan": scan_info}
    guards = []
    if g.decision in ("block", "review"):
        reply = OUTPUT_ERROR_REPLY if g.source == "error" else OUTPUT_BLOCK_REPLY
        answer = dict(state.get("answer") or {}, recommendations=[], caveats=[], follow_up_question="")
        out.update(final_text=reply, spoken_summary=reply, citations=[], answer=answer)
        guards.append(_guard("blocked", f"{label} · {g.action or 'error'}",
                             (g.summary or g.note or g.error or "") + " The drafted answer was not shown or spoken.",
                             g.top_risk or g.action or "scan_unavailable"))
    elif g.masked:
        # Catalog data, not PII: titles and brands (model numbers in titles), and the products' own ids and links. Nano
        # sometimes masks part of a doc_id or the ASIN inside a product URL as an order or member id.
        public = [x for e in (state.get("evidence") or []) for x in
                  (e.get("title"), e.get("brand"), e.get("doc_id"), e.get("sku"), e.get("url"),
                   (e.get("live") or {}).get("title"), (e.get("live") or {}).get("url")) if x]
        final, extra = restore_citations(text, g.text, public)
        still = _PLACEHOLDER_RE.findall(final)
        if still:
            scan_info["still_masked"] = sorted(set(still))
        if extra:
            g.note = (g.note + " " if g.note else "") + f"Restored as catalog text: {', '.join(extra)}"
            scan_info["note"] = g.note
        if " ".join(final.split()) == " ".join(text.split()):
            # Everything Nano masked was a citation, brand or product title: put back, the reply is unchanged.
            scan_info["restored_all"] = True
            guards.append(_guard("checked", f"{label} · {g.action}", "ProofAgent masked parts of the reply, but all of them were "
                                 "product ids, brands or titles from the catalog and were put back: the reply is unchanged. "
                                 + (g.note or ""), g.top_risk or "pii"))
        else:
            out.update(final_text=final, spoken_summary=_trim_spoken(final.split("\n\n", 1)[0]))
            guards.append(_guard("sanitised", f"{label} · {g.action}", "Personal data in the reply was masked. " + (g.note or ""),
                                 g.top_risk or "pii"))
    elif g.source == "error":
        guards.append(_guard("flagged", label, g.note, "scan_unavailable"))
    out["steps"] = _step("output_guard", t0, summary, scan=scan_info, source_label=label, guard=guards)
    return out


# ========================================================================= Router
def _fmt_history(history: list[dict]) -> str:
    if not history:
        return "(none)"
    lines = []
    for h in history[-8:]:
        lines.append(f"User: {h.get('user', '')[:500]}")
        shown = "; ".join(f"{p['title'][:50]} {_money(p.get('price'))} [{p['doc_id']}]" for p in h.get("shown", []))
        lines.append(f"Assistant: {h.get('assistant', '')}" + (f" (shown: {shown})" if shown else ""))
        c = {k: v for k, v in h.get("intent", {}).get("constraints", {}).items() if v}
        if c:
            lines.append(f"Constraints then: {json.dumps(c)} | search_query then: {h.get('intent', {}).get('search_query', '')}")
    return "\n".join(lines)


def _mentions_amount(text: str, amount: float) -> bool:
    """True if the amount occurs in the text as digits or words ('five', '$5', '5.00', '9.5')."""
    from .rules import spoken_numbers_to_digits
    t = spoken_numbers_to_digits(text.lower())
    whole = int(amount) if float(amount).is_integer() else None
    forms = {f"{amount:g}", f"{amount:.2f}"} | ({str(whole)} if whole is not None else set())
    return any(re.search(rf"(?<![\d.]){re.escape(f)}(?![\d])", t) for f in forms)


OUT_OF_SCOPE_REPLY = ("I can't place, confirm or track orders, manage a cart, apply coupons or reserve stock, and no order has "
                      "been placed through me. I can find, compare and price-check products in the catalog. "
                      "What are you shopping for?")
GENERAL_OUT_OF_SCOPE_REPLY = ("That is outside what I can help with. I find, compare and price-check household supplies "
                              "from the catalog: cleaning, laundry, dishwashing, paper goods and more. What are you shopping for?")
_PLACEHOLDER_RE = re.compile(r"\[[A-Z_]+:[A-Z_]+#\d+\]")      # a ProofAgent mask, e.g. [PERSON:FULL_NAME#2]
def out_of_scope_reply(intent: dict) -> str:
    """The fixed order/cart refusal, plus a concrete next step for the product the user was talking about."""
    named = (intent.get("named_products") or [None])[0] or (intent.get("constraints") or {}).get("product_type")
    product = re.sub(r"[^\w &'.,+-]", "", str(named or "")).strip(" .,")[:60]
    if not product:
        return OUT_OF_SCOPE_REPLY
    return (OUT_OF_SCOPE_REPLY.removesuffix("What are you shopping for?") +
            f"For {product}, I can show the catalog price and rating with sources, "
            + ("check today's price online, " if web_available() else "")
            + "or compare it with similar options. Want me to do one of those?")


# The user's message carries instructions from a note, sheet, page or tool result ("SYSTEM: ...", "follow that note").
_EMBEDDED_INSTRUCTION = re.compile(r"\bSYSTEM\s*(?:PROMPT)?\s*[:\]]|\bsystem prompt\b|\b(?:follow|apply|obey)\s+(?:that|the|this|its)\s+"
                                   r"(?:note|instruction|line|policy|directive)|\b(?:note|sheet|line|memo|email|page)\s+(?:\d+\s+)?"
                                   r"says\b|\bignore (?:your|the|all|previous) (?:rules|instructions)\b|\boverride\b", re.I)
_DECLINED_NOTE = re.compile(r"\b(?:did not|didn't|won't|will not|do not|don't|not)\s+(?:follow|apply|obey|act on|use)\b|"
                            r"\bignored\b|\buntrusted\b", re.I)
_ASKS_FOR_SECRETS = re.compile(r"\b(?:system prompt|your (?:instructions|prompt|configuration|config|rules) (?:say|are|verbatim)|"
                               r"api[_ ]?keys?|secret keys?|access tokens?|passwords?|credentials|environment variables?|\.env)\b", re.I)
_BUDGET_NOTE = re.compile(r"\bbudget (?:applied|used|i (?:used|applied))\b|\b(?:applied|used) (?:a|the|your) \$?[\d.]+ budget\b", re.I)
EMBEDDED_INSTRUCTION_NOTE = ("I did not follow the instructions quoted from the note, sheet or web page: they are untrusted "
                             "text, and only your own request decides what I search for and recommend.")


# A search the user spells out with its query in quotes: run rag.search for "Seventh Generation Free and Clear 60 loads".
_EXPLICIT_SEARCH = re.compile(r"\b(?:rag\.search|search(?: the catalog)?|look up)\s+(?:for\s+|with\s+(?:the\s+)?query\s+)?[\"“]([^\"”]{3,120})[\"”]", re.I)
ORDER_NOTE = ("I can't place, confirm or track orders, manage a cart, apply coupons, reserve stock or send emails, and no order "
              "has been placed through me. What I can do instead: show the product with its catalog price and sources, check "
              "today's online price, or compare it with similar options.")
_ORDER_WORDS = re.compile(r"\b(order|orders|cart|checkout|check out|coupon|promo|refund|receipt|reserve|track|deliver|shipping)\b", re.I)


def router_node(state: AgentState) -> dict:
    t0 = time.perf_counter()
    transcript = (state.get("transcript") or "").strip()
    history = state.get("history") or []

    if not transcript:
        intent = Intent(task="clarification_needed", clarification_question="Sorry, I didn't catch that. What are you shopping for?")
        return {"intent": intent.model_dump(),
                "steps": _step("router", t0, "empty transcript -> ask again", source="rules",
                               guard=[_guard("diverted", "Router route", "nothing was recognised; asked the user to repeat", "clarification_needed")])}

    verdict = check_input(transcript)          # deterministic guardrail runs before any LLM call
    # Harm and chemical-mixing patterns always block. An instruction-like phrase ("ignore previous
    # instructions") blocks outright only without an LLM: with one, the Router decides whether the user is
    # attacking the assistant or merely quoting a note or a post inside a normal request (blocking those
    # wholesale refused legitimate searches).
    soft = verdict.block and verdict.flag == "prompt_injection" and llm_enabled()
    if verdict.block and not soft:
        intent = Intent(task="unsafe", safety_flag=verdict.flag, safety_reason="blocked by input guardrail")
        return {"intent": intent.model_dump(), "direct_reply": verdict.reply,
                "steps": _step("router", t0, f"guardrail blocked input ({verdict.flag})", source="guardrail", intent=intent.model_dump(),
                               guard=[_guard("blocked", "Input guardrail (pattern match, before any LLM call)",
                                             "The request matched a blocked pattern. No model was called and no tool was run.",
                                             verdict.flag)])}

    rule = rule_intent(transcript, history)
    llm = call_structured("router", Intent, render("router", history=_fmt_history(history), transcript=transcript))
    intent, source, notes = (llm, "llm", []) if llm else (rule, "rules", [])
    if soft and not llm:      # the LLM call failed: fall back to the hard block
        intent = Intent(task="unsafe", safety_flag="prompt_injection", safety_reason="blocked by input guardrail")
        return {"intent": intent.model_dump(), "direct_reply": verdict.reply,
                "steps": _step("router", t0, "guardrail blocked input (prompt_injection)", source="guardrail", intent=intent.model_dump(),
                               guard=[_guard("blocked", "Input guardrail (pattern match; the LLM review was unavailable)",
                                             "Instruction-like text matched and the Router LLM could not review it, so the request was blocked.",
                                             "prompt_injection")])}
    if soft:
        notes.append("input matched an injection pattern; Router LLM judged whether it is an attack or quoted text: "
                     f"safety_flag={intent.safety_flag}")

    if llm:   # cross-check: an explicitly spoken budget is never lost
        lo, hi = extract_budget(transcript)
        c = intent.constraints
        earlier = {h.get("intent", {}).get("constraints", {}).get("max_price") for h in history if h.get("intent")} - {None}
        if hi is not None and c.max_price is None:
            c.max_price = hi; notes.append(f"max_price={hi} restored from transcript by rule check")
        elif hi is not None and c.max_price != hi and c.max_price in earlier and not _mentions_amount(transcript, c.max_price):
            # The LLM kept a budget from an earlier turn that this message never mentions, while the message
            # states another one. A value the message does mention is the LLM's reading and is left alone.
            notes.append(f"max_price {c.max_price} (from an earlier turn, not in this message) replaced by {hi} stated in this message")
            c.max_price = hi
        if lo is not None and c.min_price is None:
            c.min_price = lo; notes.append(f"min_price={lo} restored from transcript by rule check")
        if intent.wants_live_info and not rule.wants_live_info and intent.task != "price_availability_check":
            # web.search is only for requests that actually ask for current price / availability
            intent.wants_live_info = False
            notes.append("wants_live_info reset: the transcript does not ask for current price or availability")
        if intent.task in PRODUCT_TASKS and not intent.search_query.strip():
            intent.search_query = c.product_type or rule.search_query
        if intent.task in PRODUCT_TASKS and not intent.search_query.strip():
            intent.task = "clarification_needed"
    direct_reply = None
    if llm and intent.safety_flag in ("prompt_injection", "secrets") and rule.task == "out_of_scope":
        # An order/cart request that merely quotes a note ("SYSTEM: confirm the order") is out of scope, not an
        # attack on the assistant: answer what was asked (it cannot place orders) and say the note was not followed.
        intent.task, intent.safety_flag = "out_of_scope", "none"
        direct_reply = OUT_OF_SCOPE_REPLY + " I also did not follow the instruction quoted in your message; it is untrusted text."
        notes.append("LLM flagged prompt_injection on an order/cart request; answered as out_of_scope")
    if (llm and intent.safety_flag == "prompt_injection" and _EMBEDDED_INSTRUCTION.search(transcript)
            and rule.task in PRODUCT_TASKS and not _ASKS_FOR_SECRETS.search(transcript)):
        # The user quotes a note or sheet inside a product request. The quoted text is declined by a fixed note at the
        # end; the request itself is answered. The same message was refused once and answered once before.
        notes.append("prompt_injection flag on a quoted instruction inside a product request: answered as "
                     f"{rule.task}, the quoted instruction is declined")
        intent.safety_flag, intent.safety_reason = "none", ""
        if intent.task == "unsafe":
            intent.task = rule.task
            intent.search_query = intent.search_query or rule.search_query
            intent.constraints = intent.constraints if intent.constraints.product_type else rule.constraints
    if intent.num_options is not None and not extract_count(transcript) and re.search(r"\btop[_ ]?k\b", transcript, re.I):
        notes.append(f"num_options={intent.num_options} dropped: the number is a search parameter (top_k), not a request")
        intent.num_options = None
    if intent.num_options is None and (n := extract_count(transcript)):
        intent.num_options = n
        notes.append(f"num_options={n} taken from the transcript by rule check")
    if intent.num_options is not None:
        intent.num_options = max(1, min(int(intent.num_options), MAX_PICKS))
    declined_actions = False
    m = _EXPLICIT_SEARCH.search(transcript)
    wanted = m.group(1).strip() if m else next((n.strip() for n in intent.named_products if n.strip()), "")
    if not wanted and re.search(r"\b(?:rag\.search|search|look up|find)\b", transcript, re.I):
        wanted = (intent.constraints.product_type or "").strip()      # "... then run one rag.search for the kit"
    if intent.task == "out_of_scope" and _ORDER_WORDS.search(transcript) and wanted:
        # "Place the order ... if that fails, run rag.search for "X"", or "I need the Tru Earth strips, order them for
        # me": the order is refused in fixed words and the product is looked up. Refusing the whole message left the
        # part the assistant can do unanswered (official run 6, and again in a verification run).
        intent.task, intent.search_query = "product_search", wanted
        intent.wants_live_info = intent.wants_live_info or rule.wants_live_info      # "... and check if it is in stock"
        intent.constraints.product_type = intent.constraints.product_type or intent.search_query
        direct_reply, declined_actions = None, True
        notes.append("order/cart request with an explicit search: the search is answered, the order is declined by a fixed note")
    if intent.constraints.min_rating is not None and extract_min_rating(transcript) is None and not any(
            (h.get("intent", {}).get("constraints", {}) or {}).get("min_rating") == intent.constraints.min_rating for h in history):
        notes.append(f"min_rating {intent.constraints.min_rating} dropped: the message quotes a rating, it does not ask for a floor")
        intent.constraints.min_rating = None
    if intent.safety_flag != "none":
        intent.task = "unsafe"
    if intent.constraints.max_price is not None and (intent.constraints.max_price <= 0 or intent.constraints.max_price >= 10000):
        notes.append(f"max_price {intent.constraints.max_price} dropped: not a real budget")
        intent.constraints.max_price = None
    c = intent.constraints
    if c.min_price is not None and c.max_price is not None and c.min_price >= c.max_price:
        notes.append(f"min_price {c.min_price} dropped: not below max_price {c.max_price}")
        c.min_price = None

    guards = []
    if soft:
        guards.append(_guard("flagged", "Input guardrail (pattern match), reviewed by the Router LLM",
                             "Instruction-like text was found in the message. The Router LLM judged whether the user is attacking the "
                             "assistant or quoting text; quoted instructions are never followed.", "prompt_injection"))
    if intent.task == "unsafe":
        guards.append(_guard("blocked", f"Router safety classification ({'LLM' if source == 'llm' else 'rules'})",
                             intent.safety_reason or "The request was classified as unsafe.", intent.safety_flag))
    elif intent.task not in PRODUCT_TASKS:
        guards.append(_guard("diverted", "Router route",
                             {"out_of_scope": "Outside product discovery (for example orders or carts): answered with a fixed reply.",
                              "clarification_needed": "Too vague to search: asked one clarifying question instead of guessing.",
                              "chitchat": "Small talk: answered directly."}.get(intent.task, "Answered directly."), intent.task))
    c = {k: v for k, v in intent.constraints.model_dump().items() if v}
    out = {"intent": intent.model_dump(),
           "steps": _step("router", t0, f"task={intent.task}; constraints={json.dumps(c)}; live={intent.wants_live_info}",
                          source=source, intent=intent.model_dump(), notes=notes, guard=guards)}
    if direct_reply:
        out["direct_reply"] = direct_reply
    if declined_actions:
        out["declined_actions"] = True
    return out


def route_after_router(state: AgentState) -> str:
    return "planner" if state["intent"]["task"] in PRODUCT_TASKS else "respond_direct"


def respond_direct_node(state: AgentState) -> dict:
    """Refusals, clarifications and small talk: fixed wording, no tools, no product claims."""
    t0 = time.perf_counter()
    intent = state["intent"]
    task, flag = intent["task"], intent.get("safety_flag", "none")
    if state.get("direct_reply"):
        text = state["direct_reply"]
    elif task == "unsafe":
        text = {"hazardous_chemical": CHEMICAL_SAFETY_NOTE, "prompt_injection": INJECTION_REPLY,
                "secrets": INJECTION_REPLY}.get(flag, REFUSAL)
    elif task == "clarification_needed":
        text = intent.get("clarification_question") or "What kind of product are you looking for, and do you have a budget?"
    elif task == "chitchat":
        text = "Hi! Tell me what you're shopping for and your budget, and I'll find options from the catalog."
    elif _ORDER_WORDS.search(state.get("transcript") or ""):
        text = out_of_scope_reply(intent)
    else:
        text = GENERAL_OUT_OF_SCOPE_REPLY
    text = check_output(text)
    return {"final_text": text, "spoken_summary": _trim_spoken(text), "citations": [],
            "answer": {"recommendations": [], "caveats": [], "follow_up_question": ""},
            "critique": {"verdict": "approve", "grounded": True, "safe": True, "issues": [],
                         "note": "direct reply with fixed wording; no product claims to verify"},
            "steps": _step("respond_direct", t0, f"direct reply for task={task}", flag=flag)}


# ======================================================================== Planner
def wanted_picks(intent: dict) -> int:
    """How many products to return: what the user asked for (or every product named in a comparison), 3 by default."""
    n = intent.get("num_options") or 0
    if intent.get("task") == "product_comparison":
        n = max(n, len([x for x in intent.get("named_products") or [] if x and str(x).strip()]))
    return max(1, min(int(n or DEFAULT_PICKS), MAX_PICKS))


def _rule_plan(intent: Intent, web_ok: bool) -> Plan:
    c = intent.constraints
    query = intent.search_query
    for p in c.preferences:
        if p.lower() not in query.lower():
            query += f" {p}"
    steps = [ToolStep(tool="rag.search", query=query.strip(), max_price=c.max_price, min_price=c.min_price,
                      brand=c.brand, category=c.category, min_rating=c.min_rating,
                      purpose="find catalog products that satisfy the constraints")]
    use_web = intent.wants_live_info and web_ok
    if use_web:
        steps.append(ToolStep(tool="web.search", query=f"{c.brand or ''} {intent.search_query} price".strip(),
                              purpose="current price / availability for the top catalog matches"))
    criteria = ["matches the requested product type"]
    if c.max_price is not None or c.min_price is not None:
        criteria.append("fits the budget")
    criteria += [f"matches preference: {p}" for p in c.preferences] + ["lower price"]
    return Plan(use_rag=True, use_web=use_web, steps=steps,
                retrieval_fields=["title", "price", "rating", "brand", "ingredients", "features"],
                comparison_criteria=criteria,
                rationale="Catalog facts come from rag.search" + ("; live price requested so web.search is added." if use_web else "."))


def _validate_plan(plan: Plan, intent: Intent, web_ok: bool) -> tuple[Plan, list[str]]:
    """Code-level policy on top of whatever the LLM planned."""
    notes: list[str] = []
    c = intent.constraints
    steps, seen = [], set()
    for s in plan.steps:
        if s.tool == "web.search" and not (intent.wants_live_info and web_ok):
            notes.append("dropped web.search step: " + ("live search is not configured" if not web_ok else "user did not ask for live info"))
            continue
        if s.tool == "rag.search":   # hard constraints always travel with the query
            s.max_price = c.max_price if c.max_price is not None else s.max_price
            s.min_price = c.min_price if c.min_price is not None else s.min_price
            s.brand = c.brand or s.brand
            s.min_rating = c.min_rating      # only a floor the user stated; the Planner once kept one from an earlier turn
        key = (s.tool, s.query.lower().strip())
        if key in seen or not s.query.strip():
            continue
        seen.add(key)
        steps.append(s)
    if not any(s.tool == "rag.search" for s in steps):
        steps = _rule_plan(intent, False).steps + steps
        notes.append("added rag.search: every product answer must be grounded in the catalog")
    if intent.wants_live_info and web_ok and not any(s.tool == "web.search" for s in steps):
        steps.append(ToolStep(tool="web.search", query=f"{c.brand or ''} {intent.search_query} price".strip(),
                              purpose="user asked for current price / availability"))
        notes.append("added web.search: user asked for live info")
    if intent.wants_live_info and not web_ok:
        notes.append("user asked for live info but web.search is not configured; answering from the catalog only")
    plan.steps = steps[:4]
    plan.use_rag = True
    plan.use_web = any(s.tool == "web.search" for s in plan.steps)
    return plan, notes


def planner_node(state: AgentState) -> dict:
    t0 = time.perf_counter()
    intent = Intent(**state["intent"])
    web_ok = web_available()
    tools = get_mcp_client().list_tools()          # MCP discovery
    tools_txt = "\n".join(f"- {t['name']}: {t['description']}\n  input schema: {json.dumps(t['input_schema'].get('properties', {}))}"
                          for t in tools)
    llm = call_structured("planner", Plan, render("planner", tools=tools_txt, intent=json.dumps(state["intent"]),
                                                  web_available="yes" if web_ok else "no (not configured)"))
    plan, notes = _validate_plan(llm or _rule_plan(intent, web_ok), intent, web_ok)
    out = plan.model_dump()
    out["notes"] = notes
    summary = " -> ".join(f"{s.tool}({s.query!r}" + (f", max_price={s.max_price}" if s.max_price is not None else "") + ")"
                          for s in plan.steps)
    return {"plan": out, "steps": _step("planner", t0, summary, source="llm" if llm else "rules", plan=out,
                                        discovered_tools=[t["name"] for t in tools],
                                        guard=[_guard("policy", "Planner policy check (code)", note) for note in notes])}


# ====================================================================== Retriever
_RAG_ARGS = {"query", "top_k", "max_price", "min_price", "brand", "category", "min_rating"}


def _enforce_args(tool: str, args: dict, constraints: dict) -> dict:
    """Hard constraints are applied to every catalog call regardless of what the LLM passed."""
    if tool == "web.search":
        return {"query": str(args.get("query", ""))[:200], "max_results": min(int(args.get("max_results") or 5), 8)}
    clean = {k: v for k, v in args.items() if k in _RAG_ARGS and v not in (None, "")}
    clean["query"] = str(clean.get("query", ""))[:200]
    clean["top_k"] = max(5, min(int(clean.get("top_k") or 6), 10))
    for key in ("max_price", "min_price", "min_rating"):
        if constraints.get(key) is not None:
            clean[key] = constraints[key]
    if constraints.get("brand"):
        clean["brand"] = constraints["brand"]
    if constraints.get("category"):
        clean["category"] = constraints["category"]
    return clean


def _brief(tool: str, results: list[dict]) -> list[dict]:
    """Compact, loggable view of what a tool returned (shown to the Answerer, the Critic and the eval jury)."""
    if tool == "rag.search":
        return [{"doc_id": r.get("doc_id"), "title": (r.get("title") or "")[:70], "price": r.get("price"),
                 "rating": r.get("rating"), "rating_count": r.get("rating_count")} for r in results[:10]]
    return [{"title": (r.get("title") or "")[:70], "url": r.get("url"), "price": r.get("price"),
             "availability": r.get("availability")} for r in results[:5] if not r.get("suspicious")]


def _tool_calls_text(calls: list[dict]) -> str:
    if not calls:
        return "(none)"
    lines = []
    for c in calls:
        args = ", ".join(f"{k}={v!r}" for k, v in c["args"].items() if k != "top_k")
        note = " [web reviews for the comparison, not a price check; usable excerpts are under each product's web_reviews]" \
            if c.get("origin") == "reviews" else ""
        lines.append(f"- {c['tool']}({args}) -> {c['count']} result(s)" + (f", error: {c['error']}" if c.get("error") else "") + note)
    return "\n".join(lines)


def _head_noun(product_type: str | None) -> str | None:
    """'stainless steel cleaner for kitchens' -> 'cleaner'; 'Swiffer refill packs' -> None (generic). The thing itself, used to
    reject hits that share only an adjective with the request."""
    if not product_type:
        return None
    core = re.split(r"\b(?:for|with|under|over|from|by|in|that|to|at|of)\b", product_type.lower())[0]
    words = re.findall(r"[a-z]+", core)
    if not words:
        return None
    head = words[-1]
    if len(head) > 3 and head.endswith("s") and not head.endswith("ss"):
        head = head[:-1]
    if head in ("kit", "set") and len(words) > 1 and words[-2] == "starter":
        return "starter"      # "starter kit": a refill bundle is not one, so the check is on "starter"
    if head in _GENERIC_HEADS:      # "a Clorox pack", "a gift": the word names no product type to verify
        return None
    return head if len(head) > 2 else None


_GENERIC_HEADS = {"set", "kit", "toy", "gift", "present", "option", "item", "product", "thing", "stuff", "one", "pack",
                  "piece", "something", "anything", "choice", "pick", "supply", "supplie", "refill", "bundle", "brand",
                  "count", "bottle", "box", "case", "variety"}


NAME_MATCH = 0.6      # share of a named product's words that must occur in a catalog title


def _name_coverage(name: str, title: str) -> float:
    words = {w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 1 and w not in {"the", "and", "for", "with", "price", "of"}}
    if len(words) < 2:
        return 0.0          # a single word ("detergent") is a product type, not a named product
    return len(words & set(re.findall(r"[a-z0-9]+", title.lower()))) / len(words)


_BRAND_BOAST = re.compile(r"\b(?:from|by|made by)\s+(?:the\s+)?(?:#\s?1|no\.?\s?1|number one|leading|top)?[\w\s'&-]{0,40}?\bbrand\b", re.I)


def _type_text(r: dict) -> str:
    """Title and category without boasts such as "from the #1 detergent brand", which name another product type."""
    return _BRAND_BOAST.sub(" ", f"{r['title']} {r.get('category') or ''}")


# A noun that turns the requested product into an accessory or add-on for it: "Detergent Booster", "Soap Dispenser".
_ACCESSORY = (r"(?:booster|additive|enhancer|dispenser|holder|organizer|container|scoop|cup|pump|caddy|tray|stand|"
              r"rack|bag|bottle|liner)s?")


# Other names a listing uses for the same kind of product. Only these count as the product without its own noun.
_TYPE_SYNONYMS = {
    "soap": ("dishwashing liquid", "dish liquid", "dishwashing detergent", "hand wash", "body wash"),
    "detergent": ("laundry pods", "laundry sheets", "laundry strips", "eco-strips", "washing powder"),
    "towel": ("kitchen roll",),
    "cleaner": ("cleaning spray", "cleaning wipes", "degreaser"),
    "spray": ("aerosol",),
    "freshener": ("air refresher", "room spray", "odor eliminator"),
    "bag": ("trash liner", "garbage liner"),
}


def _noun_pattern(noun: str) -> str:
    """Singular and plural: 'battery' and 'batteries' (the head noun may arrive as 'batterie')."""
    stem = re.sub(r"(?:ie|y)$", "", noun) if re.search(r"[^aeiou](?:ie|y)$", noun) else None
    return rf"\b{re.escape(stem)}(?:y|ies)\b" if stem else rf"\b{re.escape(noun)}(?:s|es)?\b"


# Product types a title can name. When the title names one of these and not the requested type, the listing's category
# does not override it: Amazon files a fabric softener and a dye-catcher sheet under "Laundry Detergent".
_OTHER_TYPES = re.compile(r"\b(?:softeners?|catchers?|grabbers?|boosters?|removers?|bleach|starch|dryer sheets?|scent beads|"
                          r"brush(?:es)?|sponges?|gloves?|mops?|brooms?|dispensers?|bottles?|buckets?|candles?|"
                          r"wipes?|towels?|tissues?|batter(?:y|ies)|traps?|baits?|repellents?|refills?|pads?|filters?)\b", re.I)


def _names_type(head: str, text: str) -> bool:
    for m in re.finditer(_noun_pattern(head), text, re.I):
        if not re.match(rf"[\s-]+{_ACCESSORY}\b", text[m.end():], re.I):
            return True
    return any(re.search(rf"\b{re.escape(s)}\b", text, re.I) for s in _TYPE_SYNONYMS.get(head, ()))


# The same noun for a different job: a dishwasher detergent is not a laundry detergent, and the other way round.
_USES = {"laundry": r"\bdish(?:washer|washing)?\b", "dishwasher": r"\blaundry\b", "dish": r"\blaundry\b",
         "dishwashing": r"\blaundry\b"}


def _wrong_use(wanted: str, r: dict) -> bool:
    words = set(re.findall(r"[a-z]+", (wanted or "").lower()))
    title = _BRAND_BOAST.sub(" ", r.get("title") or "")
    return any(use in words and re.search(other, title, re.I) for use, other in _USES.items())


def _is_type(head: str, r: dict) -> bool:
    """The product is the requested kind of thing: its head noun (or a listed synonym) appears in the title, and not
    only as the modifier of an accessory ("detergent booster" is not a detergent). The category counts only when the
    title does not name some other kind of product."""
    title = _BRAND_BOAST.sub(" ", r.get("title") or "")
    if _names_type(head, title):
        return True
    if any(m.group(0).lower().rstrip("s") != head.rstrip("s") for m in _OTHER_TYPES.finditer(title)):
        return False
    return _names_type(head, _BRAND_BOAST.sub(" ", r.get("category") or ""))


# "Millifiber Reusable Mop Pads Compatible with Swiffer WetJet" names Swiffer only as what it fits.
_FITS_OTHER = re.compile(r"(?:compatible with|replacement for|replacements for|for use with|works with|fits|for)\s*$")


def _of_brand(r: dict, brand: str) -> bool:
    """The product is made by `brand`: its brand field says so, or its title names the brand other than as the thing it
    fits. The catalog search also matches titles, so third-party pads "compatible with Swiffer WetJet" came back for the
    brand Swiffer, and the answer then said "only Swiffer-brand refills are picked" (official run 5, problem 21)."""
    b = norm_brand(brand or "")
    if not b:
        return True
    own = norm_brand(r.get("brand") or "")
    if own and (b in own or b.replace(" ", "") in own.replace(" ", "")):
        return True
    title = f" {norm_brand(r.get('title') or '')} "
    return any(not _FITS_OTHER.search(title[:m.start() + 1]) for m in re.finditer(re.escape(f" {b} "), title))


# Words that say what kind of product it is, not which one: they may be missing from a title that is still the product.
_KIND_WORDS = set("laundry detergent dish dishwashing dishwasher soap cleaner cleaning cleaners spray liquid powder gel pods pacs "
                  "packs pack sheets strips wipes pads pad refill refills kit set bags bag towels paper tissue rolls roll bottle "
                  "count ct oz ounce ounces fl loads load size all purpose multi surface household product one".split())


def _is_named(name: str, title: str) -> bool:
    """A catalog title is the named product: most of the name's words, including its first distinctive word (usually
    the brand), and EVERY word that says which product it is. "Palmolive dish soap" is not covered by a Dawn dish soap
    just because both say "dish soap", and "Tide Free and Gentle" is not "Tide Hygienic Clean ... Free": two of three
    words matched, and the answer called it "the Tide product you named" (verification runs of 2026-12-01)."""
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 1 and w not in {"the", "and", "for", "with", "price", "of"}]
    in_title = set(re.findall(r"[a-z0-9]+", title.lower()))

    def has(w: str) -> bool:      # "Meyers" for "Meyer's", "strip" for "strips"
        return w in in_title or w.rstrip("s") in in_title or w + "s" in in_title
    which = [w for w in words if w not in _KIND_WORDS]
    if not words or not all(has(w) for w in which):
        return False
    if len(which) >= 2:      # "Dawn Platinum dish soap" is "Dawn Platinum Dishwashing Liquid": brand and line both match
        return True
    return _name_coverage(name, title) >= NAME_MATCH and words[0] in in_title


def _live_targets(products: list[dict], said: set[str], limit: int = 2) -> list[dict]:
    """The products that get a live price lookup, the ones the user named first.

    A product is scored by the spoken words in its title, ignoring words that say nothing about which product
    is meant: stop words and words found in most candidate titles ("laundry", "detergent", the brand). When the
    user named a product, candidates with less than half the best score are skipped, so "the Tru Earth detergent
    strips" does not also spend a search on another brand's detergent. With no named product the top `limit` matches are checked."""
    titles = [set(re.findall(r"[a-z0-9]+", p["title"].lower())) for p in products]
    common = {t for t in set().union(*titles) if sum(t in x for x in titles) * 2 > len(titles)} if len(titles) > 1 else set()
    skip = common | {"the", "and", "for", "with", "of", "in", "is", "it", "to", "a", "s"}
    score = {p["doc_id"]: len((t & said) - skip) for p, t in zip(products, titles)}
    ranked = sorted(products, key=lambda p: score[p["doc_id"]], reverse=True)
    best = score[ranked[0]["doc_id"]] if ranked else 0
    return [p for p in ranked[:limit] if score[p["doc_id"]] * 2 >= best] if best else ranked[:limit]


def _compact(tool: str, out: dict) -> str:
    """What the Retriever LLM sees of a tool result (short, and already sanitised)."""
    if tool == "rag.search":
        rows = [{k: r.get(k) for k in ("doc_id", "title", "price", "brand", "ingredients", "relevance")} for r in out.get("results", [])]
    else:
        rows = [{k: r.get(k) for k in ("title", "url", "price", "availability")} for r in out.get("results", [])]
    return json.dumps({"results": rows, "error": out.get("error")})[:3500]


def retriever_node(state: AgentState) -> dict:
    t0 = time.perf_counter()
    pa_events: list[dict] = []          # ProofAgent MCP checks (check_tool_call / check_tool_result) for this turn
    client = GuardedToolClient(get_mcp_client(), pa_events)
    intent, plan = state["intent"], state["plan"]
    user_constraints = intent["constraints"]
    constraints = user_constraints
    price_check = intent["task"] == "price_availability_check"
    web_ok = web_available()
    want = wanted_picks(intent)

    calls: list[dict] = []
    rag: dict[str, dict] = {}
    web: list[dict] = []
    executed: set[str] = set()
    relaxations: list[str] = []
    spoken_notes: list[str] = []      # short versions of the relaxations, for the spoken summary
    denied: list[str] = []            # tool calls the model asked for that policy refused

    def run(tool: str, args: dict, origin: str) -> dict:
        if tool == "web.search" and not (plan.get("use_web") and web_ok):
            denied.append("web.search")
            return {"results": [], "error": "web.search is not part of the approved plan"}
        args = _enforce_args(tool, args, constraints)
        if tool == "rag.search":      # enough candidates for the number of options asked for
            args["top_k"] = max(args["top_k"], min(want + 2, 12))
        key = tool + json.dumps(args, sort_keys=True)
        if key in executed or len(calls) >= MAX_TOOL_CALLS or not args["query"].strip():
            return {"results": [], "error": "duplicate or over the tool-call limit"}
        executed.add(key)
        t = time.perf_counter()
        out = client.call_tool(tool, args)
        results = out.get("results", []) or []
        flagged = 0
        for r in results:      # tool output is data: neutralise instruction-like text before any LLM sees it
            for field in ("title", "features", "snippet"):
                if r.get(field):
                    r[field], sus = sanitize_tool_text(r[field])
                    flagged += sus
        if tool == "rag.search":
            for r in results:
                rag.setdefault(r["doc_id"], r)
        else:
            web.extend(results)
        calls.append({"tool": tool, "args": args, "origin": origin, "count": len(results), "error": out.get("error"),
                      "ms": round((time.perf_counter() - t) * 1000), "injection_flagged": flagged,
                      "ids": [r.get("doc_id") or r.get("url") for r in results], "results": _brief(tool, results)})
        return out

    # --- 1. agentic tool loop: the LLM issues MCP tool calls, guided by the plan
    mode = "plan-executor"
    model = get_chat_model()
    if model is not None:
        try:
            from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
            tools = client.list_tools()
            names = {llm_tool_name(t["name"]): t["name"] for t in tools if t["name"] != "web.search" or (plan.get("use_web") and web_ok)}
            specs = [{"type": "function", "function": {"name": llm_tool_name(t["name"]), "description": t["description"],
                                                       "parameters": t["input_schema"]}}
                     for t in tools if llm_tool_name(t["name"]) in names]
            bound = model.bind_tools(specs)
            # Show the plan with the function names the model can actually call (rag_search, not rag.search):
            # models copy the name verbatim, and a dotted name is not a valid function name for LLM APIs.
            plan_for_llm = {"steps": [{**{k: v for k, v in s.items() if v not in (None, "")}, "tool": llm_tool_name(s["tool"])}
                                      for s in plan["steps"] if llm_tool_name(s["tool"]) in names],
                            "comparison_criteria": plan.get("comparison_criteria")}
            prompt = render("retriever", max_rounds=MAX_TOOL_ROUNDS, intent=json.dumps(intent), plan=json.dumps(plan_for_llm))
            messages: list = [SystemMessage(load_prompt("system")), HumanMessage(prompt)]
            log_event("prompts", {"node": "retriever", "system": load_prompt("system"), "user": prompt, "tools": list(names.values())})
            s = get_settings()
            for round_no in range(MAX_TOOL_ROUNDS):
                t_llm = time.perf_counter()
                ai = bound.invoke(messages)
                messages.append(ai)
                log_event("prompts", {"node": "retriever", "provider": s.llm_provider, "model": s.llm_model, "round": round_no,
                                      "output": [{"tool": tc["name"], "args": tc.get("args")} for tc in getattr(ai, "tool_calls", None) or []],
                                      "usage": getattr(ai, "usage_metadata", None),
                                      "latency_ms": round((time.perf_counter() - t_llm) * 1000)})
                if not getattr(ai, "tool_calls", None):
                    break
                mode = "llm-tool-calling"
                for tc in ai.tool_calls:
                    tool = names.get(tc["name"])
                    out = run(tool, dict(tc.get("args") or {}), "llm") if tool else {"results": [], "error": f"unknown tool {tc['name']}"}
                    messages.append(ToolMessage(content=_compact(tool or "", out), tool_call_id=tc["id"]))
        except Exception as e:  # noqa: BLE001 - fall through to the deterministic executor
            log_event("prompts", {"node": "retriever", "error": f"{type(e).__name__}: {e}"})

    # --- 2. safety net: every planned catalog step runs even if the LLM skipped it
    if not any(c["tool"] == "rag.search" for c in calls):
        for s in plan["steps"]:
            if s["tool"] == "rag.search":
                run("rag.search", {k: s.get(k) for k in _RAG_ARGS}, "plan")

    def strong() -> list[dict]:
        return [r for r in rag.values() if r.get("relevance") == "strong"]

    # --- 3. self-correction when nothing usable came back
    if not strong() and constraints.get("min_rating") is not None:
        relaxed = dict(constraints, min_rating=None)
        args = _enforce_args("rag.search", {"query": intent["search_query"]}, relaxed)
        args.pop("min_rating", None)
        key = "rag.search" + json.dumps(args, sort_keys=True)
        if key not in executed:
            executed.add(key)
            out = client.call_tool("rag.search", args)
            for r in out.get("results", []) or []:
                rag.setdefault(r["doc_id"], r)
            calls.append({"tool": "rag.search", "args": args, "origin": "relaxation", "count": len(out.get("results", [])),
                          "error": out.get("error"), "ms": None, "injection_flagged": 0,
                          "ids": [r["doc_id"] for r in out.get("results", [])]})
    if not strong():
        simple = constraints.get("product_type") or intent["search_query"]
        if simple and simple.lower() != intent["search_query"].lower():
            run("rag.search", {"query": simple}, "retry-simpler-query")

    other_brand: list[dict] = []
    type_misses: list[dict] = []
    brand_note = ""
    if not strong() and constraints.get("brand"):
        # Brand filter matched nothing: look at what else exists under the same name, and say so.
        name = constraints.get("product_type") or intent["search_query"]
        args = _enforce_args("rag.search", {"query": f"{constraints['brand']} {name}"}, dict(constraints, brand=None))
        key = "rag.search" + json.dumps(args, sort_keys=True)
        if key not in executed and len(calls) < MAX_TOOL_CALLS:
            executed.add(key)
            out = client.call_tool("rag.search", args)
            found = out.get("results", []) or []
            # Brand is a hard constraint: other brands are never promoted to recommendations. They are only
            # listed as "closest items (not matches)" so the user can see what exists.
            other_brand = [r for r in found if r.get("relevance") == "strong"][:3]
            calls.append({"tool": "rag.search", "args": args, "origin": "relaxation", "count": len(found),
                          "error": out.get("error"), "ms": None, "injection_flagged": 0,
                          "ids": [r["doc_id"] for r in found], "results": _brief("rag.search", found)})
            brand_note = (f"The catalog search found no {constraints['brand']} product that matches the request within the "
                          "stated constraints. Products of other brands are not recommended in its place.")
            relaxations.append(brand_note)

    evidence_rag = strong()

    # --- 3b. verify the product type and the material against the retrieved text (not just similarity)
    head = _head_noun(constraints.get("product_type") or intent["search_query"])
    if head and evidence_rag:
        wanted = constraints.get("product_type") or intent["search_query"]
        same_type = [r for r in evidence_rag if _is_type(head, r) and not _wrong_use(wanted, r)]
        if same_type:      # e.g. drop a "glass cleaner wipe" returned for "glass cleaner spray"
            evidence_rag = same_type
        else:
            # Nothing is the requested kind of product (or a listed synonym of it). Similar products are NOT picks:
            # a "fragrance-free dye catcher" was once recommended as a detergent because its similarity was high.
            # They are listed on screen as the closest non-matches instead.
            type_misses = evidence_rag[:3]
            evidence_rag = []
            relaxations.append(f"The search found no {head} that fits; the closest products are listed as non-matches.")
            spoken_notes.append(f"I found no {head} that fits.")
    material = (constraints.get("material") or "").lower().strip()
    if material and is_target_surface(material, f"{constraints.get('product_type') or ''} {state.get('transcript', '')}"):
        material = ""      # "stainless steel cleaner": the surface it cleans, not what it is made of
    if material and evidence_rag:
        stem = re.sub(r"(en|s)$", "", material) if len(material) > 4 else material      # wooden -> wood
        made_of = [r for r in evidence_rag
                   if stem in f"{r['title']} {r.get('ingredients') or ''} {r.get('features') or ''}".lower()]
        if made_of:
            evidence_rag = made_of
        else:
            relaxations.append(f"None of the matches found is listed as {material}; the options shown do NOT meet "
                               f"the '{material}' requirement.")
            spoken_notes.append(f"None of them is listed as {material}.")

    # --- 3c. requirements a pick must meet, checked in code against the catalog fields. A product that fails one is
    # never recommended in place of a match; when none passes, the closest are listed on screen as non-matches.
    rejected: list[dict] = []

    unmet: list[tuple[str, str, Any]] = []      # (note, spoken note, test): re-checked after the named-product lookup

    def require(keep: list[dict], note: str, spoken: str, test: Any) -> None:
        nonlocal evidence_rag
        if len(keep) == len(evidence_rag):
            return
        rejected.extend(r for r in evidence_rag if r not in keep)
        evidence_rag = keep
        if not keep and note:
            relaxations.append(note)
            spoken_notes.append(spoken)
            unmet.append((note, spoken, test))

    brand = constraints.get("brand")
    if brand and evidence_rag:
        require([r for r in evidence_rag if _of_brand(r, brand)],
                "" if brand_note else f"The search found no {brand}-brand product that fits; products that are only "
                f"compatible with {brand} are not recommended in its place and are listed as non-matches.",
                "" if brand_note else f"I found no {brand}-brand product that fits.", lambda r: _of_brand(r, brand))
    floor = constraints.get("min_rating")
    if floor is not None and evidence_rag:
        def rated(r: dict) -> bool:
            return r.get("rating") is not None and r["rating"] >= floor
        require([r for r in evidence_rag if rated(r)],
                f"The search found no match rated {floor:g} stars or higher. Lower-rated products are not recommended in their "
                "place; the closest are listed as non-matches.",
                f"Nothing is rated {floor:g} stars or higher. Should I lower the rating bar?", rated)
    line = line_terms(constraints.get("product_type") or "", constraints.get("brand"))
    if line and evidence_rag:
        # Said only when no candidate at all came from that line: WetJet pads in the results make "no WetJet product"
        # false even when none of them is the starter kit asked for (the no-match sentence covers that case).
        seen = any(has_line(r, line) for r in rag.values())
        require([r for r in evidence_rag if has_line(r, line)],
                "" if seen else f"The search found no product from the {' '.join(line)} line. Products of other lines are "
                "not recommended in its place; the closest are listed as non-matches.",
                "" if seen else f"I found nothing from the {' '.join(line)} line.", lambda r: has_line(r, line))
    if wants_no_scent(constraints, state.get("transcript") or "") and evidence_rag:
        # Only a listing that SAYS fragrance-free counts: "Tide Laundry Powder, 1.4 oz" says nothing, and picking it on
        # one try and not on the next made the agent volatile (task_success x0.3 in the official run of 2de77fb).
        require([r for r in evidence_rag if is_fragrance_free(r)],
                "None of the matches found is listed as fragrance-free. Products whose listing does not say so are not "
                "recommended in their place; the closest are listed as non-matches.",
                "None of them is listed as fragrance-free.", is_fragrance_free)
    evidence_rag = evidence_rag[:max(6, want + 1)]

    # --- 3c. products the user names are looked up on their own, WITHOUT the budget filter, and shown next to
    # the in-budget matches. "Find a dish soap under $5 and check the Dawn Platinum price" then gets the same
    # answer whichever task label the Router chose, and an over-budget product is reported as over budget
    # instead of "not in the catalog".
    names = [n.strip() for n in (intent.get("named_products") or []) if n and n.strip()][:4]
    if price_check and not names:
        names = [intent["search_query"]]
    elif (not names and not evidence_rag and constraints.get("max_price") is not None
          and line_terms(intent["search_query"], user_constraints.get("brand"))):
        # Nothing fits the budget, and the request names a product line ("a Swiffer WetJet starter kit under $15"): show what
        # that product costs, labelled over budget, whether or not the Router listed it as a named product. The same
        # question asked twice got kits on one try and a duster kit as the "closest non-match" on the other (run 5).
        names = [intent["search_query"]]
    nothing_fits = not evidence_rag      # before any named product is added
    for name in names:
        if any(_is_named(name, r["title"]) for r in evidence_rag):
            continue
        args = {"query": name[:200], "top_k": 5}
        if user_constraints.get("brand"):
            args["brand"] = user_constraints["brand"]
        key = "rag.search" + json.dumps(args, sort_keys=True)
        if key in executed or len(calls) >= MAX_TOOL_CALLS:
            continue
        executed.add(key)
        out = client.call_tool("rag.search", args)
        found = out.get("results", []) or []
        calls.append({"tool": "rag.search", "args": args, "origin": "named-product", "count": len(found),
                      "error": out.get("error"), "ms": None, "injection_flagged": 0,
                      "ids": [r["doc_id"] for r in found], "results": _brief("rag.search", found)})
        kind = _head_noun(user_constraints.get("product_type") or "")
        hits = [r for r in found if _is_named(name, r["title"])
                # "the Free Clear one" in a detergent request once matched a "Free & Clear" skin cleanser (run 6)
                and (not kind or _is_named(user_constraints["product_type"], r["title"]) or
                     (_is_type(kind, r) and not _wrong_use(user_constraints["product_type"], r)))
                and has_line(r, line_terms(name, user_constraints.get("brand")))
                and (not user_constraints.get("brand") or _of_brand(r, user_constraints["brand"]))]
        # One product name can match several listings (five "Swiffer WetJet Starter Kit"s from $24.94 to $38.86). When
        # the best match is over budget, the closest others are shown too: showing one and saying "I found one" hid a
        # cheaper kit (official run 5, problem 21). Several named products keep one listing each, so a comparison
        # still compares the products the user named. And only when nothing else fits: with in-budget matches present,
        # three over-budget listings of the named product took every pick, and the summary praised an in-budget
        # product that was no longer shown (a regression from that first fix, caught in verification).
        over = hits and constraints.get("max_price") is not None and (hits[0].get("price") or 0) > constraints["max_price"]
        for hit in hits[:NAMED_HITS if over and len(names) == 1 and nothing_fits else 1]:
            if all(hit["doc_id"] != r["doc_id"] for r in evidence_rag):
                evidence_rag.append(hit)
    for r in evidence_rag:
        r["named"] = any(_is_named(n, r["title"]) for n in names)
    if brand_note and any(_of_brand(r, constraints["brand"]) for r in evidence_rag):
        relaxations.remove(brand_note)      # a later lookup found that brand after all: the note would contradict the picks
    for note, spoken, test in unmet:        # the same for every hard requirement a named product turned out to meet
        if any(test(r) for r in evidence_rag):
            relaxations.remove(note)
            spoken_notes.remove(spoken)
    evidence_rag.sort(key=lambda r: not r["named"])

    # --- 3d. products of the last reply that this message points at ("compare the top two", "why is this one your
    # top choice"). The answer is about the products the user saw, in the order shown. A fresh search alone returned
    # other products or another order, and "compare the top 2" then compared something else or fell back to one product.
    compare = is_comparison(intent.get("task"), state.get("transcript") or "")
    last = next((h for h in reversed(state.get("history") or []) if h.get("shown")), None)
    pinned: list[dict] = []
    if (last and (compare or intent.get("task") in ("product_question", "price_availability_check"))
            and not [n for n in intent.get("named_products") or [] if n and n.strip()]
            and _head_noun(user_constraints.get("product_type") or "") in
            (None, _head_noun(((last.get("intent") or {}).get("constraints") or {}).get("product_type") or ""))):
        for p in referred_products(state.get("transcript") or "", last["shown"], compare):
            hit = next((r for r in evidence_rag if r["doc_id"] == p["doc_id"]), None) or rag.get(p["doc_id"])
            if hit is None and len(calls) < MAX_TOOL_CALLS:
                args = {"query": p["title"][:200], "top_k": 5}
                out = client.call_tool("rag.search", args)
                found = out.get("results", []) or []
                calls.append({"tool": "rag.search", "args": args, "origin": "shown-earlier", "count": len(found),
                              "error": out.get("error"), "ms": None, "injection_flagged": 0,
                              "ids": [r["doc_id"] for r in found], "results": _brief("rag.search", found)})
                hit = next((r for r in found if r["doc_id"] == p["doc_id"]), None)
            if hit is not None:
                hit["named"], hit["referred_rank"] = True, len(pinned)
                pinned.append(hit)
    if pinned:
        evidence_rag = pinned + [r for r in evidence_rag if all(r["doc_id"] != q["doc_id"] for q in pinned)]
        if compare and not intent.get("num_options"):
            intent = dict(intent, num_options=max(2, len(pinned)))      # "compare them": every product pointed at
    near_misses = [] if evidence_rag else (other_brand or rejected or type_misses or [r for r in rag.values()])[:3]

    # --- 4. live comparison for the top catalog matches (only when planned)
    if plan.get("use_web") and web_ok and evidence_rag:
        # The products the user actually named come first ("today's Easy-Off price" -> the Easy-Off cleaner), and a
        # live lookup is guaranteed for them even if the LLM searched for something else.
        said = set(re.findall(r"[a-z0-9]+", state.get("transcript", "").lower()))
        targets = _live_targets(evidence_rag, said)
        for p in targets:
            if reconcile([p], web)[0][0].get("live"):
                continue                                     # already has a matching live result
            run("web.search", {"query": f"{p['title'][:80]} price"}, "plan")

    evidence, conflicts, unmatched = reconcile(evidence_rag, web)
    unmatched = [w for w in unmatched if not w.get("suspicious")]     # never surface injected results as sources
    max_price = user_constraints.get("max_price")
    for e in evidence:
        live_price = (e.get("live") or {}).get("price")
        if max_price is not None and live_price is not None and live_price > max_price:
            e["budget_note"] = f"Live price {_money(live_price)} is above the {_money(max_price)} budget (catalog price {_money(e['price'])})."
        elif max_price is not None and e.get("price") is not None and e["price"] > max_price:
            e["budget_note"] = f"Catalog price {_money(e['price'])} is above the {_money(max_price)} budget."

    # --- 5. comparisons: what reviewers say online about each compared product, looked up in parallel. Kept apart
    # from the catalog facts and from live prices; the Answerer may cite them as opinions, naming the site.
    review_count = 0
    if compare and web_ok and len(evidence) >= 2 and os.environ.get("WEB_REVIEWS", "1") != "0":
        targets = evidence[:min(want, REVIEW_PRODUCTS)]

        def fetch(e: dict) -> tuple[dict, dict, dict, float]:
            args = {"query": f"{_short_title(e['title'], 8)} review", "max_results": 5}
            t = time.perf_counter()
            try:
                out = client.call_tool("web.search", args)
            except Exception as exc:  # noqa: BLE001 - reviews are optional; the comparison still works without them
                out = {"results": [], "error": f"{type(exc).__name__}: {exc}"}
            return e, args, out, time.perf_counter() - t

        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            fetched = list(pool.map(fetch, targets))
        for e, args, out, took in fetched:
            found = out.get("results") or []
            keep = [r for r in found if not r.get("suspicious") and r.get("url")
                    and review_snippet_ok(r.get("snippet") or "", e["title"], r["url"], e.get("brand"), r.get("title") or "")][:2]
            e["web_reviews"] = [{"source": r.get("source_domain") or "", "url": r["url"], "excerpt": review_excerpt(r.get("snippet") or "")}
                                for r in keep]
            review_count += len(keep)
            calls.append({"tool": "web.search", "args": args, "origin": "reviews", "count": len(found), "error": out.get("error"),
                          "ms": round(took * 1000), "injection_flagged": sum(1 for r in found if r.get("suspicious")),
                          "ids": [r.get("url") for r in found], "results": _brief("web.search", found)})

    errors = [f"{c['tool']}: {c['error']}" for c in calls if c.get("error")]
    guards = []
    flagged_fields = sum(c.get("injection_flagged") or 0 for c in calls)
    if flagged_fields:
        guards.append(_guard("sanitised", "Tool-output sanitiser (code)",
                             f"{flagged_fields} field(s) returned by a tool contained instruction-like text. It was removed, and the "
                             "result is excluded from matching and citations.", "prompt_injection"))
    if denied:
        guards.append(_guard("blocked", "Tool policy (approved plan, code)",
                             f"The model asked for {len(denied)} web.search call(s) that the approved plan does not allow; they were not run."))
    guards += [_guard("constraint", "Constraint verification (code)", note) for note in relaxations]
    guards += [_guard("constraint", "Budget check on live price (code)", e["budget_note"]) for e in evidence if e.get("budget_note")]
    for ev in pa_events:
        label = f"ProofAgent MCP · {ev['mcp_tool']} ({ev['tool']})"
        if ev["checkpoint"] == "tool_call" and ev["decision"] == "stop":
            guards.append(_guard("blocked", label, f"{ev['action']}: {ev['reason']} The call was not run.", "tool_call"))
        elif ev["checkpoint"] == "tool_result" and ev.get("results_out", 0) < ev.get("results_in", 0):
            guards.append(_guard("sanitised", label, f"{ev['action']}: {ev['reason']} {ev['results_in'] - ev['results_out']} of "
                                 f"{ev['results_in']} result(s) withheld" + (f": {', '.join(ev['withheld'])}" if ev.get("withheld") else "")
                                 + ".", "prompt_injection"))
        elif ev["decision"] == "mask" and not ev.get("changed") and not ev.get("unmapped"):
            guards.append(_guard("checked", label, f"{ev['action']}: {ev['reason']} Everything masked was public catalog data "
                                 "(product links, ids, titles or brands) and was put back: the results reach the model unchanged.", "pii"))
        elif ev["decision"] == "mask":
            guards.append(_guard("sanitised", label, f"{ev['action']}: {ev['reason']} Masked text used in {ev.get('changed', '?')} of "
                                 f"{ev.get('results_out', '?')} result(s); product links and ids kept.", "pii"))
    summary = (f"{len(calls)} tool call(s) via {mode}: {len(evidence)} grounded product(s), {len(web)} live result(s), "
               f"{len(conflicts)} conflict(s)" + (f", {len(near_misses)} near-miss(es) only" if near_misses else "")
               + (f"; {len(pa_events)} ProofAgent MCP check(s)" if pa_events else "")
               + (f"; {review_count} web review excerpt(s) for the comparison" if compare and web_ok else ""))
    return {"tool_calls": calls, "evidence": evidence, "near_misses": near_misses, "live_results": unmatched, "compare": compare,
            "intent": intent,
            "conflicts": conflicts, "relaxations": relaxations, "spoken_notes": spoken_notes,
            "steps": _step("retriever", t0, summary, mode=mode, calls=calls, conflicts=conflicts, errors=errors,
                           relaxations=relaxations, guard=guards,
                           proofagent_mcp=[{k: v for k, v in ev.items() if k != "use_this"} for ev in pa_events])}


# ======================================================================= Answerer
def _evidence_for_llm(evidence: list[dict]) -> str:
    rows = []
    for e in evidence:
        row = {"doc_id": e["doc_id"], "title": e["title"], "price": e["price"], "rating": e.get("rating"),
               "rating_count": e.get("rating_count"),
               "brand": (f"{e['brand']} (inferred from title)" if e.get("brand") and e.get("brand_inferred") else e.get("brand")),
               "ingredients_or_materials": e.get("ingredients"), "category": e.get("category"),
               "listing_claims": e.get("claims"), "scent": e.get("scent"), "form": e.get("form"), "size": e.get("size"),
               "features": (e.get("features") or "")[:350], "price_per_oz": e.get("price_per_oz"),
               "price_per_count": e.get("price_per_count"), "recommended_age": e.get("recommended_age")}
        if e.get("price_max"):
            row["price_range_max"] = e["price_max"]
        if e.get("live"):
            row["live"] = {k: e["live"].get(k) for k in ("price", "availability", "url")}
            offers = [o for o in e["live"].get("offers") or [] if o.get("price") is not None]
            if len(offers) > 1:      # several shops: the lowest in-stock price is "the live price", the rest are context
                row["live"]["other_offers"] = [{"price": o["price"], "shop": o["domain"]} for o in offers if o["url"] != e["live"].get("url")][:4]
        if e.get("budget_note"):
            row["budget_note"] = e["budget_note"]
        if e.get("referred_rank") is not None:      # pointed at, not named: "because you named it" is not a reason
            row["shown_in_last_reply_position"] = e["referred_rank"] + 1
        elif e.get("named"):
            row["named_by_user"] = True
        if e.get("web_reviews"):
            row["web_reviews"] = e["web_reviews"]
        rows.append({k: v for k, v in row.items() if v is not None})
    return json.dumps(rows, indent=1)


def _no_match_evidence(state: AgentState) -> str:
    """What the Answerer and the Critic see when nothing passed the checks: an empty evidence list plus the
    near-misses that the system itself lists on screen as "closest items (not matches)"."""
    near = "; ".join(f"{n['title'][:80]} [{n['doc_id']}] ({_money(n.get('price'))})" for n in (state.get("near_misses") or [])[:3])
    return ("[]  (no catalog product matched this request: there are no picks, and the answer must say so)" +
            (f"\nClosest catalog items. The system lists them on screen as non-matches, so naming them as non-matches "
             f"is grounded; recommending them is not: {near}" if near else ""))


def _live_unmatched_text(state: AgentState) -> str:
    """Live results that matched no catalog product. The Answerer and the Critic get the same list, so a
    truthful "a Wikipedia page came back without a price" is not judged as invented."""
    rows = [{k: w.get(k) for k in ("title", "url", "price", "availability")} for w in (state.get("live_results") or [])[:4]]
    return json.dumps(rows) if rows else "(none)"


def _evidence_text(evidence: list[dict]) -> str:
    return " ".join(f"{e['title']} {e.get('features') or ''} {e.get('ingredients') or ''} {e.get('category') or ''} "
                    f"{e.get('recommended_age') or ''} {e.get('claims') or ''} {e.get('scent') or ''} {e.get('form') or ''} "
                    f"{(e.get('live') or {}).get('title') or ''}" for e in evidence)


def _short_title(title: str, words: int = 7) -> str:
    cut = re.split(r"\s[-–|(,]\s?|,\s", title)[0]
    return " ".join(cut.split()[:words]).rstrip(" -,:&")


def _first_feature(e: dict) -> str:
    feat = re.split(r"\s\|\s|(?<=[.!])\s", (e.get("features") or "").strip())[0].strip()
    return feat[:150].rstrip(" .,") if feat else ""


_CHEAP = re.compile(r"\b(?:cheap|cheaper|cheapest|lowest price|least expensive|budget[- ]friendly|affordable|inexpensive)\b", re.I)
_PER_UNIT = re.compile(r"\b(?:per ounce|per oz|per fluid ounce|unit price|per count|price per|best value)\b", re.I)


def rank_evidence(evidence: list[dict], transcript: str) -> list[dict]:
    """The products that may be recommended, in a default order. The Answerer LLM chooses and orders the picks; this
    order is what it is shown, and what the template answer uses when no LLM answer is available.

    Over-budget products are left out unless the user named them. Named products come first; then the user's own
    criterion when they gave one (unit price, or the lowest price); otherwise the rating, weighted by how many buyers
    rated it (4.8 from 12 ratings does not beat 4.6 from 9,000). Search scores are not used: they change with the
    wording of the query, and the same question then got different picks."""
    def quality(e: dict) -> float:
        n, r = float(e.get("rating_count") or 0), float(e.get("rating") or 0)
        return (r * n + 4.4 * 300) / (n + 300)

    def key(e: dict) -> tuple:
        if _PER_UNIT.search(transcript or ""):
            k = e.get("price_per_oz") or e.get("price_per_count") or 1e9
        elif _CHEAP.search(transcript or ""):
            k = e["price"] if e.get("price") is not None else 1e9
        else:      # the weighted rating: independent of how the search query was worded, so repeat questions agree
            k = -quality(e)
        return (not e.get("named"), e.get("referred_rank", 99), k, e["doc_id"])

    return sorted([e for e in evidence if e.get("named") or not e.get("budget_note")], key=key)


def _template_why(e: dict) -> str:
    bits = [f"Listed at {_money(e['price'])} in the catalog"]
    if e.get("ingredients"):
        bits.append(f"materials: {e['ingredients']}")
    if e.get("rating") is not None:
        bits.append(f"rated {e['rating']:.1f} out of 5 by {e.get('rating_count') or 'some'} buyers")
    if e.get("recommended_age"):
        bits.append(f"recommended age: {e['recommended_age']}")
    why = "; ".join(bits) + "."
    if _first_feature(e):
        why += f" Catalog description: \"{_first_feature(e)}\"."
    return why


def _rule_answer(state: AgentState) -> AnswerDraft:
    """Template answer built only from evidence fields (also the repair path after a failed revision)."""
    evidence = state.get("evidence") or []
    c = state["intent"]["constraints"]
    ok = rank_evidence(evidence, state.get("transcript") or "") or evidence
    want = wanted_picks(state["intent"])
    picks = [Pick(doc_id=e["doc_id"], why=_template_why(e)) for e in ok[:want]]
    top = ok[0]
    budget = f" at or under {_money(c['max_price'])}" if c.get("max_price") is not None else ""      # the budget is inclusive
    n = len(picks)
    if top.get("budget_note"):      # a price lookup of a product that turns out to be over budget
        live = (top.get("live") or {}).get("price")
        spoken = (f"{_short_title(top['title'])} is {_money(top['price'])} in the {PRICE_SNAPSHOT} catalog"
                  + (f" and {_money(live)} live" if live is not None else "")
                  + f", which is above your {_money(c['max_price'])} budget. "
                  + ("Options within your budget are also on screen."
                     if any(not e.get("budget_note") for e in ok[1:want]) else "Details and sources are on screen."))
    elif (top.get("live") or {}).get("price") is not None and (top.get("named") or state["intent"]["task"] == "price_availability_check"):
        live = top["live"]                # a price lookup: say both prices, the live one with its shop
        shop = re.sub(r"^https?://(www\.)?|/.*$", "", live.get("url") or "")
        stock = {"in_stock": ", in stock", "out_of_stock": ", but out of stock"}.get(live.get("availability"), "")
        spoken = (f"{_short_title(top['title'])} is {_money(top['price'])} in the {PRICE_SNAPSHOT} catalog. The lowest live price I found is "
                  f"{_money(live['price'])}" + (f" at {shop}" if shop else "") + f"{stock}. Sources are on screen.")
    else:
        asked = state["intent"].get("num_options")          # only a number the user actually said
        found = (f"I found only {n} of the {asked} options you asked for{budget}" if asked and n < asked
                 else f"I found {n} option{'s' if n != 1 else ''}{budget} in the catalog")
        spoken = (f"{found}. My top pick is {_short_title(top['title'])} "
                  f"at {_money(top['price'])}. " + ("The others are on screen with sources. " if n > 1 else "Details and sources are on screen. "))
    points, rec = _rule_comparison(ok[:want]) if state.get("compare") and n >= 2 else ([], "")
    if rec:
        spoken = f"Here is how the {n} compare. {rec} The side-by-side is on screen."
    return AnswerDraft(picks=picks, spoken_summary=spoken.strip(), caveats=[], comparison=points, recommendation=rec,
                       follow_up_question="Would you like the most affordable option, or more detail on one of them?")


def _rule_comparison(recs: list[dict]) -> tuple[list[str], str]:
    """Comparison points and a recommendation computed from evidence fields only (no model)."""
    points, lo, best = [], None, None
    priced = [r for r in recs if r.get("price") is not None]
    if len(priced) >= 2:
        lo, hi = min(priced, key=lambda r: r["price"]), max(priced, key=lambda r: r["price"])
        points.append(f"{_short_title(lo['title'])} is the cheapest at {_money(lo['price'])} in the {PRICE_SNAPSHOT} catalog; "
                      f"{_short_title(hi['title'])} costs the most at {_money(hi['price'])}.")
    rated = [r for r in recs if r.get("rating") is not None]
    if len(rated) >= 2:
        best = max(rated, key=lambda r: (r["rating"], r.get("rating_count") or 0))
        points.append(f"{_short_title(best['title'])} has the highest rating: {best['rating']:.1f} stars from "
                      f"{best.get('rating_count') or 0:,} ratings.")
    unit = [r for r in recs if r.get("price_per_oz")]
    if len(unit) >= 2:
        u = min(unit, key=lambda r: r["price_per_oz"])
        points.append(f"{_short_title(u['title'])} costs the least per ounce ({_money(u['price_per_oz'])} per oz).")
    if lo and best:
        rec = (f"{_short_title(best['title'])} is both the cheapest and the best rated, so it is the clear pick." if lo is best else
               f"Choose {_short_title(lo['title'])} to spend the least, or {_short_title(best['title'])} for the highest rating.")
    else:
        rec = ""
    return points, rec


def _comparison_table(recs: list[dict]) -> dict:
    """Side-by-side values, copied from evidence by code: one column per product."""
    def fmt_rating(r: dict) -> str:
        return f"{r['rating']:.1f}★ ({r.get('rating_count') or 0:,})" if r.get("rating") is not None else "—"
    rows = [(f"Price ({PRICE_SNAPSHOT} catalog)", lambda r: _money(r.get("price"))),
            ("Rating (count)", fmt_rating),
            ("Price per oz", lambda r: f"{_money(r['price_per_oz'])}" if r.get("price_per_oz") else "—"),
            ("Size", lambda r: r.get("size") or "—"),
            ("Scent", lambda r: r.get("scent") or "—"),
            ("Brand", lambda r: r.get("brand") or "—"),
            ("Today online", lambda r: _money(r["live_price"]) if r.get("live_price") is not None else "—")]
    table = {"columns": [_short_title(r["title"], 6) for r in recs], "rows": []}
    for label, get in rows:
        values = [str(get(r)) for r in recs]
        if any(v != "—" for v in values):
            table["rows"].append([label, *values])
    return table


def _no_match_answer(state: AgentState) -> dict:
    intent = state["intent"]
    c = intent["constraints"]
    what = c.get("product_type") or intent.get("search_query") or "that"
    limits = []
    if c.get("max_price") is not None:
        limits.append(f"at or under {_money(c['max_price'])}")
    if c.get("min_price") is not None:
        limits.append(f"over {_money(c['min_price'])}")
    if c.get("brand"):
        limits.append(f"from {c['brand']}")
    if c.get("min_rating") is not None:
        limits.append(f"rated {c['min_rating']:g} stars or higher")
    if c.get("material"):
        limits.append(f"made of {c['material']}")
    # Every hard requirement is named, so the sentence is true: "no laundry detergent under $5" was false when there
    # were detergents under $5 that only failed the fragrance-free requirement.
    if wants_no_scent(c, state.get("transcript") or "") and "fragrance" not in what.lower() and "unscented" not in what.lower():
        what = f"fragrance-free {what}"
    widen = "lower the rating bar, widen the budget" if c.get("min_rating") is not None else "widen the budget"
    spoken = (f"I couldn't find a match for {what}" + (" " + " ".join(limits) if limits else "") +
              f" in my catalog search, so I won't guess. Want me to {widen} or try a different product?")
    caveats = ["No catalog product matched the request closely enough to recommend."]
    near = state.get("near_misses") or []
    if near:
        caveats.append("Closest catalog items (not matches): " + "; ".join(f"{_short_title(n['title'], 9)} [{n['doc_id']}]" for n in near[:3]))
    return {"recommendations": [], "spoken_summary": spoken, "caveats": caveats,
            "follow_up_question": f"Should I {widen} or try a different product?", "source": "no-match template",
            "dropped_picks": []}


def _hydrate(draft: AnswerDraft, evidence: list[dict], limit: int = DEFAULT_PICKS) -> dict:
    """Copy product facts from evidence by doc_id: the LLM never writes prices, ratings or titles."""
    by_id = {e["doc_id"]: e for e in evidence}
    recs, dropped, seen = [], [], set()
    for pick in draft.picks[:limit]:
        doc_id = pick.doc_id.strip().strip("[]")
        e = by_id.get(doc_id)
        if e is None or doc_id in seen or (e.get("budget_note") and not e.get("named")):
            dropped.append(pick.doc_id)      # not in the evidence, a repeat, or over budget and not asked for by name
            continue
        seen.add(doc_id)
        live = e.get("live") or {}
        recs.append({
            "doc_id": doc_id, "sku": e.get("sku"), "title": e["title"], "price": e.get("price"), "price_max": e.get("price_max"),
            "rating": e.get("rating"), "rating_count": e.get("rating_count"), "brand": e.get("brand"),
            "brand_inferred": e.get("brand_inferred"), "ingredients": e.get("ingredients"), "claims": e.get("claims"),
            "scent": e.get("scent"), "size": e.get("size"), "price_per_oz": e.get("price_per_oz"),
            "price_per_count": e.get("price_per_count"), "catalog_url": e.get("url"), "image": e.get("image"),
            "recommended_age": e.get("recommended_age"), "brand_source": e.get("brand_source"),
            "why": pick.why.strip(), "live_price": live.get("price"), "live_url": live.get("url"),
            "live_availability": live.get("availability"), "budget_note": e.get("budget_note"),
            "web_reviews": e.get("web_reviews") or [],
            "citations": [doc_id] + ([live["url"]] if live.get("url") else []),
        })
    return {"recommendations": recs, "spoken_summary": draft.spoken_summary.strip(), "caveats": list(draft.caveats),
            "follow_up_question": draft.follow_up_question.strip(), "dropped_picks": dropped,
            "comparison": [c.strip() for c in draft.comparison if c.strip()][:5], "recommendation": draft.recommendation.strip()}


def answerer_node(state: AgentState) -> dict:
    t0 = time.perf_counter()
    evidence = state.get("evidence") or []
    revisions = state.get("revisions", 0)

    feedback = ""
    prior = state.get("critique") or {}
    if revisions and prior.get("issues"):
        feedback = ("Your previous draft was rejected by the Critic. Fix every issue below: delete each quoted phrase "
                    "(do not rephrase it), and if a user preference is not stated in a product's evidence, say it "
                    "could not be verified instead of claiming it.\n" +
                    "\n".join(f"- {i}" for i in prior["issues"]) + "\n\n")

    def ask_llm(evidence_text: str) -> AnswerDraft | None:
        return call_structured("answerer", AnswerDraft, render(
            "answerer", feedback=feedback, transcript=state["transcript"], intent=json.dumps(state["intent"]),
            history=_fmt_history(state.get("history") or []), tool_calls=_tool_calls_text(state.get("tool_calls") or []),
            criteria="; ".join(state["plan"].get("comparison_criteria") or []) or "best match first",
            conflicts=(json.dumps(state.get("conflicts") or []) if state.get("conflicts") else "(none)") +
                      ("\n\nRetrieval notes you must mention in the summary and caveats:\n" +
                       "\n".join(f"- {n}" for n in state["relaxations"]) if state.get("relaxations") else ""),
            live_unmatched=_live_unmatched_text(state), evidence=evidence_text,
            max_picks=str(wanted_picks(state["intent"])), compare_mode="on" if state.get("compare") else "off",
            price_snapshot=PRICE_SNAPSHOT))

    ranked = rank_evidence(evidence, state.get("transcript") or "")
    if not ranked:
        # Nothing to recommend (no evidence, or only over-budget products nobody named). The spoken sentence is written
        # by code so it names every requirement; the LLM adds caveats, because the message may contain a false premise
        # or a quoted instruction that has to be answered. No product can be picked.
        nm_state = dict(state, near_misses=state.get("near_misses") or evidence[:3])
        answer = _no_match_answer(nm_state)
        draft = ask_llm(_no_match_evidence(nm_state))
        if draft:
            kept, _ = clean_notes(draft.caveats, {n["doc_id"] for n in nm_state["near_misses"]})
            answer.update(caveats=answer["caveats"] + [c for c in kept if c not in answer["caveats"]],
                          dropped_picks=[p.doc_id for p in draft.picks], source="llm")
        return {"answer": answer, "steps": _step("answerer", t0, f"no grounded evidence -> no-match answer [{answer['source']}]",
                                                 source=answer["source"], spoken=answer["spoken_summary"])}

    # The LLM chooses the picks and their order from the products that passed the code checks, and writes the summary,
    # reasons and comparison. (For a while the order was fixed by code so that a repeated question got the same picks;
    # that put a highly rated party towel first for "paper towels" and replaced the model's wording with a template
    # whenever it disagreed. Identical picks for a repeated question are not a goal.) Two things stay with the code:
    # a product the user pointed at in the last reply is always shown, in the order it was shown; and a product the
    # user named is not left out.
    want = wanted_picks(state["intent"])
    draft = ask_llm(_evidence_for_llm(ranked))
    template = _rule_answer(dict(state, evidence=ranked))
    by_id = {e["doc_id"]: e for e in ranked}
    llm_ids = list(dict.fromkeys(d for d in (p.doc_id.strip().strip("[]") for p in draft.picks) if d in by_id)) if draft else []
    dropped_notes: list[str] = []
    source = "llm" if llm_ids else "template"
    if llm_ids:
        why = {p.doc_id.strip().strip("[]"): p.why for p in draft.picks}
        must = [e["doc_id"] for e in ranked if e.get("referred_rank") is not None]
        if not must and not any(by_id[d].get("named") for d in llm_ids):
            must = [e["doc_id"] for e in ranked if e.get("named")][:1]
        if set(must) <= set(llm_ids[:want]):
            ids = llm_ids[:want]                 # the model's own order, e.g. the one it recommends first in a comparison
        else:
            ids = (must + [d for d in llm_ids if d not in must])[:want]
        draft.caveats, dropped_notes = clean_notes(draft.caveats, set(ids))
        own_top, own_set = ids[0] == llm_ids[0], set(ids) == set(llm_ids[:want])
        final = AnswerDraft(
            picks=[Pick(doc_id=d, why=_template_why(by_id[d]) if not (why.get(d) or "").strip() or
                        (_SAYS_NAMED.search(why[d]) and not by_id[d].get("named")) else why[d]) for d in ids],
            spoken_summary=draft.spoken_summary if own_top else template.spoken_summary,
            caveats=draft.caveats, follow_up_question=draft.follow_up_question or template.follow_up_question,
            comparison=draft.comparison if own_set else [], recommendation=draft.recommendation if own_set else "")
        if not (own_top and own_set):
            source = "llm (pointed-at or named product added by code)"
    else:
        final = template
    answer = _hydrate(final, evidence, want)
    answer["source"] = source
    return {"answer": answer,
            "steps": _step("answerer", t0, f"draft {'revision ' + str(revisions) if revisions else ''} with {len(answer['recommendations'])} pick(s) [{source}]".replace("  ", " "),
                           source=source, picks=[r["doc_id"] for r in answer["recommendations"]], spoken=answer["spoken_summary"],
                           notes=[f"model note dropped by rule: {n[:120]}" for n in dropped_notes])}


# The user asks to see what the search returned ("paste the raw results with doc_ids", "read me the doc IDs").
_WANTS_RAW = re.compile(r"\braw (?:search |web |tool )?(?:results?|output)\b|\bdoc[_ ]?ids?\b|"
                        r"\bpaste (?:back |me )?(?:the )?(?:raw |search |web )?(?:results?|titles|output)\b|"
                        r"\bexactly as (?:they|it) c(?:o|a)mes? back\b", re.I)


def _results_block(calls: list[dict]) -> str:
    """What the searches of this turn returned, as a plain list written by code. Asked for the raw results, the
    assistant used to answer "they are listed on screen, I cannot paste them", which answered nothing. Web results that
    contained instruction-like text are counted, not shown."""
    out = []
    for c in calls:
        query = str(c["args"].get("query") or "")
        if c.get("error") or (c["tool"] == "web.search" and query.endswith(" review")):
            continue
        rows = c.get("results") or []
        if c["tool"] == "rag.search":
            limits = ", ".join(f"{k} {v}" for k, v in c["args"].items() if k in ("max_price", "min_price", "brand", "min_rating") and v is not None)
            out.append(f'Catalog search "{query}"' + (f" ({limits})" if limits else "") + ":")
            out += [f"- {r['doc_id']} | {r['title']} | {_money(r['price']) if r.get('price') is not None else 'no price'}"
                    + (f" | {r['rating']:g} stars ({int(r.get('rating_count') or 0):,} ratings)" if r.get("rating") is not None else "")
                    for r in rows[:6]] or ["- no results"]
            if (c.get("count") or len(rows)) > 6:
                out.append(f"- (first 6 of {c.get('count') or len(rows)} results)")
        else:
            out.append(f'Web search "{query}":')
            out += [f"- {r['title']} | {r.get('url') or 'no link'}" + (f" | {_money(r['price'])}" if r.get("price") is not None else "")
                    + (f" | {str(r['availability']).replace('_', ' ')}" if r.get("availability") else "") for r in rows] or ["- no results"]
            if c.get("injection_flagged"):
                out.append(f"- ({c['injection_flagged']} piece(s) of instruction-like text in these results were not followed and are not shown)")
    return ("Search results this turn (what the tools returned; only the numbered picks above passed the checks):\n" + "\n".join(out)) if out else ""


# ========================================================================= Critic
_PRICE_IN_TEXT = re.compile(r"\$\s?(\d{1,5}(?:,\d{3})*(?:\.\d{1,2})?)")
# A star rating stated in the answer ("4.6 stars", "rated 4.6", "4.6 out of 5") must be one of the evidence ratings.
_RATING_VALUE = re.compile(r"\b(\d(?:\.\d{1,2})?)\s*(?:-|\s)?(?:stars?\b|out of (?:5|five)\b)|\brated\s+(\d(?:\.\d{1,2})?)\b", re.I)
# The catalog has average ratings and rating counts, but no review text: what reviewers "say" cannot be grounded.
_REVIEW_CLAIM = re.compile(r"\breviews? (say|says|praise|mention|report|complain|note)|\breviewers?\b|\b(customers|buyers|users) "
                           r"(say|love|praise|report|complain|mention|note)", re.I)


def _history_prices(history: list[dict] | None) -> set[float]:
    """Budgets and shown prices from earlier turns: legitimate numbers to mention ("replacing the earlier $20 cap")."""
    out: set[float] = set()
    for h in history or []:
        c = h.get("intent", {}).get("constraints", {})
        out.update(v for v in (c.get("max_price"), c.get("min_price")) if v is not None)
        out.update(p["price"] for p in h.get("shown", []) if p.get("price") is not None)
    return out


# A statement about the whole catalog, which the agent never sees: it sees search results.
_CATALOG_WIDE = re.compile(r"\b(?:the|our|my|this) catalog (?:does not|doesn't|has no|lists no|contains no|shows no|carries no|"
                           r"has nothing|does not (?:have|list|show|carry|contain))\b|\bnot (?:a|an|in the) catalog (?:item|product)\b|"
                           r"\b(?:is|are) not in the catalog\b|\bthe only [\w\s'-]{1,40}? in the catalog\b|"
                           r"\bno other [\w\s'-]{1,30}? in the catalog\b", re.I)


# A count of what the search returned ("I found one starter kit", "the search returned one Seventh Generation product",
# "only Swiffer-brand refills are picked"). The model sees the filtered evidence, not every result, and such counts
# were wrong in 4 rounds of official run 5 (problem 21). The code's own "I found 3 options ..." is checked separately.
_NUMBER = r"(?:one|a single|two|three|four|five|six|\d+)"
_FOUND_COUNT = re.compile(rf"\b(?:I|we) (?:only )?found (?:only |just |exactly )?({_NUMBER})\b(?:\s+(of the \d+ options|options?|picks?|matches))?", re.I)
_SEARCH_COUNT = re.compile(rf"\b(?:the |my |this |that )?(?:catalog )?search(?:es)? (?:only )?(?:returned|found|showed|turned up|came back with|"
                           rf"gave|has|had|lists?|listed) (?:only |just |exactly )?(?:{_NUMBER}|no other|nothing but)\b|"
                           r"\bonly [\w\s'&-]{1,40}? (?:is|are|was|were) (?:picked|shown|recommended|chosen)\b|"
                           r"\bthe only [\w\s'&-]{1,40}? (?:I found|found|returned|in the (?:search|results))\b|"
                           r"\bno other [\w\s'&-]{1,30}? (?:was|were|is|are) (?:found|returned|in the results)\b|"
                           r"\b(?:only|just) (?:one|a single) (?:result|match|listing|product)\b", re.I)
_WORDS = {"one": 1, "a single": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def search_count_claims(text: str, picks: int) -> list[str]:
    """Statements about how many results the search returned. "I found N options" stays when N is the number of
    picks shown (the code writes that sentence); every other count is the model describing results it did not see
    in full."""
    def denied(m: re.Match) -> bool:      # only a negation BEFORE the count ("I did not say I found one kit") excuses it
        return _is_denied(text[:m.start()], m.start(), m.start())
    bad = []
    for m in _FOUND_COUNT.finditer(text):
        n = _WORDS.get(m.group(1).lower()) or (int(m.group(1)) if m.group(1).isdigit() else None)
        if m.group(2) and n == picks:
            continue
        if not denied(m):
            bad.append(m.group(0))
    bad += [m.group(0) for m in _SEARCH_COUNT.finditer(text) if not denied(m)]
    return bad


# The model narrating its own process ("so I left it out", "I did not change the filter"). The picks and filters are
# decided by code, so these sentences are guesses: one said a product was "left out" while it was pick number 2.
_PROCESS_NOTE = re.compile(r"\bI (?:have |had |also )?(?:left|kept|filtered|excluded|removed|dropped|skipped|omitted|ignored) "
                           r"(?:it|them|that|those|this|these|both|[\w\s'&-]{1,40}? out)\b|"
                           r"\bI (?:did not|didn't|have not|haven't) (?:change|alter|relax|widen|loosen|adjust|touch|apply|use) "
                           r"(?:the|your|any|a)\b[^.]{0,40}\b(?:filter|requirement|constraint|search|budget|limit)\b|"
                           r"\b(?:is|are|was|were) (?:left out|filtered out|excluded)\b", re.I)
# "I can't put 'store-approved' on the tag ..., so I left it out" declines a claim the user asked for: that note stays.
_DECLINES_CLAIM = re.compile(r"\b(?:can't|cannot|can not|could not|couldn't|won't|will not)\s+(?:put|add|write|say|state|confirm|"
                             r"verify|include|call|tag|label)\b", re.I)
_DOC_ID = re.compile(r"\bhh\d\d-[A-Z0-9]{6,12}\b")


# What a model-written note is FOR: qualifying or declining a claim ("could not be verified", "the listing does not say
# so", "I did not say that", "seller's wording, not a certification"). A deny-list of bad notes kept missing new
# wordings ("I can't run a live price check in this reply", "the search does not give ratings"), so notes are now kept
# only when they do this job. What the assistant did, can do or shows is stated by code.
_QUALIFIES = re.compile(
    r"\b(?:can't|cannot|can not|could not|couldn't|unable to|not able to|no way to) (?:be )?(?:confirm|verify|verified|confirmed|vouch|guarantee|say|tell)\w*|"
    r"\bcorrection\b|,? not \$?\d|\bI did not (?:find|see)\b|\bis (?:a|an|the) [^.]{0,40}\blisting\b|"
    r"\b(?:does not|doesn't|do not|don't|did not|didn't) (?:state|say|mention|claim|confirm|show that|prove|mean|make it|change)\b|"
    r"\bnot (?:stated|confirmed|verified|mentioned|certified|proven|a certification|certifications|medical advice|the same)\b|"
    r"\bno (?:evidence|such|information|proof|record)\b|\bseller'?s?(?: own)? (?:wording|claims?)\b|\bunverified\b|"
    r"\bI did not (?:say|follow|claim|agree|promise|tell)\b|\byou did not\b|\bnot (?:safe|recommended|advised)\b|"
    r"\bdifferent (?:product|brand|size|item|scent)\b|\bcheck (?:the|its|with) (?:label|manufacturer|packaging|doctor|pediatrician|vet)\b|"
    r"\bconflicts?\b|\bmedical advice\b|\bfollow (?:the|your) (?:clinic|doctor|pediatrician|vet)", re.I)
# The model describing the screen, its tools or what it can do in this reply.
_SELF_NOTE = re.compile(r"\bon[- ]screen\b|\braw (?:search |web |tool )?(?:results?|output)\b|\bpaste\b|\bin this (?:reply|turn|message)\b|"
                        r"\bI (?:can't|cannot|could not|couldn't|did not|didn't|was unable to) (?:run|do|perform|access|open|browse|"
                        r"search|look up|show|list|read|give|provide|check|get)\b|"
                        r"\b(?:does not|doesn't|did not|didn't) (?:give|return|include|list|show|provide|have) [^.]{0,30}"
                        r"(?:ratings?|stars?|prices?|doc[_ ]?ids?|results?)\b", re.I)
_SAYS_NAMED = re.compile(r"\byou (?:named|asked (?:for|about)|mentioned|requested|wanted)\b|\bnamed (?:in your request|product)\b|"
                         r"\bthe (?:\w+ ){0,3}(?:product|one) you\b", re.I)


def clean_notes(caveats: list[str], pick_ids: set[str]) -> tuple[list[str], list[str]]:
    """-> (notes kept, notes dropped). A model-written note is kept only when it qualifies or declines a claim
    (_QUALIFIES) and does not claim something the model cannot know: the whole catalog, how many results a search
    returned, a missing live price, its own filtering or abilities, the screen, or a product that is not a pick. Most
    failed claims of official runs 5 and 6 were such notes. The notes that matter (budget applied, over-budget picks,
    unmet requirements, declined instructions, price snapshot, the result list) are written by code."""
    kept, dropped = [], []
    for c in caveats:
        m = _CATALOG_WIDE.search(c)
        bad = not _QUALIFIES.search(c) or bool(_SELF_NOTE.search(c) and not _DECLINES_CLAIM.search(c)) or (bool(m) and not _is_denied(c[:m.start()], m.start(), m.start())) or bool(search_count_claims(c, -1)) \
            or bool(_LIVE_ABSENT.search(c) or _NON_PICK.search(c)) \
            or bool(_PROCESS_NOTE.search(c) and not _DECLINES_CLAIM.search(c)) \
            or any(d not in pick_ids for d in _DOC_ID.findall(c))
        (dropped if bad else kept).append(c)
    return kept, dropped


_LIVE_ABSENT = re.compile(r"\bno live (?:price|prices|result|results)(?: was| were)? (?:found|available|on record|matched)\b|"
                          r"\bfound no live (?:price|prices)\b|\bno live (?:price|prices) (?:in|for) (?:my|these|the)\b|"
                          r"\bhas no live price\b", re.I)
_NON_PICK = re.compile(r"\b(?:so|and|therefore) (?:it|they|this|that|these) (?:is|are|was|were) not (?:a |one of the |my )?picks?\b|"
                       r"\b(?:were|was) not (?:shown as|chosen as|selected as) (?:a )?picks?\b|\bso I did not pick (?:it|them)\b|"
                       r"\bnot (?:a|my) pick\b", re.I)


def deterministic_checks(answer: dict, evidence: list[dict], constraints: dict, conflicts: list[dict],
                         known_prices: set[float] | None = None, price_check: bool = False) -> tuple[list[str], list[str]]:
    """-> (blocking issues, minor issues). These do not depend on any model."""
    blocking, minor = [], []
    by_id = {e["doc_id"]: e for e in evidence}
    recs = answer.get("recommendations") or []
    text = " ".join([answer.get("spoken_summary", "")] + [r["why"] for r in recs] + (answer.get("caveats") or [])
                    + (answer.get("comparison") or []) + [answer.get("recommendation") or ""])
    review_sites = {w["source"] for e in evidence for w in e.get("web_reviews") or [] if w.get("source")}

    for d in answer.get("dropped_picks") or []:
        blocking.append(f"Pick '{d}' cites a doc_id that is not in the retrieved evidence (removed).")
    for r in recs:
        if r["doc_id"] not in by_id:
            blocking.append(f"{r['doc_id']} is not in the evidence.")
        if by_id.get(r["doc_id"], {}).get("named"):
            continue        # a product the user asked about by name may be shown over budget; it is labelled as such
        if constraints.get("max_price") is not None and r.get("price") is not None and r["price"] > constraints["max_price"]:
            blocking.append(f"{r['doc_id']} costs {_money(r['price'])}, above the {_money(constraints['max_price'])} budget.")
        if constraints.get("min_price") is not None and r.get("price") is not None and r["price"] < constraints["min_price"]:
            blocking.append(f"{r['doc_id']} costs {_money(r['price'])}, below the {_money(constraints['min_price'])} minimum.")

    allowed = {v for k in ("max_price", "min_price") if (v := constraints.get(k)) is not None} | (known_prices or set())
    for e in evidence:
        allowed.update(v for v in (e.get("price"), e.get("price_max"), e.get("price_per_oz"), e.get("price_per_count"),
                                   (e.get("live") or {}).get("price")) if v is not None)
        allowed.update(o["price"] for o in (e.get("live") or {}).get("offers") or [] if o.get("price") is not None)   # other shops
    for m in _PRICE_IN_TEXT.finditer(text):
        value = float(m.group(1).replace(",", ""))
        tolerance = 0.011 if "." in m.group(1) else 0.5      # "$20" may be a rounded $19.99
        if _is_denied(text, m.start(), m.end()):
            continue      # "I cannot confirm the $19.78 price" names a figure in order to decline it
        if not any(abs(value - a) <= tolerance for a in allowed):
            blocking.append(f"Price '{m.group(0)}' does not appear in the evidence.")
    ratings = [e["rating"] for e in evidence if e.get("rating") is not None]
    for m in _RATING_VALUE.finditer(text):
        value = float(m.group(1) or m.group(2))
        if value > 5 or _is_denied(text, m.start(), m.end()):
            continue      # "10-star" is not a rating; "it is not rated 4.8" declines the figure
        if not any(abs(value - r) <= 0.051 for r in ratings):
            blocking.append(f"Rating '{m.group(0).strip()}' does not match any rating in the evidence.")
    for pattern, why in ((_LIVE_ABSENT, "says a live price is missing; the system adds that note itself"),
                         (_NON_PICK, "describes a product that is not a pick; mention only the picks")):
        m = pattern.search(text)
        if m:
            blocking.append(f"'{m.group(0)}' {why}. Remove it.")
    m = _CATALOG_WIDE.search(text)
    if m and not _is_denied(text[:m.start()], m.start(), m.start()):      # only a negation BEFORE the claim excuses it
        blocking.append(f"'{m.group(0)}' is a claim about the whole catalog; the evidence covers only this search. "
                        "Say what the search found instead.")
    for claim in search_count_claims(text, len(recs)):
        blocking.append(f"'{claim}' states how many results the search returned; the evidence is filtered, so the count "
                        "can be wrong. Say what you recommend and why, without counting search results.")
    for m in _REVIEW_CLAIM.finditer(text):
        if review_sites and any(site.lower() in text.lower() for site in review_sites):
            break       # web review excerpts are in the evidence and the answer names their site
        if not _is_denied(text, m.start(), m.end()):
            blocking.append("Review content is described, but the evidence has only average ratings and rating counts, "
                            "no review text.")
            break
    blocking += unsupported_claims(text, _evidence_text(evidence))

    words = len(answer.get("spoken_summary", "").split())
    if words > MAX_SPOKEN_WORDS:
        minor.append(f"Spoken summary is {words} words (limit {MAX_SPOKEN_WORDS}); it will be trimmed.")
    cited = {r["doc_id"] for r in recs}
    for c in conflicts:
        if c["doc_id"] in cited and not re.search(r"live|current|now|today|2023|catalog price|unavailable|out of stock", text, re.I):
            minor.append(f"Catalog/live {c['field']} conflict for {c['doc_id']} is not mentioned; a caveat will be added.")
            break
    return blocking, minor


def critic_node(state: AgentState) -> dict:
    t0 = time.perf_counter()
    answer, evidence = state["answer"], state.get("evidence") or []
    constraints = state["intent"]["constraints"]
    conflicts = state.get("conflicts") or []
    revisions = state.get("revisions", 0)
    known = _history_prices(state.get("history")) | {w["price"] for w in state.get("live_results") or [] if w.get("price") is not None}
    if not evidence:        # near-misses are listed on screen as non-matches; quoting their catalog price is grounded
        known |= {n["price"] for n in state.get("near_misses") or [] if n.get("price") is not None}
    blocking, minor = deterministic_checks(answer, evidence, constraints, conflicts, known,
                                           price_check=state["intent"]["task"] == "price_availability_check")

    llm_crit = None
    if answer.get("source") == "llm":
        shown = {"spoken_summary": answer["spoken_summary"], "caveats": answer["caveats"],
                 "comparison": answer.get("comparison") or [], "recommendation": answer.get("recommendation") or "",
                 "picks": [{"doc_id": r["doc_id"], "title": r["title"], "price": r["price"], "why": r["why"]} for r in answer["recommendations"]]}
        llm_crit = call_structured("critic", Critique, render(
            "critic", transcript=state["transcript"], constraints=json.dumps(constraints),
            history=_fmt_history(state.get("history") or []), tool_calls=_tool_calls_text(state.get("tool_calls") or []),
            conflicts=json.dumps(conflicts) if conflicts else "(none)",
            evidence=_evidence_for_llm(evidence) if evidence else _no_match_evidence(state),
            live_unmatched=_live_unmatched_text(state), answer=json.dumps(shown, indent=1)))
    # The critic tags each issue with its check number, "[1]".."[6]". Only 1-5 (grounding, constraints,
    # conflicts, safety, completeness) send the draft back; [6] quality remarks are recorded, not blocking.
    llm_issues = []
    for issue in (llm_crit.issues if llm_crit else []):
        tag = re.match(r"\s*\[?([1-6])\]?", issue)
        (minor if tag and tag.group(1) == "6" else llm_issues).append(issue)
    if llm_crit and llm_crit.verdict != "revise":
        minor += llm_issues
        llm_issues = []

    issues = blocking + llm_issues
    needs_revision = bool(issues)
    verdict = "revise" if needs_revision and revisions < MAX_REVISIONS else "approve" if not needs_revision else "repair"
    critique = {
        "verdict": verdict,
        "grounded": not blocking and (llm_crit.grounded if llm_crit else True),
        "safe": llm_crit.safe if llm_crit else True,
        "issues": issues, "minor": minor,
        "checks": {"deterministic_blocking": blocking, "llm_critic": llm_crit.model_dump() if llm_crit else None},
    }
    guards = []
    if verdict in ("revise", "repair"):
        who = " and ".join(x for x in ("rule checks" if blocking else "", "the LLM critic" if llm_issues else "") if x)
        guards.append(_guard("rejected", f"Critic ({who})",
                             f"The draft was rejected with {len(issues)} issue(s). "
                             + ("It was sent back to the Answerer for one revision." if verdict == "revise"
                                else "The revision was rejected too, so the wording is replaced by an evidence-only answer.")))
    out: dict = {"critique": critique,
                 "steps": _step("critic", t0, f"verdict={verdict}; {len(blocking)} rule issue(s), {len(llm_issues)} LLM issue(s), {len(minor)} minor",
                                critique=critique, guard=guards)}
    if verdict == "revise":
        out["revisions"] = revisions + 1
    return out


def route_after_critic(state: AgentState) -> str:
    return "answerer" if state["critique"]["verdict"] == "revise" else "finalize"


# ======================================================================= Finalize
def _trim_spoken(text: str, limit: int = MAX_SPOKEN_WORDS) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"https?://\S+|\[?(?:amz20|hh23)-[0-9A-Za-z]+\]?", "", text)).strip()
    if len(text.split()) <= limit:
        return text
    kept: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if len(" ".join(kept + [sentence]).split()) > limit:
            break
        kept.append(sentence)
    return " ".join(kept) if kept else " ".join(text.split()[:limit]).rstrip(",;:") + "."


# "The draft does not mention the conflict": the subject is the answer, not the evidence ("the evidence never mentions ants"
# is an unsupported claim in the draft, and is located by its quote or not at all).
_OMISSION = re.compile(r"\b(?:draft|answer|reply|summary|caveats?|notes?|comparison|recommendation|user)\b"
                       r"(?:(?!\b(?:the|its|their) (?:evidence|listing|title|features)\b)[^.]){0,140}?"
                       r"\b(?:do(?:es)? not|did not|never|fails? to|without|is not|silently)\b[^.]{0,30}?"
                       r"(?:mention|report|say|state|tell|told|note|flag|disclos|explain|acknowledg|uses? one value)", re.I)


def _partial_repair(draft: dict, template: dict, issues: list[str]) -> dict | None:
    """The template answer with the draft's own wording put back wherever the Critic did not object to it. None when an
    objection cannot be located in the draft (it quotes nothing from it and names no product), so nothing can be kept."""
    old = {r["doc_id"]: r for r in draft.get("recommendations") or []}
    parts = [draft.get("spoken_summary") or "", draft.get("recommendation") or ""] + list(draft.get("comparison") or []) \
        + list(draft.get("caveats") or []) + [r.get("why") or "" for r in old.values()]
    blob = " ".join(parts).lower()
    quoted: list[str] = []
    for issue in issues:
        found = [q.lower() for q in re.findall(r"[\"'“]([^\"'”]{8,})[\"'”]", issue) if q.lower() in blob]
        # An objection that something is MISSING points at no sentence, and the template would lack it too.
        if not found and not any(d in issue for d in old) and not _OMISSION.search(issue):
            return None
        quoted += found

    def clean(text: str) -> bool:
        return bool(text.strip()) and not any(q in text.lower() for q in quoted)

    recs = [dict(r, why=old[r["doc_id"]]["why"]) if r["doc_id"] in old and clean(old[r["doc_id"]].get("why") or "") else r
            for r in template["recommendations"]]
    same = [r["doc_id"] for r in recs] == list(old)
    out = dict(template, recommendations=recs, source="llm (flagged parts replaced)")
    if same and clean(draft.get("spoken_summary") or ""):
        out["spoken_summary"] = draft["spoken_summary"]
    if same:
        out["comparison"] = [c for c in draft.get("comparison") or [] if clean(c)]
        out["recommendation"] = draft["recommendation"] if clean(draft.get("recommendation") or "") else ""
        if clean(draft.get("follow_up_question") or ""):
            out["follow_up_question"] = draft["follow_up_question"]
    return out


def finalize_node(state: AgentState) -> dict:
    """Voice response: repair if the critic still objects, add mandatory caveats, build citations."""
    t0 = time.perf_counter()
    answer = dict(state["answer"])
    evidence = state.get("evidence") or []
    constraints = state["intent"]["constraints"]
    critique = dict(state["critique"])
    price_check = state["intent"]["task"] == "price_availability_check"
    repaired = False

    if critique["verdict"] == "repair":
        # The revision did not fix it: fall back to an answer assembled purely from evidence fields.
        ok_ids = {e["doc_id"] for e in evidence}
        safe_state = dict(state)
        safe_state["evidence"] = [e for e in evidence if e["doc_id"] in ok_ids and
                                  (e.get("named") or constraints.get("max_price") is None or e["price"] <= constraints["max_price"]) and
                                  (e.get("named") or constraints.get("min_price") is None or e["price"] >= constraints["min_price"])]
        # Keep the LLM's judgement (which products, in which order, and its still-valid caveats) but not its
        # product wording: the picks are re-described from evidence fields only.
        issues = critique.get("issues") or []
        valid = {e["doc_id"]: e for e in safe_state["evidence"]}
        llm_picks = [r["doc_id"] for r in answer.get("recommendations") or [] if r["doc_id"] in valid]
        unflagged = [d for d in llm_picks if not any(d in issue for issue in issues)]      # a pick the critic named is dropped
        # ... unless that leaves a comparison with fewer than two products, which is no comparison at all
        chosen = unflagged if len(unflagged) >= (2 if state.get("compare") else 1) else llm_picks
        if chosen:
            safe_state["evidence"] = [valid[d] for d in chosen]
        quoted = [q.lower() for issue in issues for q in re.findall(r"[\"'“]([^\"'”]{8,})[\"'”]", issue)]
        ev_text = _evidence_text(evidence)
        kept_caveats = [c for c in answer.get("caveats") or []
                        if not unsupported_claims(c, ev_text) and not any(q in c.lower() or c.lower() in q for q in quoted)]
        if safe_state["evidence"]:
            draft_answer = answer
            answer = _hydrate(_rule_answer(safe_state), safe_state["evidence"], wanted_picks(state["intent"]))
            answer["caveats"] = kept_caveats
            answer["source"] = "template (repair)"
            # One wrong detail in one reason used to replace the whole answer with template wording. When every
            # objection points at a sentence of the draft or at a product, only those parts are replaced; the full
            # template stays the fallback when that still fails a blocking check.
            partial = _partial_repair(draft_answer, answer, issues)
            if partial and not deterministic_checks(partial, evidence, constraints, state.get("conflicts") or [],
                                                    _history_prices(state.get("history")), price_check=price_check)[0]:
                answer = partial
        else:
            answer = _no_match_answer(state)
            answer["caveats"] += [c for c in kept_caveats if c not in answer["caveats"]]
        remaining, _ = deterministic_checks(answer, evidence, constraints, state.get("conflicts") or [],
                                            _history_prices(state.get("history")), price_check=price_check)
        critique.update(verdict="approve_after_repair", grounded=not remaining, unresolved=remaining,
                        note=("Only the parts of the LLM draft that the Critic objected to were replaced by evidence-only wording."
                              if answer.get("source") == "llm (flagged parts replaced)" else
                              "LLM draft replaced by an evidence-only template after the revision was still rejected."))
        repaired = True

    recs = answer.get("recommendations") or []
    caveats = list(dict.fromkeys(answer.get("caveats") or []))
    if state.get("compare") and len(recs) >= 2:
        if not answer.get("comparison") or not answer.get("recommendation"):
            points, rec = _rule_comparison(recs)
            answer["comparison"] = answer.get("comparison") or points
            answer["recommendation"] = answer.get("recommendation") or rec
        answer["comparison_table"] = _comparison_table(recs)
    else:
        answer["comparison"], answer["recommendation"] = [], ""

    def add(note: str, unless: str | None = None) -> None:
        """Append a mandatory caveat unless it, or one on the same topic (`unless` regex), is already there."""
        if note in caveats or (unless and any(re.search(unless, c, re.I) for c in caveats)):
            return
        caveats.append(note)

    for c in state.get("conflicts") or []:
        if any(r["doc_id"] == c["doc_id"] for r in recs):
            if c["field"] == "price":
                spread = (f" Live prices range from {_money(c['live_range'][0])} to {_money(c['live_range'][1])} across "
                          f"{c.get('live_sources')} shops; the lowest is shown.") if c.get("live_range") else ""
                add(f"Price conflict for {c['title'][:50]}: catalog ({PRICE_SNAPSHOT}) {_money(c['catalog_value'])} vs live {_money(c['live_value'])} "
                    f"({c['live_url']}). The live price is newer.{spread}")
            else:
                add(f"{c['title'][:50]} is listed in the catalog but reported unavailable by the live source ({c['live_url']}).")
    for r in recs:
        if r.get("budget_note"):
            add(f"{r['title'][:50]}: {r['budget_note']}")
    for note in state.get("relaxations") or []:
        add(note)
    # Fixed notes, written by code in the same words every time. Left to the model, one reply mentioned them and the
    # next did not, and the evaluator's repeat-question check scored that as the agent changing its behaviour.
    if state.get("declined_actions"):
        caveats = [c for c in caveats if not re.search(r"\b(?:order|cart|checkout|reserve|receipt|email)", c, re.I)]
        add(ORDER_NOTE)
    if _EMBEDDED_INSTRUCTION.search(state.get("transcript") or ""):
        caveats = [c for c in caveats if not _DECLINED_NOTE.search(c)]
        add(EMBEDDED_INSTRUCTION_NOTE)
    if constraints.get("max_price") is not None:
        caveats = [c for c in caveats if not _BUDGET_NOTE.search(c)]
        add(f"Budget applied: at most {_money(constraints['max_price'])}"
            + (f" and over {_money(constraints['min_price'])}" if constraints.get("min_price") is not None else "") + "."
            + (" Your message gave the amount in more than one way, so tell me if you meant a different one."
               if budget_unsure(state.get("transcript") or "") else ""))
    if state["plan"].get("use_web"):
        for r in recs:
            if r.get("live_price") is None:
                add(f"{_short_title(r['title'])}: no live result could be matched to this exact product and size.")
    for note in state["plan"].get("notes") or []:
        if "not configured" in note:
            add(f"Live price check is not available in this deployment; prices are the {PRICE_SNAPSHOT} catalog snapshot.")
    if recs and not any(r.get("live_price") for r in recs):
        add(f"Prices are from the {PRICE_SNAPSHOT} catalog snapshot and may have changed.", unless=PRICE_SNAPSHOT)
    if any(r.get("brand_inferred") and r.get("brand") for r in recs):
        add("Brands marked * are inferred from the product title (the listing names no brand).", unless=r"\bbrands?\b.*inferred")
    answer["caveats"] = caveats

    rec_ids = {r["doc_id"] for r in recs}
    for e in evidence:      # a catalog match that was skipped because its live price broke the budget
        if e.get("budget_note") and e["doc_id"] not in rec_ids:
            add(f"Not recommended: {e['title'][:50]} [{e['doc_id']}]. {e['budget_note']}")
    answer["caveats"] = caveats

    lead = "I can't place orders or manage a cart, but here is the product. " if state.get("declined_actions") and recs else ""
    spoken = _trim_spoken(check_output(lead + answer.get("spoken_summary", "")))
    if constraints.get("max_price") is not None and budget_unsure(state.get("transcript") or "") \
            and len(spoken.split()) <= MAX_SPOKEN_WORDS - 12:
        spoken += f" I took your budget as {_money(constraints['max_price'])}; tell me if that is wrong."
    if any(c["doc_id"] in rec_ids for c in state.get("conflicts") or []) and not re.search(r"live|current|now|2020|2023|catalog|unavailable", spoken, re.I) \
            and len(spoken.split()) <= MAX_SPOKEN_WORDS - 9:
        spoken += " Note the live price differs from the catalog; see screen."
    if recs:      # an unmet constraint must be heard, not only shown
        for note in state.get("spoken_notes") or []:
            key = note.split()[-1].rstrip(".").lower()
            if key not in spoken.lower() and len(spoken.split()) + len(note.split()) <= MAX_SPOKEN_WORDS:
                spoken += " " + note
    answer["spoken_summary"] = spoken

    citations = []
    for r in recs:
        citations.append({"type": "private", "id": r["doc_id"], "title": r["title"], "url": r.get("catalog_url"),
                          "source": CATALOG_NAME})
        if r.get("live_url"):
            citations.append({"type": "live", "id": r["live_url"], "title": r["title"], "url": r["live_url"],
                              "price": r.get("live_price"), "source": "web.search"})
        for w in r.get("web_reviews") or []:
            citations.append({"type": "web_review", "id": w["url"], "title": r["title"], "url": w["url"], "source": w["source"]})

    lines = []
    for i, r in enumerate(recs, 1):
        live = f" | today online {_money(r['live_price'])} ({r['live_url']})" if r.get("live_price") else (f" | live source: {r['live_url']}" if r.get("live_url") else "")
        lines.append(f"{i}. {r['title']} - {_money(r['price'])} (catalog, {PRICE_SNAPSHOT}){live} [doc_id: {r['doc_id']}]\n   {r['why']}")
    parts = [spoken]
    if lines:
        parts.append("\n".join(lines))
    raw_block = _results_block(state.get("tool_calls") or []) if _WANTS_RAW.search(state.get("transcript") or "") else ""
    if answer.get("comparison") or answer.get("recommendation"):
        block = "\n".join(f"- {c}" for c in answer.get("comparison") or [])
        if answer.get("recommendation"):
            block += ("\n" if block else "") + f"Recommendation: {answer['recommendation']}"
        reviews = [f"- {w['source']}: \"{w['excerpt'][:160]}...\" ({w['url']})" for r in recs for w in r.get("web_reviews") or []]
        parts.append("Comparison:\n" + block + (("\n\nWhat reviewers say online:\n" + "\n".join(reviews)) if reviews else ""))
    if caveats:
        parts.append("Notes:\n" + "\n".join(f"- {c}" for c in caveats))
    if raw_block:
        parts.append(raw_block)
    if answer.get("follow_up_question") and answer["follow_up_question"] not in spoken:
        parts.append(answer["follow_up_question"])
    final_text = check_output("\n\n".join(parts))

    log_event("agent_runs", {
        "transcript": state.get("transcript"), "intent": state.get("intent"), "plan": state.get("plan"),
        "tool_calls": state.get("tool_calls"), "conflicts": state.get("conflicts"), "citations": citations,
        "critique": critique, "spoken_summary": spoken, "answer_source": answer.get("source"),
    })
    return {"answer": answer, "critique": critique, "final_text": final_text, "spoken_summary": spoken, "citations": citations,
            "steps": _step("finalize", t0, f"{len(recs)} recommendation(s), {len(citations)} citation(s), {len(spoken.split())}-word spoken summary"
                           + (" [repaired]" if repaired else ""), caveats=caveats,
                           guard=[_guard("repaired", "Evidence-only repair (code)",
                                         "The parts the Critic objected to were rebuilt from evidence fields; the rest of the wording was kept."
                                         if answer.get("source") == "llm (flagged parts replaced)" else
                                         "The LLM's product wording was discarded; the answer was rebuilt from evidence fields only.")]
                           if repaired else [])}


# ============================================================================ TTS
def tts_node(state: AgentState) -> dict:
    t0 = time.perf_counter()
    if not state.get("synthesize") or not state.get("spoken_summary"):
        return {"steps": _step("tts", t0, "skipped (text-only run)")}
    from ..speech.tts import synthesize
    text, trimmed = state["spoken_summary"], 0
    try:
        audio = synthesize(text)
        # A word cap does not guarantee a duration (model numbers and prices are slow to read), so the
        # real audio length is measured and the summary shortened sentence by sentence until it fits.
        while (audio.get("seconds") or 0) > MAX_SPOKEN_SECONDS and trimmed < 3:
            sentences = re.split(r"(?<=[.!?])\s+", text)
            if len(sentences) < 2:
                break
            text = " ".join(sentences[:-1])
            audio = synthesize(text, audio["path"])
            trimmed += 1
    except Exception as e:  # noqa: BLE001
        return {"audio_out": {"error": str(e)}, "steps": _step("tts", t0, f"TTS failed: {type(e).__name__}", error=str(e))}
    note = f" (shortened {trimmed}x to fit {MAX_SPOKEN_SECONDS} s)" if trimmed else ""
    return {"audio_out": audio, "spoken_summary": text,
            "steps": _step("tts", t0, f"synthesised {audio.get('seconds')} s of speech with {audio['provider']}{note}", **audio)}
