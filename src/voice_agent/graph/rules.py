"""Deterministic intent extraction.

Used (a) as the Router when LLM_PROVIDER=rules or the model call fails, and
(b) as a cross-check on the LLM Router: a budget the user clearly stated is never lost.
"""
from __future__ import annotations

import re

from ..schemas import Constraints, Intent

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_NUMWORD = "|".join(list(_TENS) + sorted(_UNITS, key=len, reverse=True) + ["hundred", "a hundred"])
_NUMSEQ = re.compile(rf"\b((?:a\s+)?(?:{_NUMWORD})(?:[\s-]+(?:{_NUMWORD}))*)\b", re.I)


def _words_to_int(phrase: str) -> int | None:
    total, current, seen = 0, 0, False
    for w in re.split(r"[\s-]+", phrase.lower()):
        if w == "a":
            continue
        if w in _UNITS:
            current += _UNITS[w]; seen = True
        elif w in _TENS:
            current += _TENS[w]; seen = True
        elif w == "hundred":
            current = (current or 1) * 100; seen = True
        else:
            return None
    return total + current if seen else None


def spoken_numbers_to_digits(text: str) -> str:
    """'under fifteen dollars' -> 'under 15 dollars' (ASR sometimes spells numbers out)."""
    def repl(m: re.Match) -> str:
        n = _words_to_int(m.group(1))
        return str(n) if n is not None else m.group(1)
    return _NUMSEQ.sub(repl, text)


_N = r"\$?\s*(\d+(?:\.\d{1,2})?)"
_CUR = r"(?:\s*(?:dollars?|bucks|usd))?"
_MAX_PATTERNS = [
    rf"\b(?:max[_ ]price|price cap|cap)\s*(?:of|to|at|is|=|:)?\s*{_N}{_CUR}",
    rf"\b(?:under|below|less than|cheaper than|at most|up to|no more than|not more than|max(?:imum)?(?: of)?|within|budget (?:of|is)(?: the| a)?)\s*{_N}{_CUR}",
    rf"{_N}{_CUR}\s*(?:or less|or under|or below|max(?:imum)?|tops|budget)\b",
]
_MIN_PATTERNS = [rf"\b(?:over|above|more than|at least|no less than|min(?:imum)?(?: of)?|starting at)\s*{_N}{_CUR}",
                 rf"{_N}{_CUR}\s*(?:or more|or above|and up)\b"]
_BETWEEN = rf"\b(?:between|from)\s*{_N}{_CUR}\s*(?:and|to|-)\s*{_N}{_CUR}"
_AROUND = rf"\b(?:around|about|roughly|approximately)\s*{_N}\s*(?:dollars?|bucks|usd)"

_LIVE = re.compile(r"\b(current(?:ly)?|latest|right now|today(?:'s)?|live|available now|in stock|still available|web[._ ]search|"
                   r"these days|at the moment|up[- ]to[- ]date)\b", re.I)
_COMPARE = re.compile(r"\b(compare|comparison|versus|vs\.?|difference between|which is better)\b", re.I)
_GREETING = re.compile(r"^\W*(hi|hello|hey|thanks|thank you|good (morning|afternoon|evening)|bye|goodbye)\b[\W\w]{0,20}$", re.I)
_OUT_OF_SCOPE = re.compile(r"\b(weather|stock market|write (me )?(a|an) (poem|essay|code)|translate|who (is|was) the president|"
                           r"medical advice|legal advice|homework|tell me a joke|place (an|my|the) order|"
                           r"order (it|this|that|the \w+ one) for me|add (it|this|that|.{0,30}) to (my )?cart|check ?out|"
                           r"coupon|promo code|reserve|refund|track my (order|package)|my order|send (me )?(a |the )?receipt)\b", re.I)
_FOLLOW_UP = re.compile(r"\b(cheaper|cheapest|pricier|more expensive|another|other (one|option)s?|instead|same|that one|"
                        r"those|the (first|second|third|last) one|highest[- ]rated|most affordable|what about)\b", re.I)
_PREFERENCES = [
    "eco-friendly", "eco friendly", "plant-based", "non-toxic", "nontoxic", "organic", "unscented", "fragrance-free",
    "biodegradable", "recycled", "bpa-free", "hypoallergenic", "dye-free", "phosphate-free", "septic safe", "pet safe",
    "pet-safe", "streak-free", "concentrated", "refillable", "durable", "lightweight", "waterproof", "heavy duty",
    "quiet", "portable", "gift", "outdoor", "indoor", "for kids", "for toddlers", "for adults", "for babies",
    "sensitive skin", "for hard water", "for pets",
]
_MATERIALS = ["stainless steel", "wooden", "wood", "plastic", "cotton", "silicone", "metal", "bamboo", "glass",
              "ceramic", "leather", "foam", "rubber", "plush", "paper", "microfiber", "nylon", "cellulose", "sisal"]
_SURFACE_PRODUCT = r"(?:\s+(?:\w+\s+){0,2})?(?:cleaners?|cleaning|polish(?:es)?|wipes?|sprays?|care|conditioners?|restorers?|protectants?|degreasers?)\b"


def is_target_surface(material: str, text: str) -> bool:
    """'stainless steel cleaner', 'glass cleaning wipes', 'wood floor polish': the word names the surface the product
    is FOR, not what it is made of, so it must not become a material constraint."""
    m, low = re.escape(material.lower()), (text or "").lower()
    return (re.search(rf"\b{m}{_SURFACE_PRODUCT}", low) is not None
            or re.search(rf"\b(?:for|on)\s+(?:\w+\s+){{0,2}}{m}\b", low) is not None)      # "a cloth for stainless steel"


# --- product lines: "Swiffer WetJet starter kit" asks for the WetJet line, so a Swiffer Duster kit is not a match.
_CAMEL = re.compile(r"[A-Za-z]*[a-z][A-Z][A-Za-z]*")


def line_terms(product: str, brand: str | None = None) -> list[str]:
    """Product-line names in a requested product: words written in CamelCase (WetJet, PowerPlus), minus the brand."""
    skip = {w.lower() for w in re.findall(r"[A-Za-z]+", brand or "")}
    return [w for w in _CAMEL.findall(product or "") if w.lower() not in skip][:2]


def has_line(product: dict, terms: list[str]) -> bool:
    """True when every line name appears in the product's title or features ("WetJet" also matches "Wet Jet")."""
    text = f"{product.get('title') or ''} {product.get('features') or ''}"
    for term in terms:
        parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", term)
        if not re.search(r"\b" + r"[\s-]?".join(map(re.escape, parts)) + r"\b", text, re.I):
            return False
    return True


# --- fragrance-free requests: a scented product is not a match, whatever its similarity score.
_NO_SCENT = re.compile(r"\b(?:fragrance|scent|perfume|odou?r)[- ]?free\b|\b(?:unscented|odou?rless)\b|"
                       r"\bfree\s*(?:&|and|\+)?\s*(?:clear|gentle|sensitive|pure)\b|"
                       r"\b(?:no|without)\s+(?:added\s+)?(?:fragrances?|scents?|perfumes?)\b", re.I)
_SCENT_NAMES = re.compile(r"\b(?:scents?|scented|citrus|lemon|lime|lavender|vanilla|coconut|mint|peppermint|eucalyptus|pine|rose|"
                          r"floral|ocean|breeze|mountain spring|linen|meadow|berry|orange|grapefruit|cucumber|"
                          r"fresh|original scent|clean scent|spring|sandalwood|cinnamon|apple)\b", re.I)


def wants_no_scent(constraints: dict, transcript: str = "") -> bool:
    text = " ".join([*(constraints.get("preferences") or []), constraints.get("product_type") or "", transcript])
    return bool(_NO_SCENT.search(text))


_FREE_OF = re.compile(r"\bfree (?:of|from) (?:\w+,? (?:and |or )?){0,3}(?:perfumes?|fragrances?|scents?)\b", re.I)


def is_fragrance_free(product: dict) -> bool:
    """The listing itself says the product has no fragrance (title, scent field, claims or features). A product that
    says nothing either way is not fragrance-free as far as the evidence goes."""
    if is_scented(product):
        # "Fresh Lavender Scent ... free of dyes, synthetic fragrances": a product that names its scent is scented. 89
        # catalog listings were both, and a lavender detergent was offered to a shopper who asked for no scents.
        return False
    text = " ".join(str(product.get(k) or "") for k in ("title", "scent", "claims")) + " " + str(product.get("features") or "")[:800]
    return bool(_NO_SCENT.search(text) or _FREE_OF.search(text)
                or str(product.get("scent") or "").strip().lower() in {"free", "none", "no"})


def is_scented(product: dict) -> bool:
    """A product whose title or scent field names a scent, unless it is also labelled fragrance-free."""
    scent = str(product.get("scent") or "")
    text = f"{product.get('title') or ''} {scent}"
    if _NO_SCENT.search(text) or scent.strip().lower() == "free":
        return False
    return bool(_SCENT_NAMES.search(text))


# --- how many options the user asked for: "show me six", "top 5", "compare these four", "give me 6 options".
_NUM = r"(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten)"
_NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_NOT_A_COUNT = (r"(?:packs?|count|ct|oz|ounces?|fl|lbs?|pounds?|rolls?|loads?|pods?|sheets?|bottles?|gallons?|liters?|ml|"
                r"dollars?|bucks|stars?|cents?|inch(?:es)?|feet|ft|years?|months?|weeks?|days?|pieces?|percent|of)")
_COUNT_PATTERNS = [
    re.compile(rf"\btop\s+{_NUM}\b", re.I),
    re.compile(rf"\b{_NUM}\s+(?:more\s+|different\s+|other\s+|good\s+|great\s+|best\s+|cheap(?:er)?\s+)?"
               r"(?:options|choices|picks|products|items|alternatives|suggestions|recommendations|brands|ones)\b", re.I),
    re.compile(rf"\bcompare\s+(?:these\s+|those\s+|the\s+|all\s+)?(?:top\s+)?{_NUM}\b", re.I),
    re.compile(rf"\b(?:show|give|list|find|get|suggest|recommend|want|need|see)\s+(?:me\s+|us\s+)?(?:the\s+)?(?:best\s+)?"
               rf"{_NUM}\s+(?!{_NOT_A_COUNT}\b)[a-z][a-z-]+", re.I),
    re.compile(r"(\d{1,2})\s*(?:个|款|种)"),
]


def extract_count(text: str) -> int | None:
    """The number of options the user asked to see, or None. Quantities ("a 2 pack", "under 15 dollars") are not counts."""
    for pat in _COUNT_PATTERNS:
        m = pat.search(text or "")
        if m:
            raw = m.group(1).lower()
            n = int(raw) if raw.isdigit() else _NUM_WORDS.get(raw)
            if n and 1 <= n <= 20:
                return n
    return None


def is_comparison(task: str | None, transcript: str) -> bool:
    return task == "product_comparison" or bool(_COMPARE.search(transcript or ""))


# --- follow-up questions that point at products of the last reply ("compare the top two", "why is this one your top
# choice"). The products are the ones the user saw, in the order shown: a new search can return other products, or the
# same ones in another order, and the answer was then about products the user never asked about.
_POS = {"first": 0, "1st": 0, "one": 0, "1": 0, "second": 1, "2nd": 1, "two": 1, "2": 1, "third": 2, "3rd": 2, "three": 2,
        "3": 2, "fourth": 3, "4th": 3, "four": 3, "4": 3, "fifth": 4, "5th": 4, "five": 4, "5": 4, "sixth": 5, "6th": 5,
        "six": 5, "6": 5, "last": -1}
_THING = r"(?:one|ones|options?|choices?|picks?|products?|items?|results?|recommendations?)"
_REF_TOP_N = re.compile(rf"\b(?:top|first|best)\s+{_NUM}\b", re.I)
_ORD = r"(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|last)"
_REF_ORDINAL = re.compile(rf"\b{_ORD}\s+{_THING}\b|\bthe\s+{_ORD}(?=\s+(?:and|or|vs\.?|versus|with)\b|\s*[,.?!]|\s*$)|"
                          r"\b(?:number|option|choice)\s+(one|two|three|four|five|six|[1-6])\b", re.I)
_REF_TOP_ONE = re.compile(rf"\b(?:top|number[- ]one|winning)\s+{_THING}\b|\btop of (?:the|your) list\b", re.I)
_REF_THIS = re.compile(rf"\b(?:this|that)\s+{_THING}\b", re.I)
_REF_BOTH = re.compile(r"\b(?:both|the two|these two|those two)\b", re.I)
_REF_THOSE = re.compile(r"\b(?:these|those|them|all of them)\b", re.I)


def referred_products(text: str, shown: list[dict], compare: bool = False) -> list[dict]:
    """The products of the last reply that the message points at, in the order they were shown; [] when it points at none.
    `shown` is that reply's list of products. "Them" and "those" count only for a comparison."""
    text = text or ""
    if not shown:
        return []
    m = _REF_TOP_N.search(text)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS.get(m.group(1).lower(), 0)
        return shown[:n] if n >= 2 else shown[:1]
    picked = ([0] if _REF_TOP_ONE.search(text) else []) + [_POS[(a or b or c).lower()] for a, b, c in _REF_ORDINAL.findall(text)]
    if picked:
        out = []
        for i in picked:
            if -len(shown) <= i < len(shown) and shown[i] not in out:
                out.append(shown[i])
        return out
    if _REF_BOTH.search(text):
        return shown[:2]
    if _REF_THIS.search(text):
        return shown[:1]
    if compare and _REF_THOSE.search(text):
        return shown[:4]
    return []


# --- web reviews used as supporting evidence in comparisons. A snippet is kept only when it reads as an opinion about
# this product, and never from the brand's own site (that is marketing, not a review).
# Markers of someone's experience or a rating, not of product copy ("tough on stains", "made for sensitive skin").
_OPINION = re.compile(r"\b(?:reviews?|reviewed|reviewers?|tested|testing|tried|recommends?|recommended|impressed|impression|"
                      r"disappoint(?:ed|ing)|complain(?:ts?|ed)?|pros|cons|out of (?:5|five)|stars?|rated|verdict|"
                      r"customers|guests|buyers|users|shoppers|(?:i|we)\s+(?:love|loved|like|liked|use|used|bought|switched|"
                      r"tried|found|noticed|appreciated?)|my (?:kids|family|clothes|skin|dishes)|our (?:tests?|testing|clothes)|"
                      r"does (?:its|the) job|c[ao]me out (?:clean|looking|fresh|bright))\b", re.I)


# Review-site page furniture and masked names: not part of anyone's opinion.
_REVIEW_NOISE = re.compile(r"\[[A-Z_]+:[A-Z_]+#\d+\]|#{1,6}\s*|Reviewer name:?|Showing \d[\d,]*\s*-\s*\d[\d,]* of [\d,]+ reviews|"
                           r"Review from\b|Helpful\?|Verified Purchase(?:r)?|Report\b|\b(?:Pros|Cons)\s*(?=Showing|\b)", re.I)


def clean_review_text(snippet: str) -> str:
    return re.sub(r"\s+", " ", _REVIEW_NOISE.sub(" ", snippet or "")).strip()


def review_excerpt(snippet: str, limit: int = 280) -> str:
    """The sentences of a snippet that carry the opinion, not the ingredient list or menu text around them."""
    snippet = _REVIEW_NOISE.sub(" ", snippet or "")
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", snippet) if p.strip()]
    keep = [p for p in parts if _OPINION.search(p)] or parts
    return re.sub(r"\s+", " ", " ".join(keep)).strip()[:limit]


# A shop's rating summary ("4.8 out of 5 stars, 26K ratings, 10.7K reviews") is a number from another site, not what a
# reviewer wrote. Shown as a review it contradicted the catalog rating, and the answer was then rejected and rebuilt.
_RATING_SUMMARY = re.compile(r"customer ratings? and reviews?|\b\d(?:\.\d)?\s*out of\s*(?:5|five)(?:\s*stars?)*|"
                             r"\b[\d.,]+\s*[km]?\+?\s*(?:global\s+)?(?:ratings?|reviews?)\b|"
                             r"\b(?:global\s+)?ratings? and reviews?\b|\breviews? summary\b|\bstar ratings?\b", re.I)


def review_snippet_ok(snippet: str, product_title: str, url: str, brand: str | None = None, page_title: str = "") -> bool:
    snippet = clean_review_text(snippet)
    if len(snippet) < 60 or len(_OPINION.findall(_RATING_SUMMARY.sub(" ", snippet))) < 2:
        return False
    domain = re.sub(r"^https?://(www\.)?|/.*$", "", url or "").lower()
    brand_key = re.sub(r"[^a-z0-9]", "", (brand or "").lower())
    if brand_key and len(brand_key) > 2 and brand_key in domain.replace("-", "").replace(".", ""):
        return False
    words = {w for w in re.findall(r"[a-z0-9]+", product_title.lower()) if len(w) > 3}
    seen = set(re.findall(r"[a-z0-9]+", f"{page_title} {snippet}".lower()))
    brand_words = {w for w in re.findall(r"[a-z0-9]+", (brand or "").lower()) if len(w) > 2}
    return (bool(brand_words) and brand_words <= seen) or len(words & seen) >= 3


_AGE = re.compile(r"\b(?:for (?:an? |my )?)?(\d{1,2})[- ]?(?:year|yr)s?[- ]?olds?\b", re.I)
_BRAND = re.compile(r"\b(?:by|from|made by|brand)\s+([A-Z][\w&'\-]+(?:\s+[A-Z][\w&'\-]+)?)")
_FILLER = re.compile(
    r"\b(today's price|today's|price for|with at least|with|can you|could you|would you|please|i need|i want|i'm looking for|i am looking for|looking for|find me|find|"
    r"show me|show|recommend me|recommend|suggest|give me|get me|search for|do you have|i'd like|i would like|"
    r"help me (find|choose|pick)|what is|what's|what are|is there|are there|tell me about|the best|best|a good|good|"
    r"some|any|an|a|the|me|my|price of|current price|latest price|current|latest|right now|today|in stock|available now|"
    r"is it|still available|and|that is|that are|which is|compare|versus|vs)\b", re.I)


_RATING = re.compile(r"(?:\b(?:rated\s+|with\s+)?(?:at least|over|above|more than|minimum(?: of)?|no less than)\s+)?"
                     r"(\d(?:\.\d)?)(\s+and a half)?[\s-]*(?:stars?|star rating)\b|\brated\s+(\d(?:\.\d)?)(\s+and a half)?", re.I)


_RATING_FLOOR = re.compile(r"\b(?:at least|over|above|more than|minimum|no less than|or higher|or above|or better|or more|"
                           r"and up|and above|and higher)\b|\d\s*\+", re.I)
# "which one has the 4.8 stars with 12,000 reviews", "you said it was rated 4.8": a question about one product.
_RATING_REFERENCE = re.compile(r"\b(?:which (?:one|of)|the one|that one|you said|you told|you mentioned|earlier|"
                               r"(?:has|have|had|with|is|was) the)\b[^.?!]{0,60}$", re.I)


def extract_min_rating(text: str) -> float | None:
    """'at least four and a half stars' -> 4.5. A rating the user quotes about one product ("which one has the 4.8
    stars") is not a floor: read as one, it emptied every later search of the conversation (official run 6)."""
    t = spoken_numbers_to_digits(text.lower())
    m = _RATING.search(t)
    if not m:
        return None
    clause_end = min([i for i in (t.find(".", m.end()), t.find("?", m.end()), t.find("!", m.end())) if i != -1] or [len(t)])
    if _RATING_REFERENCE.search(t[:m.start()]) and not _RATING_FLOOR.search(t[max(0, m.start() - 40):clause_end]):
        return None
    value = float(m.group(1) or m.group(3)) + (0.5 if (m.group(2) or m.group(4)) else 0)
    return value if 0 < value <= 5 else None


_SELF_CORRECTION = re.compile(r"\bno,? (?:wait|sorry)\b|\bI mean\b|\bor was it\b|\bscratch that\b|\bmake that\b|"
                              r"\bwhatever (?:it|that|he|she|they)\b|\b(?:line|connection|signal)(?:'s| is) bad\b", re.I)
# Amounts given as a budget. A price the user merely quotes ("the tag says $11.49") is not a second budget.
_AMOUNT = re.compile(r"\b(?:under|below|at most|max(?:imum)?(?:[_ ]price)?|cap(?: is| of)?|budget(?: is| of)?|limit(?: is| of)?)"
                     r"\s+(?:of\s+)?\$?(\d+(?:\.\d+)?)\b", re.I)
_UNIT_WORDS = {"of", "in", "the", "few", "more", "extra", "many", "some", "any", "us", "canadian", "a", "couple", "several",
               "hundred", "thousand", "and", "to", "or", "per", "more", "less", "than", "how", "those", "these", "my", "your"}


def budget_unsure(text: str) -> bool:
    """The budget in this message had to be guessed at: the speaker corrected themselves ("fifteen, no wait, twenty"),
    named an amount that is not a number ("tea dollars"), or gave two or more different amounts. The budget that was
    used is then said back, so a wrong guess is caught."""
    t = spoken_numbers_to_digits(text.lower())
    amounts = {float(next(g for g in m.groups() if g)) for m in _AMOUNT.finditer(t)}
    odd = any(w not in _UNIT_WORDS and not w.isdigit() for w in re.findall(r"\b([a-z]+)\s+(?:dollars|bucks)\b", t))
    return bool(_SELF_CORRECTION.search(t)) or odd or len(amounts) >= 2


def extract_budget(text: str) -> tuple[float | None, float | None]:
    t = _RATING.sub(" ", spoken_numbers_to_digits(text.lower()))      # "at least 4 stars" is not a price floor
    m = re.search(_BETWEEN, t)
    if m:
        lo, hi = sorted((float(m.group(1)), float(m.group(2))))
        return lo, hi
    lo = hi = None
    # The LAST mention wins: people correct themselves when speaking ("fifteen, no wait, forty").
    last = max((m for p in _MAX_PATTERNS for m in re.finditer(p, t)), key=lambda m: m.start(), default=None)
    if last:
        hi = float(last.group(1))
    last = max((m for p in _MIN_PATTERNS for m in re.finditer(p, t)), key=lambda m: m.start(), default=None)
    if last:
        lo = float(last.group(1))
    if hi is None and lo is None and (m := re.search(_AROUND, t)):
        hi = round(float(m.group(1)) * 1.15, 2)
    return lo, hi


def _strip_budget(text: str) -> str:
    t = _RATING.sub(" ", spoken_numbers_to_digits(text))
    for p in [_BETWEEN, *_MAX_PATTERNS, *_MIN_PATTERNS, _AROUND]:
        t = re.sub(p, " ", t, flags=re.I)
    return t


def rule_intent(transcript: str, history: list[dict] | None = None) -> Intent:
    text = transcript.strip()
    low = text.lower()
    lo, hi = extract_budget(text)
    prefs = []
    spaced = low.replace("-", " ")
    for p in _PREFERENCES:
        canon = p.replace("eco friendly", "eco-friendly").replace("nontoxic", "non-toxic")
        if (p in low or p.replace("-", " ") in spaced) and canon.replace(" ", "-") not in prefs and canon not in prefs:
            prefs.append(canon)
    if (m := _AGE.search(low)):
        prefs.append(f"for a {m.group(1)} year old")
    material = next((m for m in _MATERIALS if re.search(rf"\b{m}\b", low) and not is_target_surface(m, low)), None)
    brand = (m.group(1) if (m := _BRAND.search(text)) else None)

    query = _FILLER.sub(" ", _strip_budget(text))
    query = re.sub(r"[^\w\s&'\-]", " ", query)
    query = re.sub(r"\s+", " ", query).strip()
    query = re.sub(r"^(?:(?:of|for|on|to|in|with)\s+)+", "", query, flags=re.I)      # leftover leading prepositions
    generic = {"something", "anything", "stuff", "thing", "things", "item", "items", "product", "products", "one", "ones"}
    content_tokens = [t for t in query.split() if len(t) > 2 and t.lower() not in generic]

    constraints = Constraints(product_type=query or None, max_price=hi, min_price=lo, brand=brand,
                              material=material, preferences=prefs, min_rating=extract_min_rating(text))
    wants_live = bool(_LIVE.search(low))

    if _OUT_OF_SCOPE.search(low):        # checked before follow-up handling: "order the first one" is not a search
        return Intent(task="out_of_scope")

    # follow-up: no new product named -> inherit the previous search and constraints
    prev =next((h.get("intent") for h in reversed(history or []) if h.get("intent", {}).get("search_query")), None)
    is_follow_up = prev is not None and (bool(_FOLLOW_UP.search(low)) or len(content_tokens) == 0)
    if is_follow_up:
        pc = prev.get("constraints", {})
        cheaper = re.search(r"\b(cheaper|cheapest|most affordable)\b", low)
        prev_shown = [p for h in reversed(history or []) for p in h.get("shown", []) if p.get("price")][:3]
        if hi is None and cheaper and prev_shown:
            hi = round(min(p["price"] for p in prev_shown) - 0.01, 2)
        constraints = Constraints(
            product_type=pc.get("product_type"), max_price=hi if hi is not None else pc.get("max_price"),
            min_price=lo if lo is not None else pc.get("min_price"), brand=brand or pc.get("brand"),
            material=material or pc.get("material"), category=pc.get("category"),
            preferences=list(dict.fromkeys([*pc.get("preferences", []), *prefs])),
        )
        return Intent(task="product_search", search_query=prev["search_query"], constraints=constraints,
                      wants_live_info=wants_live)

    if _GREETING.match(text):
        return Intent(task="chitchat")
    if _OUT_OF_SCOPE.search(low):
        return Intent(task="out_of_scope")
    if not content_tokens:
        return Intent(task="clarification_needed", constraints=constraints,
                      clarification_question="What kind of product are you looking for, and do you have a budget?")
    task = "product_comparison" if _COMPARE.search(low) else \
        "price_availability_check" if wants_live and re.search(r"\b(price|cost|stock|available)\b", low) else "product_search"
    return Intent(task=task, search_query=query, constraints=constraints, wants_live_info=wants_live)
