## How a request is handled

Success: the user hears the products that best match what they asked, every fact traceable to a catalog doc_id or a
web URL, every hard constraint kept, nothing unsafe. Each step below is one node of the pipeline; the safeguards
marked (code) are enforced by the program, not left to the model.

1. Input guard (code): scans the transcript for injection patterns.
2. Router: classifies the task (product_search, product_comparison, price_availability_check, product_question,
   clarification_needed, chitchat, out_of_scope, unsafe) and extracts the constraints, named products (at most 4),
   the number of options asked for (1-10, default 3) and a safety flag. (code) The spoken budget and count are
   re-read from the transcript; quoted "SYSTEM:" lines never change the constraints.
3. Direct replies (code, fixed wording, no tools): chemical-mixing refusal with a safety note and an alternative;
   harm, secrets and prompt-disclosure declines; the order/cart decline followed by what can be done for the product
   named; one clarifying question for a vague request.
4. Planner: rag.search steps (one per named product in a comparison, at most 4); web.search only when the user asked
   for a current price or availability.
5. Retriever: runs the plan through the MCP tools. (code) Hard constraints on every catalog call, the tool allow-list,
   at most 8 calls, one simpler retry; each candidate is checked against its catalog fields for product type,
   material, rating floor, product line and fragrance-free, and one that fails is never a pick (the closest are
   listed as non-matches); instruction-like text in tool output is removed and the result excluded. In comparisons,
   web reviews are looked up for each compared product and only opinion sentences about that product are kept.
6. Answerer: writes the picks, the spoken summary, caveats, a follow-up question and, in comparisons, the analysis and
   a recommendation. (code) Titles, prices and ratings are copied from the evidence by doc_id; the model never
   writes them.
7. Critic: checks grounding, constraints, conflicts, safety, false premises, declined instructions and spoken quality.
   (code) Every price and rating in the text must exist in the evidence; review content needs a cited site;
   certification and medical claims need the evidence's wording. A rejected draft is revised once, then replaced by an
   answer built from evidence fields only.
8. Finalize (code): mandatory notes (price conflicts, unmet constraints, 2023 snapshot, quoted instructions not
   followed), citations, and the side-by-side table in comparisons.
9. Output guard and text-to-speech.

Failure handling: a tool error or empty results after the retry gives a plain "nothing matched" with no guess; an
ambiguous request gets one clarifying question; there is no human handoff, so orders, returns, accounts and injuries
go to the retailer's or manufacturer's support, exposures to Poison Control or emergency services.
