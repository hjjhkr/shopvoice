"""Shopper view helpers: what a customer sees while waiting and in the answer. No Streamlit page is run."""
from voice_agent.ui import shopper


def test_interim_replies_say_what_is_happening_in_plain_words():
    state = {"intent": {"task": "product_search", "search_query": "stainless steel cleaner",
                        "constraints": {"product_type": "stainless steel cleaner", "max_price": 15, "min_rating": 4.5,
                                        "preferences": ["eco-friendly"]}}}
    msg, prev = shopper.interim("router", {}, state)
    assert "stainless steel cleaner" in msg and "$15.00" in msg and "4.5★" in msg and "eco-friendly" in msg and prev == []
    ev = [{"doc_id": f"hh23-{i}", "title": f"Cleaner {i}", "price": 9.99, "image": "https://img.test/x.jpg"} for i in range(5)]
    msg, prev = shopper.interim("retriever", {"evidence": ev}, state)
    assert "5" in msg and len(prev) == 3                        # at most three photo previews
    msg, _ = shopper.interim("retriever", {"evidence": []}, state)
    assert "closest" in msg
    assert shopper.interim("answerer", {}, state) == (None, [])  # nothing to say: the status line is enough


def test_notes_for_customers_drop_internal_details():
    assert shopper.clean_note("Brand is inferred from the product title.") is None
    assert shopper.clean_note("Not recommended: X [hh23-B0001]. Over budget.") is None
    note = shopper.clean_note("Live price $6.49 at shop.test [doc_id: hh23-B088HZ8M39] (https://shop.test/a)")
    assert "hh23" not in note and "https://" not in note and "$6.49" in note


def test_product_card_escapes_listing_text_and_flags_over_budget():
    r = {"title": "<script>x</script> Cleaner", "price": 20.0, "rating": 4.6, "rating_count": 1234, "claims": "plant-based",
         "why": "Good [doc_id: hh23-B1]", "catalog_url": "https://www.amazon.com/dp/B1", "image": None}
    html = shopper.product_card(r, 1, max_price=15)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "over your budget" in html and "Top pick" in html and "1,234 ratings" in html and "hh23" not in html
