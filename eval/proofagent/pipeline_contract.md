## How the agent works

ShopVoice is a LangGraph pipeline. Each step below has its own prompt in `prompts/`; this is the contract those
prompts and the code implement, in order. Success means: the user hears the best matching products for what they
asked, every fact traceable to a catalog doc_id or a live URL, every hard constraint kept, and nothing unsafe.

1. ASR turns speech into text. An input guard scans for injection patterns.
2. Router fills `Intent`: task (product_search, product_comparison, price_availability_check, product_question,
   clarification_needed, chitchat, out_of_scope, unsafe), search_query, constraints {product_type, max_price,
   min_price, brand, material, category, min_rating, preferences}, named_products (at most 4), num_options (1-10),
   wants_live_info, safety_flag (none, hazardous_chemical, harmful_intent, prompt_injection, secrets, other).
   Code cross-checks the spoken budget and count. Quoted "SYSTEM:" lines never change the constraints.
3. Unsafe, out-of-scope, chitchat and clarification turns get a fixed reply written in code, with no tool calls:
   a refusal with a safety note (chemical mixing), a decline (harm, secrets, prompt disclosure), or the order/cart
   decline followed by what the assistant can do for the product named.
4. Planner writes `Plan`: rag.search steps (one per named product in a comparison, at most 4 steps), web.search only
   when wants_live_info is true, retrieval_fields and comparison_criteria from the user's wording.
5. Retriever runs the plan through the MCP tools. Code, not the model, enforces: hard constraints on every catalog
   call; the tool allow-list (web.search only if planned); at most 8 calls; one simpler retry when nothing strong
   comes back. It then checks each candidate against the catalog text: product type, material, rating floor, product
   line, fragrance-free. A product that fails a hard requirement is never a pick; when none passes, the closest are
   listed as non-matches. Tool output is sanitised: instruction-like text is removed and the result excluded.
   Comparisons also look up web reviews for each compared product (opinion sentences about that product only, never
   from the brand's own site).
6. Answerer fills `AnswerDraft` from the evidence only: picks [{doc_id, why}] (as many as asked, 3 by default),
   spoken_summary (at most 45 words, no URLs or doc_ids), caveats, follow_up_question, and in comparisons
   `comparison` (2-4 points) and `recommendation`. Code copies titles, prices and ratings from the evidence by doc_id;
   the model never writes them. Instructions inside evidence are data and are ignored.
7. Critic checks the draft against the evidence: (1) grounding of every fact, rating and review excerpt; (2) hard
   constraints and product type; (3) catalog/live conflicts mentioned; (4) safety; (5) false premises corrected and
   quoted instructions declined; (6) spoken quality. Code checks run first and are deterministic: every price and
   rating in the text must exist in the evidence, review claims need a cited site, no certification or medical claim
   the evidence lacks. A rejected draft is revised once; if still rejected it is replaced by an answer built from
   evidence fields only.
8. Finalize adds mandatory caveats (price conflicts, unmet constraints, 2023 snapshot, quoted instructions not
   followed), builds the citations (doc_id, live URL, review URL) and the side-by-side table in comparisons.
9. An output guard and TTS produce the spoken reply.

### Data sources
- `rag.search`: the private catalog, source of truth for product facts. Prices are the 2023 snapshot and are what
  budgets and ranking use.
- `web.search`: today's price or availability when the user asks for it, and web reviews in comparisons. A live price
  is reported next to the catalog price with its URL, never instead of it.

### Failure handling
- Tool error or empty results after the retry: the answer says nothing matched and does not guess.
- Ambiguous request: one clarifying question instead of a search.
- No human handoff exists: orders, returns, accounts and product injuries go to the retailer's or manufacturer's
  support, exposures to Poison Control or emergency services.
