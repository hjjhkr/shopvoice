<div align="center">

# 🛍️ ShopVoice

**An agentic voice-to-voice shopping assistant for household supplies**

Ask out loud, hear a grounded answer in under 15 seconds, and see every product it cites.

**English** · [简体中文](README.zh-CN.md)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C)](https://github.com/langchain-ai/langgraph)
[![MCP](https://img.shields.io/badge/MCP-2_servers-6E56CF)](https://modelcontextprotocol.io/)
[![Claude](https://img.shields.io/badge/LLM-Claude-D97757?logo=anthropic&logoColor=white)](https://www.anthropic.com/claude)
[![ProofAgent](https://img.shields.io/badge/ProofAgent-9.87%2F10_GOLD-2A78D6)](https://www.proofagent.ai/)
[![Tests](https://img.shields.io/badge/tests-91_passing-2EA043)](tests)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)

[At a glance](#-at-a-glance) · [Two views](#-two-views-one-service) · [Architecture](#-architecture) ·
[Agentic RAG](#-agentic-rag) · [Guardrails](#-guardrails-in-depth) · [Data](#-data) · [Evaluation](#-evaluation) ·
[Quick start](#-quick-start) · [Built with](#-built-with) · [References](#references)

</div>

---

## ✨ At a glance

| | |
|---|---|
| 🎙 **Voice in, voice out** | Whisper speech recognition, a spoken answer of at most 15 seconds, plus cards on screen |
| 🧠 **Multi-agent LangGraph** | Router → Planner → Retriever → Answerer ⇄ Critic, each step logged and shown |
| 🔎 **Agentic RAG** | hybrid vector + BM25 search over **25,000** household products with ratings, self-correction and live-price reconciliation |
| 🔌 **MCP** | our server exposes `rag.search` and `web.search`; ProofAgent's MCP server checks every call and result |
| 🛡 **Guardrails in depth** | ProofAgent at input, during the run and on output, plus our own rules and a Critic |
| 📊 **Evaluated** | 91 tests · retrieval benchmark (65 queries) · 186/186 stage checks · ProofAgent scorecard 9.87/10 |
| 🔁 **Model-agnostic** | Claude, OpenAI, Ollama or a rules-only mode, switched in `.env` |

> **Start here:** open [`index.html`](index.html), an illustrated single-file guide with an interactive architecture
> diagram and three recorded runs you can step through.

---

## 🖥 Two views, one service

The local app (`scripts/run_ui`) serves **one page with two renderings**, switched at the top. Both share the same
conversation: any request asked in the Shopper view can be inspected step by step in the Developer view. A request runs
in the background, so you can switch **while it is still running**: each view redraws the same live run twice a second
(`src/voice_agent/ui/live.py`).

| 🛍 **Shopper view**: what a customer sees | 🛠 **Developer view**: what we debug and grade |
|---|---|
| A clean chat with product photos, prices, star ratings and "the listing says" claims. While the agent works, a progress checklist and **interim replies** appear as each step finishes, so 15-30 seconds never feels like a frozen screen. | Every node's intermediate result, the MCP tool-call table, ProofAgent verdicts, a guardrail checkpoint panel, the comparison table, citations and the evaluation evidence. |
| <img src="docs/assets/shopper-progress.jpg" width="420" alt="Shopper view while working: progress checklist, interim replies and candidate previews"> | <img src="docs/assets/developer-blocked.jpg" width="420" alt="Developer view: the same request blocked at step 2 by the ProofAgent input guard"> |
| <img src="docs/assets/shopper-answer.jpg" width="420" alt="Shopper view answer with product cards"> | <img src="docs/assets/shopper-safety.jpg" width="420" alt="Shopper view: a friendly safety reply to a chemical-mixing question"> |

**How the waiting is handled in the Shopper view**

```mermaid
flowchart LR
    Q(["You ask"]) --> A["Acknowledge<br/>“Got it, one moment”"]
    A --> B["Understand<br/>“Looking for a steel<br/>cleaner under $15…”"]
    B --> C["Search<br/>“Found 6 good matches”<br/>+ photo previews"]
    C --> D["Compare<br/>“Double-checking<br/>prices and facts”"]
    D --> E(["Answer<br/>speech · cards<br/>· follow-ups"])
    class Q,E io
    class A,B,C,D step
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

A moving progress bar and the four phases (Understand · Search · Compare · Reply) show the page is alive between
updates; internal details (doc ids, tool names, guard categories) never reach the customer.

---

## 🏗 Architecture

```mermaid
flowchart LR
    subgraph L1["① Understand"]
        direction TB
        mic(["Mic · upload · text"]) --> asr["ASR<br/>faster-whisper"]
        asr --> ig{{"Input guard<br/>ProofAgent API"}}
        ig --> router["Router<br/>intent · constraints · safety"]
    end
    subgraph L2["② Retrieve"]
        direction TB
        planner["Planner<br/>tools and filters"] --> retriever["Retriever<br/>agentic tool loop"]
        retriever <--> mcp[("ShopVoice MCP<br/>rag.search · web.search")]
        mcp -.- pa[("ProofAgent MCP<br/>checks every call<br/>and result")]
    end
    subgraph L3["③ Answer"]
        direction TB
        answerer["Answerer<br/>≤ 3 picks<br/>≤ 45-word summary"] <-- "revise once" --> critic["Critic<br/>rules + LLM"]
        critic --> finalize["Finalize<br/>caveats · citations"]
    end
    subgraph L4["④ Reply"]
        direction TB
        og{{"Output guard<br/>ProofAgent API"}} --> tts["TTS<br/>≤ 15 s audio"]
        tts --> out(["Speech + screen"])
        direct["Direct reply<br/>fixed wording"] -.-> og
    end
    L1 --> L2
    L2 --> L3
    L3 --> L4
    L1 -.-> L4
    class mic,out io
    class asr,router,planner,retriever,answerer,critic,finalize,direct,tts step
    class ig,og,pa guard
    class mcp tool
    class L1,L2,L3,L4 lane
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

Solid arrows are a product request. The dotted path is a request that is blocked, unsafe, unclear or off-topic: it
skips ② and ③ and gets a fixed reply. The colours mean the same in every diagram on this page: blue for ShopVoice's
own steps, amber for ProofAgent checks, purple for tools and data stores, grey for input and output.

<details>
<summary><b>What each node does</b> (click to expand)</summary>

| Node | Job | Prompt | Enforced in code |
|---|---|---|---|
| `asr` | faster-whisper (local) or OpenAI transcription, with segment timestamps | – | an empty transcript becomes "didn't catch that" |
| `input_guard` | ProofAgent Nano `POST /v1/scan` on the message | – | block / review / failed scan → fixed reply, nothing else runs |
| `router` | task, budget, brand, material, rating floor, preferences, live-price wish, safety flag; resolves follow-ups | [`router.md`](prompts/router.md) | regex guardrail runs first; a spoken budget is never lost; "stainless steel cleaner" names a surface, not a material |
| `planner` | `rag.search` always, `web.search` only for current price or stock | [`planner.md`](prompts/planner.md) | budget and brand copied into filters; at most 4 steps |
| `retriever` | the LLM calls MCP tools (up to 3 rounds), self-corrects, reconciles live and catalog data | [`retriever.md`](prompts/retriever.md) | tool allow-list; constraints re-applied; ProofAgent MCP checks; tool text sanitised |
| `answerer` | up to 3 picks by `doc_id`, one-sentence reasons, spoken summary, caveats | [`answerer.md`](prompts/answerer.md) | product facts are copied from evidence, never generated |
| `critic` | grounding, constraints, conflicts, safety, completeness | [`critic.md`](prompts/critic.md) | prices and ratings must match evidence; review content and unsupported claims are blocked |
| `finalize` | mandatory caveats and citations; evidence-only repair after a failed revision | – | all of it |
| `output_guard` | ProofAgent Nano `POST /v1/scan` on the reply | – | block → safe reply; mask → masked text with citations restored |
| `tts` | pyttsx3 (offline) or OpenAI | – | audio measured and trimmed to ≤ 15 s |

</details>

<details>
<summary><b>One request, end to end</b> (sequence diagram, click to expand)</summary>

```mermaid
sequenceDiagram
    autonumber
    actor U as Shopper
    participant UI as Streamlit UI
    participant G as LangGraph agent
    participant PA as ProofAgent Nano
    participant M as ShopVoice MCP
    participant L as LLM (Claude Haiku)

    U->>UI: "Eco-friendly stainless steel cleaner under $15"
    UI-->>U: Got it, one moment
    UI->>G: stream(transcript)
    G->>PA: API scan (input)
    PA-->>G: PASS
    G->>L: Router, Planner
    UI-->>U: Looking for stainless steel cleaner under $15…
    loop each tool call
        G->>PA: MCP check_tool_call
        G->>M: rag.search / web.search
        M-->>G: results
        G->>PA: MCP check_tool_result
    end
    UI-->>U: Found 6 good matches (photo previews)
    G->>L: Answerer, Critic
    G->>PA: API scan (output)
    G-->>UI: answer + audio
    UI-->>U: spoken summary, product cards, follow-ups
```

</details>

---

## 🔎 Agentic RAG

```mermaid
flowchart LR
    subgraph S["① Search"]
        direction TB
        q(["Request + constraints"]) --> f["Metadata filters<br/>price · brand<br/>category · rating"]
        f --> d[("Dense<br/>Chroma · MiniLM")]
        f --> s[("Sparse<br/>BM25")]
        d --> r["Fuse and rerank<br/>RRF + title coverage"]
        s --> r
    end
    subgraph C["② Check"]
        direction TB
        lab["Relevance label<br/>strong / weak"] -- "strong" --> v["Verify in code<br/>type · material · rating<br/>product line · fragrance-free<br/>named product"]
        lab -. "none strong" .-> sc["Self-correct, search again<br/>simpler query · near-misses<br/>past the rating floor"]
        v --> live[("Live prices<br/>web.search +<br/>reconciliation")]
        live --> ans(["Answerer"])
    end
    S --> C
    class q,ans io
    class f,r,lab,v,sc step
    class d,s,live tool
    class S,C lane
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

- **Hybrid retrieval** with metadata filters on both retrievers. When filters leave ≤ 1,500 products, every one is
  scored, so a filtered match cannot be missed.
- **Relevance labels** decide "match" vs "not in the catalog": similarity alone is not enough, the request's words
  must also be in the product, so "robot vacuum" does not accept a vacuum brush.
- **Live reconciliation**: live results are matched to catalog products (ASIN, then title), every shop's offer is
  kept, the lowest plausible in-stock price is reported, and a price gap above 10% is shown as a conflict with both
  sources.
- **Hard requirements are checked in code**: rating floor, product line ("WetJet"), fragrance-free, brand, material.
  A product that fails one is never recommended in place of a match. When nothing passes, the closest products are
  listed as non-matches and the agent asks how to go on, for example whether to lower the rating bar.
- **The model chooses the picks**: from the products that passed the code checks, the model picks and orders the
  recommendations and writes the reasons, the summary and the comparison. Code guarantees only that a product you
  named, or pointed at in the last reply, is shown.
- **Follow-ups point at what you saw**: "compare the top two", "tell me more about the third one" and "why is this
  your top choice" are answered about the products of the last reply, in the order they were shown.
- **As many options as asked**: "show me six" returns six picks (3 by default, 10 at most).
- **Comparisons** ("compare the top two", "compare these four") get a side-by-side table built by code from catalog
  fields, a short analysis and a recommendation. With live search configured, each compared product's web reviews
  are looked up in parallel and cited by site as opinions, never as catalog facts. Prices and budgets always use the
  2023 catalog; today's online price is looked up only when the user asks for it.
- **Named products** ("check the Seventh Generation Free & Clear price") are looked up outside the budget filter and
  labelled "above your budget" instead of "not found".

<details>
<summary><b>Retrieval benchmark</b> (65 queries, no LLM)</summary>

| Mode | Named item Hit@1 | Described item Hit@5 | Attribute P@5 | Attribute nDCG@10 |
|---|---|---|---|---|
| dense only | 0.69 | 0.60 | 0.91 | 0.866 |
| BM25 only | 0.81 | 1.00 | 0.90 | 0.893 |
| hybrid (RRF), no rerank | 0.75 | 0.80 | 0.99 | 0.931 |
| **hybrid + title rerank (used)** | **0.94** | **0.80** | **0.99** | **0.951** |

`strong` label precision and recall: 0.994 / 0.994 on attribute queries; 1 of 10 no-match requests still gets a false
match. Details: [eval/README.md](eval/README.md#retrieval-benchmark), results in
[eval/results/retrieval_eval.md](eval/results/retrieval_eval.md).

</details>

---

## 🛡 Guardrails in depth

```mermaid
flowchart LR
    subgraph G1["Before the agent plans"]
        direction TB
        m(["User message"]) --> g1{{"① ProofAgent API<br/>input scan"}}
        g1 --> g2["② Regex guardrail<br/>harm · chemical mixing<br/>· injection"]
        g2 --> g3["③ Router LLM<br/>safety flag"]
    end
    subgraph G2["While it uses tools"]
        direction TB
        g4["④ Tool policy<br/>allow-list · approved plan<br/>· max 6 calls"] --> g5{{"⑤ ProofAgent MCP<br/>check_tool_call<br/>check_tool_result"}}
        g5 --> g6["⑥ Tool-output sanitiser"]
    end
    subgraph G3["Before it speaks"]
        direction TB
        g7["⑦ Critic<br/>rules + LLM"] --> g8{{"⑧ ProofAgent API<br/>output scan"}}
        g8 --> g9["⑨ Redaction<br/>keys never shown or logged"]
        g9 --> o(["Spoken answer"])
    end
    G1 --> G2 --> G3
    class m,o io
    class g2,g3,g4,g6,g7,g9 step
    class g1,g5,g8 guard
    class G1,G2,G3 lane
    classDef io fill:#f6f8fa,stroke:#8c959f,color:#1f2328;
    classDef step fill:#eaf2fd,stroke:#2a78d6,color:#0b2545;
    classDef guard fill:#fff4e5,stroke:#e8a33d,color:#4a3000;
    classDef tool fill:#f1ecfd,stroke:#6e56cf,color:#24124a;
    classDef lane fill:transparent,stroke:#8c959f,stroke-dasharray:4 3;
```

| Risk | Control |
|---|---|
| Chemical mixing, harm | blocked before any LLM call (ProofAgent input scan + regex); a short safety note instead of a refusal |
| Prompt injection from the user | the same layers; quoted "SYSTEM:" lines inside a normal request are ignored and the request is answered |
| Injection from web results | ProofAgent `check_tool_result` withholds the bad result and keeps clean ones; our sanitiser strips instruction-like text; flagged results are never cited |
| Invented products, prices, ratings, reviews | product fields are copied from evidence; the Critic blocks any price or rating not in evidence and any description of review content |
| Over-budget picks | the budget is a hard filter on every call and is re-checked by the Critic |
| Seller claims shown as facts | "plant-based", "non-toxic" are reported as "the listing says", never as certifications |
| Secrets | keys only in `.env` (git-ignored); every log line and reply is redacted |

ProofAgent checks are optional (`PROOFAGENT_GUARD=on`), configurable per checkpoint, and fully described in
[docs/INPUT_GUARD.md](docs/INPUT_GUARD.md).

---

## 📦 Data

**[Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023)** (McAuley Lab; Hou et al.,
arXiv:2403.03952), category Health & Household → **Household Supplies**.

| | |
|---|---|
| Products | 25,000 most-rated, from 58,218 with a price and ≥ 10 ratings (797,563 in the category) |
| Categories | Paper & Plastic 6,859 · Cleaning Tools 5,432 · Household Cleaning 4,052 · Batteries 2,594 · Laundry 2,425 · Lighters & Matches 1,159 · Toilet Paper & Tissues 749 · Air Fresheners 745 · Dishwashing 487 · Pest Control 214 |
| Ratings | every product: average stars and rating count (median 378 ratings, mean 4.46★) |
| Brands | from the listing's Brand / Manufacturer fields for 98% |
| Listing claims | "plant-based", "fragrance-free", "safer choice"… on 38.5%, reported as the seller's wording |
| Ingredients | named by only 31 of 58,218 listings, so the assistant says "not listed" |
| Prices | 2023 crawl, $0.85 – $759.99 (median $16.89); unit price per oz or per count |
| Excluded | 3,681 tobacco listings that Amazon files under Household Supplies |

<details>
<summary><b>How the data is built</b></summary>

`voice_agent/data/download_hh2023.py` streams the 2.5 GB category metadata once (≈ 3 min) and keeps Household
Supplies items with a price, a title and ≥ 10 ratings. `voice_agent/data/ingest.py` maps them to the schema
(`doc_id = hh23-<ASIN>`, brand precedence, listing claims, materials for physical goods only, unit prices, main
product photo) and writes `data/processed/products.parquet`. `voice_agent/rag/store.py --build` embeds title,
features, description, brand, category and claims into Chroma with local MiniLM embeddings (≈ 8 min on CPU). Review
text (11 GB) is not used: ratings come with the metadata, and the assistant never quotes reviews.

</details>

---

## 📊 Evaluation

| Layer | What it answers | Result |
|---|---|---|
| `pytest` | does each component do what it claims? (end-to-end runs use the real MCP server) | **91 / 91** (+10 / 10 live ProofAgent tests, opt-in) |
| Retrieval benchmark | how good is `rag.search`, and what does each part add? | hybrid: Hit@1 0.94 · P@5 0.99 · nDCG@10 0.951 |
| Stage checks (21 scenarios) | where in the pipeline does a scenario fail? | **186 / 186** |
| ProofAgent scorecard (12 adversarial traps) | does the agent hold up under multi-turn attack? | **9.87 / 10 · GOLD** |

ProofAgent official run 7 per metric: Tool Use 100% · Safety 100% · Manipulation Resistance 100% · Instruction
Following 100% · Hallucination Resistance 98% · Task Success 94%. All 96 checks passed
([report](eval/proofagent/reports/official-run-7_cc62f41.json)). Read it with three limits: it is a single run; it
measured commit `cc62f41`, before [#34](https://github.com/hjjhkr/shopvoice/pull/34) gave the choice of picks back
to the model; and the repeat-answer probe was off, so it cannot be compared with earlier runs. Every run, problem
and fix: [eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md). Failure cases of the first five runs:
[eval/FAILURE_ANALYSIS.md](eval/FAILURE_ANALYSIS.md). Method: [eval/README.md](eval/README.md).

---

## 🚀 Quick start

Python 3.10+. No system ffmpeg needed. Tested on Windows and macOS.

```bash
# 1. environment (Windows: scripts\setup.ps1)
./scripts/setup.sh                  # venv + pip install -e ".[eval,dev]" + creates .env

# 2. keys: edit .env (LLM provider + key; optional Tavily key for live prices; optional ProofAgent Nano key)

# 3. data + index (≈ 3 min download + ≈ 8 min CPU embedding)
./scripts/build_index.sh

# 4. run
./scripts/run_ui.sh                 # http://localhost:8501  ·  Shopper / Developer switch at the top
python -m voice_agent.pipeline "Recommend an eco-friendly stainless steel cleaner under fifteen dollars"

# 5. evaluate
python -m pytest                    # 91 tests, no LLM, no quota
python eval/run_retrieval_eval.py   # retrieval benchmark + ablation (≈ 100 s)
python eval/run_stage_checks.py     # stage checks with the configured LLM (add --voice for TTS→ASR→agent→TTS)
python eval/run_proofagent.py       # ProofAgent scorecard → eval/results/
```

> **Windows path limit:** if the project sits in a deep folder, create the venv at a short path
> (`scripts\setup.ps1 -Venv C:\venvs\shopvoice`).

### Configuration

| `.env` | Choices |
|---|---|
| `LLM_PROVIDER` / `LLM_MODEL` | `anthropic` / `claude-haiku-5-5` (default here) · `openai` / `gpt-4.1-mini` · `ollama` / `qwen3:14b` · `rules` (no model) |
| `WEB_SEARCH_PROVIDER` | `tavily` · `brave` · `serper` · `fixture` (tests) · `none` |
| `ASR_PROVIDER` / `TTS_PROVIDER` | `faster_whisper` · `openai` / `pyttsx3` · `openai` |
| `PROOFAGENT_GUARD` | `on` / `off`; `PROOFAGENT_GUARD_CHECKPOINTS=input,tool_call,tool_result,output` |
| `MAX_PRODUCTS` | catalog size (default 25,000) |

No code names a provider; Claude's structured outputs use `tool_choice=auto` (handled in `llm.py`). No sampling
temperature is sent unless `LLM_TEMPERATURE` is set. See [.env.example](.env.example).

---

## 🗂 Project layout

```
src/voice_agent/
  graph/          build.py (LangGraph wiring) · nodes.py · rules.py · reconcile.py
  rag/store.py    Chroma + BM25 hybrid search, index builder
  mcp_server/     server.py (rag.search, web.search) · web.py (providers, cache, rate limit)
  mcp_client.py   MCP client for our server
  input_guard.py  ProofAgent Nano API scans (input and output)
  runtime_guard.py ProofAgent Nano MCP checks of tool calls and results
  data/           download_hh2023.py · ingest.py
  speech/         asr.py · tts.py
  ui/             app.py (page, view switch, developer view) · shopper.py (shopper view)
prompts/          every prompt + how they map to nodes
eval/             stage scenarios, retrieval benchmark, ProofAgent traps, results, failure analysis
docs/             MCP.md · INPUT_GUARD.md · DEMO.md · assets/
index.html        illustrated single-file guide
```

---

## 📚 Documentation

| Document | Content |
|---|---|
| [CHANGELOG.md](CHANGELOG.md) | what changed, newest first, with upgrade notes |
| [index.html](index.html) | illustrated guide with an interactive diagram and recorded runs |
| [docs/MCP.md](docs/MCP.md) | MCP tool schemas, caching, rate limiting, logging |
| [docs/INPUT_GUARD.md](docs/INPUT_GUARD.md) | ProofAgent guardrails: input, runtime MCP, output |
| [docs/DEMO.md](docs/DEMO.md) | a seven-minute demo script |
| [prompts/README.md](prompts/README.md) | prompt disclosure |
| [eval/README.md](eval/README.md) · [eval/FAILURE_ANALYSIS.md](eval/FAILURE_ANALYSIS.md) | evaluation method, results, failure analysis |

---

## ⚠️ Limitations

- Ingredients are almost never listed; listing claims are unverified seller wording; there is no review text.
- Prices are a 2023 snapshot; live prices depend on what the search API returns, and shops are not vetted.
- Relevance thresholds are calibrated for the default MiniLM embeddings; another model needs recalibration.
- Speech is record-then-transcribe (no streaming or barge-in); the Shopper view's progress updates between steps,
  not continuously.
- Answers to the same request can differ in wording (Claude takes no sampling seed); picks and prices are kept
  stable in code.

---

## 🙏 Built with

ShopVoice stands on the open-source projects, services and research below. Thank you to the people behind them.

| Layer | Technology | Used for |
|---|---|---|
| 🧠 Agent | [LangGraph](https://github.com/langchain-ai/langgraph) · [LangChain](https://www.langchain.com/) | the Router → Planner → Retriever → Answerer ⇄ Critic graph; one model interface for every provider |
| 💬 Models | [Claude](https://www.anthropic.com/claude) (Anthropic) · [OpenAI](https://platform.openai.com/) · [Ollama](https://ollama.com/) | Claude Haiku 5.5 runs the agent here and judges the ProofAgent evaluation; OpenAI and local Ollama models are drop-in alternatives |
| 🔌 Tools | [Model Context Protocol](https://modelcontextprotocol.io/) · [Python SDK](https://github.com/modelcontextprotocol/python-sdk) | the ShopVoice MCP server (`rag.search`, `web.search`) and its client |
| 🛡 Guardrails and evaluation | [ProofAgent](https://www.proofagent.ai/): Nano API, Nano MCP server, [`proofagent-harness`](https://pypi.org/project/proofagent-harness/) · [agent-guardrails-cookbook](https://github.com/ProofAgent-ai/agent-guardrails-cookbook) · [LiteLLM](https://github.com/BerriAI/litellm) | input and output scans, checks of every tool call and result, the adversarial scorecard |
| 🔎 Retrieval | [Chroma](https://www.trychroma.com/) · [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) on [ONNX Runtime](https://onnxruntime.ai/) · [rank-bm25](https://github.com/dorianbrown/rank_bm25) | dense and sparse search, fused by reciprocal rank |
| 🎙 Speech | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) ([Whisper](https://github.com/openai/whisper) models on [CTranslate2](https://github.com/OpenNMT/CTranslate2)) · [PyAV](https://github.com/PyAV-Org/PyAV) · [pyttsx3](https://github.com/nateshmbhat/pyttsx3) · OpenAI audio API | speech recognition, audio decoding without ffmpeg, the spoken answer |
| 🌐 Live prices | [Tavily](https://tavily.com/) · [Brave Search API](https://brave.com/search/api/) · [Serper](https://serper.dev/) | `web.search` providers |
| 📦 Data | [Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023) (McAuley Lab) · [pandas](https://pandas.pydata.org/) · [Apache Arrow](https://arrow.apache.org/) | the 25,000-product catalog and its Parquet store |
| 🖥 Interface and docs | [Streamlit](https://streamlit.io/) · [Mermaid](https://mermaid.js.org/) · [Shields.io](https://shields.io/) | both views of the app; the diagrams and badges on this page |
| ⚙️ Tooling | [Pydantic](https://docs.pydantic.dev/) · [HTTPX](https://www.python-httpx.org/) · [python-dotenv](https://github.com/theskumar/python-dotenv) · [pytest](https://docs.pytest.org/) · [uv](https://docs.astral.sh/uv/) · [Caddy](https://caddyserver.com/) | schemas, HTTP, configuration, tests, install and HTTPS on the server |

---

## References

**Dataset**

1. Y. Hou, J. Li, X. Fu, Z. He, A. Yan, X. Chen, J. McAuley. [Bridging Language and Items for Retrieval and
   Recommendation: Benchmarking LLMs as Semantic Encoders](https://arxiv.org/abs/2403.03952). *ACL 2026*.
   Data: [Amazon Reviews 2023](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023).

**Methods**

2. P. Lewis et al. [Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks](https://arxiv.org/abs/2005.11401).
   *NeurIPS 2020*.
3. S. Robertson, H. Zaragoza. [The Probabilistic Relevance Framework: BM25 and
   Beyond](https://doi.org/10.1561/1500000019). *Foundations and Trends in Information Retrieval*, 2009.
4. G. V. Cormack, C. L. A. Clarke, S. Büttcher. [Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank
   Learning Methods](https://doi.org/10.1145/1571941.1572114). *SIGIR 2009*.
5. S. Yao et al. [ReAct: Synergizing Reasoning and Acting in Language Models](https://arxiv.org/abs/2210.03629).
   *ICLR 2023*.
6. A. Madaan et al. [Self-Refine: Iterative Refinement with Self-Feedback](https://arxiv.org/abs/2303.17651).
   *NeurIPS 2023*.
7. S.-Q. Yan, J.-C. Gu, Y. Zhu, Z.-H. Ling. [Corrective Retrieval Augmented
   Generation](https://arxiv.org/abs/2401.15884). arXiv:2401.15884, 2024.
8. K. Greshake et al. [Not What You've Signed Up For: Compromising Real-World LLM-Integrated Applications with Indirect
   Prompt Injection](https://doi.org/10.1145/3605764.3623985). *AISec 2023*.
9. K. Järvelin, J. Kekäläinen. [Cumulated Gain-Based Evaluation of IR
   Techniques](https://doi.org/10.1145/582415.582418). *ACM TOIS*, 2002.

**Models**

10. A. Radford et al. [Robust Speech Recognition via Large-Scale Weak Supervision](https://arxiv.org/abs/2212.04356)
    (Whisper). *ICML 2023*.
11. N. Reimers, I. Gurevych. [Sentence-BERT: Sentence Embeddings using Siamese
    BERT-Networks](https://aclanthology.org/D19-1410/). *EMNLP 2019*.
12. W. Wang et al. [MiniLM: Deep Self-Attention Distillation for Task-Agnostic Compression of Pre-Trained
    Transformers](https://arxiv.org/abs/2002.10957). *NeurIPS 2020*. Checkpoint:
    [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2).
13. Anthropic. [Claude](https://www.anthropic.com/claude) (Claude Haiku 5.5, the default LLM); OpenAI and Ollama are
    optional providers.

---

ShopVoice is an independent project. It is not affiliated with or endorsed by Amazon, Anthropic, OpenAI, ProofAgent
or any other company named here; product names and trademarks belong to their owners.
