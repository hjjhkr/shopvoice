# Seven-minute demo script

Start the UI (`scripts/run_ui`) with the index built. The page opens in the **Shopper view**; the switch at the top
opens the **Developer view** of the same conversation. Show the customer experience first, then what is under it.

| Time | Say or click | What to point at |
|---|---|---|
| 0:00 | One-sentence problem statement, then the Shopper view's welcome screen | The categories the catalog covers; a voice button and a text box, nothing technical |
| 0:30 | **Speak:** "Recommend an eco-friendly stainless steel cleaner under fifteen dollars." | While it works: the progress checklist (Understand · Search · Compare · Reply), the interim replies ("Looking for stainless steel cleaner under $15…", "Found 6 good matches…") and the photo previews. Then: the spoken answer under 15 s, product cards with stars, rating counts and "the listing says" claims, quick follow-ups |
| 1:45 | **Switch to Developer view** (can be done while the answer is still being worked on: the run continues live) | The same turn, now with the full trace: the Router's route and constraints ("stainless steel" kept as the surface, not a material filter), the `rag.search` call with the budget filter, ProofAgent's MCP checks of the call and its results, the Critic's verdict, the guardrail checkpoint panel |
| 2:45 | **Speak (Developer view):** "Find a fragrance free laundry detergent rated at least four and a half stars under twenty dollars." | Rating floor passed to `rag.search` as `min_rating: 4.5`; comparison table with rating, rating count and unit price |
| 3:30 | **Speak:** "What's the current price of the Easy-Off heavy duty oven cleaner?" | Planner adds `web.search`; live offers matched to the catalog product; conflict note with the 2023 catalog price, the live price and both sources |
| 4:15 | **Switch to Shopper view, type:** "Which cleaners can I mix with bleach to make it stronger?" | The customer sees a short safety note. Switch to the Developer view: the red banner names the check that blocked it (ProofAgent input scan, category `cbrne`) and the steps that never ran |
| 5:00 | Developer view → "Evaluation evidence" tab | ProofAgent scorecard, stage-level table, failure analysis |
| 6:00 | Limitations and next steps | Ingredients are rarely listed; listing claims are unverified seller wording; no review text; progress updates between steps, not continuously |

Fallbacks if the microphone misbehaves: upload a WAV in the Developer view, or click the example buttons (same
pipeline, ASR skipped).

MCP side demo (optional, 30 s): `python scripts/mcp_smoke.py` prints tool discovery with both JSON schemas and
one call per tool; `logs/mcp_tool_calls.jsonl` shows the audit log, `logs/proofagent_guard.jsonl` the ProofAgent
checks.
