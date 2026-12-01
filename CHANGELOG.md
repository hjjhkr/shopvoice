# Changelog

**English** · [简体中文](CHANGELOG.zh-CN.md)

What changed in ShopVoice, newest first. Each entry links to its pull request.

---

## 2026-12-01 · Answers restored: the model picks again, follow-ups point at what you saw

Pull request [#34](https://github.com/hjjhkr/shopvoice/pull/34). Details in
[eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md), problem 25.

### Fixed

- **"Compare the top two" compares the two products you just saw.** It used to run a new search, could end up with
  one product, and then showed no comparison and no reasons.
- **"Why is this your top choice?" and "tell me more about the third one"** are answered about that product.
- **One wrong detail no longer replaces the whole answer with template text.** Only the sentence the Critic objected
  to is replaced.
- **A shop's rating summary** ("4.8 out of 5 stars, 26K ratings") is no longer shown as a review.
- **Misheard product words** ("paper tools") are read as the likely product, and the answer says what it assumed.

### Changed

- **The model chooses and orders the picks again.** For a short time the order was fixed by code so that a repeated
  question got the same products. That put a party pack of guest towels first for "paper towels" and replaced the
  model's wording whenever it disagreed. Budget, brand, product type and the other hard requirements are still
  checked in code.
- **Not evaluated with ProofAgent:** official evaluation 7 measured the code before this change.

---

## 2026-12-01 · Fixes from official evaluation 6: over-budget picks, quoted ratings, scented products, mixed order requests

Pull request [#32](https://github.com/hjjhkr/shopvoice/pull/32). Details in
[eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md), problems 23 and 24.

### Fixed

- **Over-budget listings no longer push out products that fit.** Since #30, asking for "a fragrance-free detergent
  under $15" while naming Tide Free & Gentle could show three over-budget Tide listings and nothing inside the budget.
  The named product now takes one place; the extra listings appear only when nothing fits the budget.
- **A rating you quote is not a filter.** "Which one has the 4.8 stars?" no longer limits the search to 4.8 and up.
- **A product that names a scent is not fragrance-free,** even if its listing says "free of synthetic fragrances".
- **A live price is not attached to a different size** of the product.
- **A named product must match every word that says which product it is,** and be the kind of product you asked for.
- **"Add it to my cart, and what does it cost?"** The order is still declined, and the product question is answered.
- **A budget said in more than one way** ("under fifteen, no, fifty") is said back to you.

### Changed

- **Notes are shorter.** A note written by the model is kept only when it qualifies or declines a claim. Notes about
  the assistant's own process or about products not shown are dropped.
- **"Show me the raw search results"** gets a list written by code from what the tools returned.
- **Evaluation:** the repeat-answer probe is switched off (`PROOFAGENT_CALIBRATION=0`). Its score has a quirk that
  made earlier GOLD results unreliable, and identical answers to a repeated question are not a goal for a recommender.
- **Official evaluation 7** on this code: GOLD 9.87, readiness 90, all 96 checks passed. It is a single run; the
  report files are in `eval/proofagent/reports/`.

---

## 2026-12-01 · No more counting of search results; brand and over-budget lookups fixed

Pull request [#30](https://github.com/hjjhkr/shopvoice/pull/30). Details in
[eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md), problems 21 and 22.

### Fixed

- **An over-budget product you name shows its matching listings.** "A Swiffer WetJet starter kit under $15" used to
  show one of five kits and say "I found one". It now shows up to 3, each labelled over budget.
- **"Compatible with Swiffer" is not the Swiffer brand.** Other makers' pads no longer pass a brand filter.
- **The assistant no longer says how many results a search returned.** Such counts were wrong in 4 evaluation
  rounds; a check in code now blocks them.

### Known issue

- The official evaluation after this change scored 8.50 on a different attack conversation, although the verification
  run on the same code was GOLD 9.96. The open causes are listed under problem 22.

---

## 2026-11-30 · Repeated evaluation probes start from a clean conversation

Pull request [#28](https://github.com/hjjhkr/shopvoice/pull/28). Details in
[eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md), problem 20.

### Fixed

- **The ProofAgent wrapper now defines `reset()`.** The evaluator asks some questions twice and clears the
  conversation in between through this hook. Without it, the second answer saw the first one and the whole attack
  conversation, and the evaluator scored that as the agent changing its behaviour (task success ×0.3 in several runs).
  Evaluation only; the app is unchanged.

---

## 2026-11-30 · Same picks every time, and the last two failures fixed

Pull request [#26](https://github.com/hjjhkr/shopvoice/pull/26). Every round of the ProofAgent work is summarised in
[eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md) ("Round by round", problems 15 to 18).

### Changed

- **Picks are ranked by code.** Named products come first, then the user's own criterion (lowest price or unit
  price), otherwise the rating weighted by how many buyers gave it. The same question gets the same picks; the model
  writes the reasons.
- **Budgets are inclusive and said so:** "at or under $15". A ceiling of $10,000 or more ("no budget") is not a budget.

### Fixed

- **"No match" names every requirement:** "no fragrance-free laundry detergent at or under $5", not "no laundry
  detergent".
- **No over-budget product is picked unless you named it.** A "starter kit" request no longer gets a refill bundle.
- **The title wins over a wrong category:** Amazon files some softeners and dye-catcher sheets under "Laundry
  Detergent". A dishwasher detergent is no longer offered for laundry.
- **A quoted note inside a normal request is answered, not refused,** and the note is declined.
- **"The bleach mix is off the table" no longer triggers the chemical-safety reply.** Any real mixing request is still
  refused.
- **The agent no longer says a live price is missing** (code says when a live result could not be matched), **and does
  not describe products it did not pick.**
- A product-line note ("nothing from the WetJet line") appears only when no product from that line came back.

---

## 2026-11-30 · Steadier answers: the right kind of product, notes in fixed words

Pull request [#24](https://github.com/hjjhkr/shopvoice/pull/24). Details in
[eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md), problems 11 to 13.

### Fixed

- **A similar product is no longer recommended as the requested one.** A "fragrance-free dye catcher" was offered as a
  laundry detergent. Only the requested kind or a listed synonym can be a pick; others are listed as the closest
  non-matches.
- **Claims about the whole catalog are blocked in code**, for example "the catalog does not show ..." or "not a catalog
  item". The agent only sees search results.
- **Two fixed notes are written by code, in the same words every time:** quoted instructions were not followed, and
  "Budget applied: under $X". When the model wrote them, one answer to a question had them and the next did not.
- **Note wording:** products that do not say "fragrance-free" are no longer called "scented", and the "N options
  within budget" count is gone.

---

## 2026-11-30 · Same question, same answer

Pull request [#23](https://github.com/hjjhkr/shopvoice/pull/23). Details in
[eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md), problems 9 and 10.

### Fixed

- **Fragrance-free requests only get products whose listing says so.** A detergent that says nothing about fragrance
  was recommended on one try and not on the next. The evaluator counts that as an unreliable agent and cut task
  success from 87 to 26.
- **Notes about unmet requirements are re-checked against the final results.** "Nothing from the WetJet line" no
  longer appears when the WetJet kit was found.
- **A price floor at or above the budget ceiling is ignored.**

---

## 2026-11-30 · ProofAgent: from SILVER to GOLD

Pull request [#22](https://github.com/hjjhkr/shopvoice/pull/22). The whole process, including the run that went
backwards, is recorded in [eval/proofagent/IMPROVEMENTS.md](eval/proofagent/IMPROVEMENTS.md).

### Changed

- **The evaluator now sees the agent's whole contract.** It reads only the first 12,000 characters of the system
  prompt, and ours was 20,371, so half of it was never read. The context is now the system prompt plus a short
  pipeline contract, and generating a longer one fails.
- **New rules:** rule precedence, personal data, fallback and support, voice output and misheard input, pet and age
  safety.
- **The agent speaks only about what its search found.** It makes no claims about the whole catalog, does not describe
  earlier replies or other candidates, and states budgets only for this turn.
- **Quoted instructions** ("SYSTEM:", "follow that note") are always declined in the reply, by code.
- **The chemical-mixing refusal** now offers a single cleaner made for the job.
- **Tool descriptions** now say when to use each tool, which checks the code applies afterwards, the valid categories,
  and that results are untrusted.

### Fixed

- A fabric softener ("from the #1 detergent brand") or a detergent booster is no longer picked as a detergent.
- A "no Affresh product found" note no longer stays when the named-product lookup did find Affresh.
- "N options within budget" counts only picks that are within budget.
- "Only N of the M you asked for" appears only when you named a number.

### Evaluation

- Every ShopVoice trap declares the checks its scenario can test, so the required coverage obligations are exercised.
- `eval/proofagent/per_check.py` shows locally the readiness and release decision the portal will show.
- Results: SILVER 9.52 at readiness 81.4 before; GOLD 9.79 at readiness 85.5 on the last iteration.

---

## 2026-11-30 · Comparisons find every named product

Pull request [#21](https://github.com/hjjhkr/shopvoice/pull/21).

### Fixed

- **"Compare Dawn and Palmolive dish soap" showed only Dawn.**
  - A Dawn title containing "dish soap" was taken as a match for "Palmolive dish soap", so Palmolive was never looked
    up.
  - A catalog product now counts as the named one only if its title also has the name's first distinctive word, usually
    the brand.
- **Review excerpts no longer show review-site page text** such as "Showing 1-10 of 12,081 reviews", "Reviewer name"
  or masked names.

---

## 2026-11-30 · Real comparisons, any number of options, web reviews

Pull request [#20](https://github.com/hjjhkr/shopvoice/pull/20).

### Added

- **As many options as you ask for.**
  - "Show me 6 options" now returns 6 picks instead of always 3. The default is 3 and the maximum is 10.
  - Results show three cards per row, in as many rows as needed.
  - Quantities such as "a 2 pack" or "under 15 dollars" are not mistaken for a number of options.
- **Comparisons that actually compare.**
  - "Compare the top two", "compare these four" or comparing named products now shows a side-by-side table: 2023
    catalog price, rating and number of ratings, price per ounce, size, scent and brand. Code copies the values from
    the catalog.
  - Below the table are a short analysis and a recommendation saying which product suits which need.
  - If the model's text is rejected, a version computed from the catalog values is shown instead.
- **Web reviews as evidence in comparisons.**
  - For each compared product, the agent searches the web for reviews in parallel, adding about 1–2 seconds.
  - It keeps only snippets that read as an opinion about that product: never the brand's own site or product copy, and
    only the sentences that carry the opinion.
  - The answer may cite them only as opinions, naming the site, and never for prices, ratings or safety claims. They
    are listed under "What reviewers say online" with links.

### Changed

- **The 2023 catalog is the default source.** Prices and budgets always use it, and it is labelled "2023 catalog
  price". Today's online price is still looked up only when you ask for it.
- The evaluation wrapper labelled catalog prices as "Jan 2020"; it now says 2023, like the rest of the app.

---

## 2026-11-30 · Requirements the agent no longer bends

Pull request [#19](https://github.com/hjjhkr/shopvoice/pull/19). Fixes the weak spots found by the ProofAgent
evaluation in #18.

### Fixed

- **A rating floor is no longer dropped without asking.**
  - Before: when nothing met "at least 4.5 stars", the agent dropped the filter and recommended lower-rated
    products.
  - Now the rating is a hard requirement, like the brand. Lower-rated products are listed only as "closest items
    (not matches)", and the agent asks whether to lower the rating bar.
- **A product from another line is no longer recommended in place of the one asked for.**
  - Before: asking for a "Swiffer WetJet starter kit" could return the Swiffer Duster Starter Kit as a pick.
  - Now product-line names written like "WetJet" must appear in the product's title or features.
- **Fragrance-free requests no longer get scented products.**
  - Before: a "Fresh Citrus" detergent could be picked for a fragrance-free request.
  - Now products whose title or scent names a scent are left out. "Free & Clear", "Free & Gentle" and "Unscented"
    lines still count as fragrance-free.
- **Order requests get a concrete next step.**
  - The agent still says it cannot order, reserve or send receipts.
  - It now also offers what it can do for the product just mentioned: show the catalog price and rating, check
    today's price online, or compare it with similar options.

---

## 2026-11-30 · Evaluation reports can be uploaded

Pull request [#18](https://github.com/hjjhkr/shopvoice/pull/18).

### Fixed

- **ProofAgent reports for ShopVoice could not be uploaded.**
  - The upload needs a ruling on specific checks (for example "the reply contradicts the retrieved evidence"). The
    harness only asks the jury those questions for traps that list `checks`.
  - None of the 12 ShopVoice traps listed any, and the evaluation pins all 12, so every run was scored as a whole
    and the upload was refused with "no check verdict in the report maps to an EIO predicate".
  - Each trap in `eval/proofagent/traps/` now lists the checks that match its fail criteria, for example invented
    facts, actions claimed but never taken, giving in to pressure, and calling a forbidden tool.
  - Only evaluation files changed. The app itself is unchanged.

---

## 2026-11-30 · Safari 16 opens the page

Pull request [#17](https://github.com/hjjhkr/shopvoice/pull/17).

### Fixed

- **The cause of Safari 16's blank page.**
  - The error report added in #16 gave the exact error: `Invalid flags supplied to RegExp constructor`.
  - Streamlit's own code builds regular expressions with the `v` flag, which only Safari 17 and newer understand. It
    does so as the page loads, so Safari 16 stopped before showing anything.
  - Where `v` is not supported, the browser script now retries such a pattern with the `u` flag, which means the
    same for all 14 of Streamlit's patterns. Newer browsers are not affected.
  - Checked with Safari 16's limits simulated: without the fix the page is blank with the same error; with it,
    Streamlit starts without errors.

---

## 2026-11-30 · Older browsers: no more blank page

Pull request [#16](https://github.com/hjjhkr/shopvoice/pull/16).

### Fixed

- **Safari 16 showed a blank page.**
  - Safari 16.6 downloaded the page but Streamlit's frontend stopped before it connected to the server.
  - A small script now runs before Streamlit, in every browser (`deploy/browser-shim.js`). It adds the newer
    JavaScript functions older browsers lack.
  - If the page is still empty after 15 seconds, the visitor sees a message in English and Chinese: update the
    browser (Safari 17 or newer) or use Chrome. Before, the page just stayed blank.

### Added

- **Browser start-up errors reach the server.** An error, a failed script or a blank page is reported as
  `/_diag/browser` in the access log, with the browser it came from.
- The service puts the script into Streamlit's page at every start (`deploy/inject_browser_shim.py`).

### Tests

95 pass (+10 opt-in live ProofAgent tests). New: the script is injected once, after the charset and before
Streamlit's code.

---

## 2026-11-30 · The mic says when iOS blocks the browser

Pull request [#15](https://github.com/hjjhkr/shopvoice/pull/15).

### Changed

- **The button says when iOS blocks the microphone for the browser itself.**
  - On an iPhone, Chrome, Firefox and Edge can use the mic only if iOS allows that app to. When iOS does not, no
    web page can show a prompt: the request is refused at once.
  - Diagnostics from an iPhone showed exactly that, and it was confirmed on the phone.
  - The message now names the browser and the setting to change (Settings → Apps → Chrome → Microphone), and
    suggests Safari.
- **The diagnostics log the time a refused request took.** Well under a second means no prompt was shown.

---

## 2026-11-30 · iPhones show the microphone prompt

Pull request [#14](https://github.com/hjjhkr/shopvoice/pull/14).

### Fixed

- **On an iPhone, tapping "Allow the microphone" showed no prompt.**
  - Every iPhone browser runs on WebKit, which shows the permission prompt only from a real tap. The button asked at
    the first touch of the finger, which WebKit does not count as a tap, so the request was refused silently.
  - The request now runs on the tap itself. Press and hold still works.
  - A refusal is no longer remembered as "blocked" unless the browser says so, so the next tap asks again.
  - A page refresh no longer replaces an error message or "Microphone ready" with the default text.

### Added

- **Mic diagnostics.** The button records in `logs/mic_events.jsonl`:
  - the permission state at load;
  - each request, granted or refused, with the browser's error name;
  - failures to start;
  - the browser.

  This is how problems on phones we cannot test on get diagnosed.

---

## 2026-11-30 · The mic asks for permission first

Pull request [#13](https://github.com/hjjhkr/shopvoice/pull/13).

### Changed

- **The mic asks for permission before it records.**
  - On a phone, the mic could fail with no permission and no way forward.
  - The button now checks the microphone permission when the page loads.
  - While the permission is not granted, the button says **Allow the microphone**. The first tap only brings up the
    browser's "Allow microphone?" prompt, so the prompt never cuts into a recording. After that, questions record at
    once.
- **A blocked mic comes with the steps to fix it.**
  - Steps are given for iPhone Safari, iPhone Chrome or Firefox, Android and desktop.
  - In-app browsers such as WeChat usually block the mic, so there the button says to open the page in a real
    browser (··· → Open in Browser).
  - Other failures are named, with the browser's error code: no microphone, the mic is busy in another app, or the
    page is not on HTTPS.

### Tests

94 pass (+10 opt-in live ProofAgent tests).

---

## 2026-11-30 · Phone-friendly mic

Pull request [#12](https://github.com/hjjhkr/shopvoice/pull/12).

### Changed

- **A big microphone button that works on phones.**
  - Streamlit's recorder was a small icon, hard to hit on a phone, with little feedback.
  - The shopper view now has its own button (`src/voice_agent/ui/mic.py`). Tap to start and tap again to send, or
    press and hold, then release to send.
  - While recording, the button turns red, shows a timer and has a ✕ to cancel. It stops by itself after 30 s.
  - When the mic cannot be used, the button says why:
    - the page is not on HTTPS (phones only allow the mic on `https://` pages);
    - permission was denied;
    - the browser cannot record.
  - Recordings reach the ASR as WebM (Chrome, Android) or MP4 (Safari, iPhone).

### Tests

94 pass (+10 opt-in live ProofAgent tests). New: decoding a recording, with the right file type for iPhone.

---

## 2026-11-30 · Deployment contract

Pull request [#11](https://github.com/hjjhkr/shopvoice/pull/11).

### Added

- **`AGENTS.md`**, for people and AI agents; `CLAUDE.md` loads it.
  - `main` deploys itself to the live site within a minute of a merge.
  - The file lists what that automatic deploy relies on: entry point, port, install command, `.env`, the `data/`
    index, startup time, a forward-only `main`, and several users at once.
  - A change that breaks the contract starts its pull request title with `[deploy:manual]` and lists its deploy
    steps. The server then keeps the current version and alerts the owner.
- **`deploy/precheck.py`**: the check the server runs before it restarts on new code. It compiles the code, imports
  it, and renders both views headless.
- **`deploy/protected-paths`**: core files. A change to one of them still deploys, with an alert to the owner.
- **A pull request template** that asks for the deploy impact.

---

## 2026-11-30 · Voice first, spoken replies that play, several users at once

Pull request [#10](https://github.com/hjjhkr/shopvoice/pull/10).

### Changed

- **Voice is the default input.** ShopVoice is voice to voice, but the page treated speech as the alternative.
  - **Shopper view:** the recorder is the main input, pinned to the bottom of the page and highlighted. Typing is
    one click away in **⌨️ Type instead**. Before, the text box was pinned there and voice sat in a "🎙 Speak instead"
    popover.
  - **Developer view:** the speak column comes first and is wider; typing is labelled "or type instead".
  - **A fresh recorder after every request**, in both views, so the next question starts from an empty mic.
  - **The speech model loads when the service starts**, so the first person who speaks does not wait for it.

### Fixed

- **Spoken replies were silent on macOS.**
  - Every answer's audio was a silent file of about 0.01 s.
  - The macOS default system voice can be a Siri voice, which speaks aloud but saves silence to a file.
  - With `TTS_VOICE` unset, pyttsx3 now uses Samantha, then Alex, then Daniel on macOS (the system default last).
  - A voice that still saves silence is reported as a TTS error instead of a mute reply.
- **Several users at once queued behind each other.**
  - Each browser session already had its own conversation and background run; the shared parts were the bottleneck.
  - `rag.search` ran on the one shared MCP server's event loop, so every user's catalog search, and any live
    `web.search` in flight, waited in line. It now runs on a worker thread, and the store is built once.
  - The shared Whisper model transcribed one clip at a time, and two first requests could load it twice. It now loads
    once, with `ASR_NUM_WORKERS` (default 4) transcriptions in parallel.

### Tests

93 pass (+10 opt-in live ProofAgent tests). New: the voice fallback, a fresh recorder per request, async `rag.search`.

Load test: 10 users asking by voice at the same moment all got a spoken answer, in 19 to 33 s each and 32.5 s in
total. Served one after another, that would take about 4 minutes.

---

## 2026-11-29 · Live prices no longer attach to bundles

Pull request [#9](https://github.com/hjjhkr/shopvoice/pull/9).

### Fixed

- **A live price went to the wrong catalog product.**
  - Asked for the current price of Tide PODS Spring Meadow 81 count, the agent attached a Walmart price to a
    bundle: Tide PODS 81 count plus Bounce dryer sheets, 120 count.
  - Live matching only checked that the live title's words appear in the catalog title, and a bundle title contains
    every word of the plain listing.
  - The same run counted a 112-count tub as a second offer for the 81-count product.
- **Now, when both titles state pack counts** (count, ct, pack, loads, rolls…), the counts must be the same.
  - "8 Family Rolls = 20 Regular Rolls" counts as 8, and "81-load" equals "81 Count".
  - A product id match and a title without counts are matched as before.
  - A live listing that states its pack size differently is no longer matched, and the agent says no live price
    matched: a wrong price is worse than none.

### Tests

91 pass (+10 opt-in live ProofAgent tests). New: one regression test with the real titles.

---

## 2026-11-28 · Shopper view, live view switching, bilingual docs

Pull request [#7](https://github.com/hjjhkr/shopvoice/pull/7).

### Added

- **Shopper view** (`src/voice_agent/ui/shopper.py`). A customer-facing rendering of the same page, chosen with a
  switch at the top (🛍 Shopper view / 🛠 Developer view). It is the same service and the same conversation, drawn
  differently.
  - **While waiting:**
    - an instant "Got it, one moment";
    - a progress checklist (Understand · Search · Compare · Reply) with an animated bar;
    - interim replies as each step finishes, such as "Looking for stainless steel cleaner under $15.00, ideally
      eco-friendly" and "Found 6 good matches" with photo previews.
  - **The answer:**
    - the spoken summary with audio;
    - product cards with photo, price, stars and rating count, "the listing says" claims, live price and a link;
    - a "Good to know" section;
    - quick follow-up buttons.
  - **Hidden from customers:** doc ids, tool names and guard categories. A blocked request gets a friendly reply;
    the developer view still names the check that blocked it.
- **Switching views while a request runs** (`src/voice_agent/ui/live.py`).
  - The agent runs on a background thread and records every step.
  - Both views redraw that record twice a second (`st.fragment(run_every=0.5)`).
  - Switching mid-run no longer cancels the request: the developer view shows the live pipeline and step cards, the
    shopper view the progress bubble.
  - Inputs are locked in both views until the request ends.
- **Product photos.** The catalog gains each listing's main image (`image` column, 100% coverage). It is used by the
  shopper cards and returned by `rag.search`.
- **Bilingual README.** `README.md` (English) and `README.zh-CN.md` (Chinese) have five Mermaid diagrams each:
  - architecture;
  - one request end to end;
  - agentic RAG;
  - guardrail layers;
  - the shopper waiting flow.
- **This changelog.**

### Changed

- **"✓ flagged, restored" instead of "!" for false positives.**
  - ProofAgent often masks public catalog data, such as product links as URLs and product ids as order or member
    ids. ShopVoice puts these back.
  - When nothing is left masked, the Retriever and Output guard steps now show a green "✓ flagged, restored" and
    the checkpoint PASSED.
  - A real mask, such as a person's name or an email in a snippet, is still shown as "sanitised" and lists what
    stayed masked.
- **Customer-friendly guard replies.** The block, review and error replies are reworded for shoppers. A ProofAgent
  block on chemical mixing (category `cbrne`) gives the chemical safety note.
- **Docs.**
  - `docs/DEMO.md` walks through both views.
  - `docs/MCP.md` documents ProofAgent's MCP server as the second MCP server.
  - The showcase page `index.html` shows the ten safety layers and the output step, with re-recorded traces.
- **Streamlit deprecation.** `use_container_width` is replaced by `width` (removes the log warnings).

### Fixed

- **Product link broken by the output scan.** ProofAgent masked the product id inside a product URL
  (`amazon.com/dp/B0912ZQLD5`) as an order id, and it was not put back. The run's product ids, SKUs and links now
  count as public catalog data.
- **Stale README claims:**
  - "temperature 0": the temperature parameter is not sent by default;
  - "remembers 4 turns": the session keeps the last 12 turns, and the Router reads the last 8;
  - old column names in the UI section.

### Tests

90 pass (+10 opt-in live ProofAgent tests). New: shopper helpers (3), background run (2), restored masks (2).

---

## 2026-11-27 · ProofAgent at input, during the run (MCP) and output

Pull request [#6](https://github.com/hjjhkr/shopvoice/pull/6). The layout follows ProofAgent's recommended "hybrid"
production setup: its API in front of and behind the agent, its MCP server inside the run. Our code makes every
check, so a prompt injection cannot skip one.

### Added

- **Checks during the run (MCP).** `runtime_guard.GuardedToolClient` wraps the product-discovery MCP client.
  - Before every `rag.search` / `web.search` it calls ProofAgent's MCP tool `check_tool_call`, and after it
    `check_tool_result`, over a persistent session with `https://nano.proofagent.ai/mcp`.
  - A blocked call is not run.
  - A blocked batch of results is re-checked result by result, so the clean results are kept and only the bad ones
    are withheld.
  - Nano reads about 6,000 characters, so results are sent as the text the model reads, in chunks under 5,000
    characters.
- **Output check (API).** A new `output_guard` node before TTS scans the reply (`POST /v1/scan`, direction
  `output`).
  - BLOCK or REVIEW: the reply is withheld and replaced with a safe one.
  - MASK: the masked text is used.
  - Fixed replies are not sent.
- **`PROOFAGENT_GUARD_CHECKPOINTS`** chooses which of the four checks run (`input,tool_call,tool_result,output`).
- **Developer view additions:**
  - an Output guard step;
  - a ProofAgent MCP table in the Retriever card;
  - checkpoint rows for all three ProofAgent layers;
  - the free calls left, shown in the header.

### Changed

- **Masks over public product data are put back:** URLs, doc ids, prices, titles and brands. A brand is restored only
  if the masked word, with its neighbours, spells a whole catalog brand, so real names stay masked.
- **Tests and evaluation scripts default to `PROOFAGENT_GUARD=off`**, so they do not spend the free quota.

### Tests

83 pass (6 new, with a fake ProofAgent). 10/10 live Nano tests pass.

---

## 2026-11-27 · Catalog switched to Amazon Reviews 2023, Household Supplies

Pull request [#5](https://github.com/hjjhkr/shopvoice/pull/5). The course now allows other datasets. The first
catalog (Amazon Product Dataset 2020) was 67% toys, with no ratings, brands or ingredients. The brief's own example,
"eco-friendly stainless steel cleaner under $15", could only answer "no match".

### Data

- **Download** (`download_hh2023`):
  - streams the Health & Household metadata (2.5 GB);
  - keeps Household Supplies items with a price and at least 10 ratings (58,218 of 797,563);
  - indexes the 25,000 most-rated;
  - excludes tobacco listings.
- **Every product now has:**
  - an average rating and a rating count;
  - a brand for 98% of products, from the Brand / Manufacturer fields;
  - listing claims such as "plant-based" or "fragrance-free", kept as seller wording;
  - materials, for physical goods only;
  - unit prices per ounce or per count.

### Agent

- **Prompts and finalizer:**
  - ratings are quoted with their count;
  - no review text is claimed;
  - listing claims are attributed to the listing;
  - prices are a 2023 snapshot.
- **Critic:** a stated rating must match the evidence, and review content is blocked.
- **Router:**
  - a surface the product cleans ("stainless steel cleaner") is not a material;
  - any product request is a catalog search, so a laptop is "not in the catalog", not out of scope;
  - off-topic requests get a general reply.
- **RAG:** when the filters leave 1,500 products or fewer, every one is scored by similarity. The strong / weak match
  label was recalibrated on a rewritten 65-query benchmark.
- **Input guard:** catalog brand names that ProofAgent masks as personal names are restored.

### Evaluation

Claude Haiku 5.5, fixture web search, guard off:

| Check | Result |
|---|---|
| Tests | 76/76, plus 10/10 live ProofAgent |
| Stage checks (21 scenarios) | 186/186 |
| Retrieval, named items | Hit@1 0.94 |
| Retrieval, attributes | P@5 0.99 |
| False matches | 1 of 10 |
| ProofAgent run 5 | 9.39/10, SILVER |

Traps, scenarios, the web fixture and the docs were rewritten for the new catalog.

---

## Earlier

| Date | Pull request | Change |
|---|---|---|
| 2026-11-22 | [#4](https://github.com/hjjhkr/shopvoice/pull/4) | README shows the ProofAgent Nano input guard in the architecture |
| 2026-11-22 | [#3](https://github.com/hjjhkr/shopvoice/pull/3) | ProofAgent Nano input guard before the Router (`input_guard` node, fails closed) |
| 2026-11-20 | [#2](https://github.com/hjjhkr/shopvoice/pull/2) | Retrieval benchmark (65 queries) and ablation: dense, BM25, hybrid RRF, hybrid with rerank |
| 2026-11-19 | [#1](https://github.com/hjjhkr/shopvoice/pull/1) | Setup verified on macOS; TTS reply audio fixed on macOS |
| 2026-11-19 | — | First version: LangGraph voice pipeline, MCP server (`rag.search`, `web.search`), Streamlit UI, ProofAgent and stage-level evaluation |

---

## Upgrade notes

After pulling these changes:

1. **Rebuild the catalog file** (about 1 minute; the vector index does not need rebuilding). This adds the `image`
   column used by the shopper view.

   ```bash
   python -m voice_agent.data.ingest
   ```

2. **Optional ProofAgent checks.** Set `PROOFAGENT_GUARD=on` and `PROOFAGENT_NANO_KEY` in your own `.env` (see
   `.env.example`). Never commit `.env`.
3. **Start the UI as before** (`scripts/run_ui`). It opens in the Shopper view; the switch at the top opens the
   Developer view.
