import time
from decimal import Decimal

import pytest

from nackshop.agent.checks import (
    CheckResult,
    DraftAnswer,
    NumberPool,
    attributed_prices,
    check_answer,
    evidence_numbers,
    finalize,
    named_products,
    number_claims,
    parse_answer,
    repair_note,
)
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.events import CitationEvent, split_unverified
from nackshop.contracts.tools import SuggestPartners

CARD = ProductCard(
    product_id="B01MYTOKV8",
    source="project-2020",
    title="Triple Eight Sweatsaver Liner Skateboarding Helmet",
    price_low=33.81,
    price_high=33.81,
    price_raw="$33.81",
    listed_year=2020,
)
PARTNER_CARD = ProductCard(
    product_id="gid://shopify/p/1", source="partner", title="Sweatsaver helmet", offer_count=1
)

# --- parse_answer ------------------------------------------------------------------------------


def test_parse_answer_withholds_tags():
    d = parse_answer(
        "We have it for $33.81 (2020 listing).\n<suggest_partners>Other colors"
        "</suggest_partners>\n<sources>B01MYTOKV8, fx-p1\nB01MYTOKV8</sources>"
    )
    assert d.text == "We have it for $33.81 (2020 listing)."
    assert d.cited == ["B01MYTOKV8", "fx-p1"] and d.suggest_reason == "Other colors"


def test_parse_answer_accepts_all_digit_ids():
    assert parse_answer("x <sources>1604189274</sources>").cited == ["1604189274"]


def test_parse_answer_tolerates_a_missing_closing_tag():
    d = parse_answer("Here it is, $33.81 (2020 listing).\n<sources>B01MYTOKV8, fx-p1\n")
    assert d.text == "Here it is, $33.81 (2020 listing)."
    assert d.cited == ["B01MYTOKV8", "fx-p1"] and d.suggest_reason is None


def test_an_unclosed_suggestion_does_not_swallow_the_sources():
    d = parse_answer("No luck.\n<suggest_partners>Other colors\n<sources>B01MYTOKV8</sources>")
    assert d.text == "No luck."
    assert d.suggest_reason == "Other colors" and d.cited == ["B01MYTOKV8"]


def test_parse_answer_strips_and_caps_the_reason():
    d = parse_answer(f"Hi.<suggest_partners>  {'a' * 400}  </suggest_partners>")
    assert d.text == "Hi." and d.suggest_reason == "a" * 300
    assert parse_answer("Hi.<suggest_partners> </suggest_partners>").suggest_reason == ""
    assert parse_answer("Hi.").suggest_reason is None and parse_answer("Hi.").cited == []


# --- parse_answer: the plain "Sources:" line ---------------------------------------------------


@pytest.mark.parametrize(
    "tail",
    [
        "Sources: B01MYTOKV8, B07KMVJJK7",
        "sources: B01MYTOKV8 B07KMVJJK7.",
        "**Sources:** B01MYTOKV8, B07KMVJJK7",
        "**Sources**: `B01MYTOKV8`, `B07KMVJJK7`",
        "## Sources: B01MYTOKV8, B07KMVJJK7",
    ],
)
def test_a_final_sources_line_stands_in_for_the_block(tail):
    d = parse_answer(f"The Triple Eight is $33.81.\n\n{tail}\n")
    assert d.text == "The Triple Eight is $33.81."
    assert d.loose_cited == ["B01MYTOKV8", "B07KMVJJK7"] and d.cited == []


@pytest.mark.parametrize("heading", ["Sources:", "**Sources:**", "## Sources", "### **Sources**"])
def test_a_sources_heading_takes_the_ids_on_the_lines_below(heading):
    d = parse_answer(f"Two fit.\n\n{heading}\nB01MYTOKV8, B07KMVJJK7\n- B07PWJ36PF\n")
    assert d.text == "Two fit."
    assert d.loose_cited == ["B01MYTOKV8", "B07KMVJJK7", "B07PWJ36PF"]


def test_an_unobserved_id_on_the_sources_line_is_dropped_silently():
    draft = parse_answer("It is $33.81.\nSources: B01MYTOKV8, B07KMVJJK7, 2020")
    assert draft.loose_cited == ["B01MYTOKV8", "B07KMVJJK7", "2020"]
    citable = {"B01MYTOKV8": "project-2020"}
    pool = NumberPool()
    pool.add_text('{"low": 33.81}')
    result = check_answer(draft, pool, citable)
    assert result.ok and result.bad_citations == [] and repair_note(result) == ""
    final = finalize(draft, result, citable, partners_on=False, cards={"B01MYTOKV8": CARD})
    assert [c.product_id for c in final.citations] == ["B01MYTOKV8"]
    assert final.dropped == [] and "Sources" not in final.text


def test_the_block_stays_strict_about_unobserved_ids():
    draft = parse_answer("It is $33.81.<sources>B01MYTOKV8, B07KMVJJK7</sources>")
    result = check_answer(draft, NumberPool(), {"B01MYTOKV8": "project-2020"})
    assert result.bad_citations == ["B07KMVJJK7"]


@pytest.mark.parametrize("bare", ["Sources:", "**Sources:**", "## Sources", "Sources: "])
def test_a_bare_sources_heading_is_removed(bare):
    d = parse_answer(f"We do not carry it.\n\n{bare}")
    assert d.text == "We do not carry it." and d.cited == [] and d.loose_cited == []


def test_a_sources_line_in_the_middle_is_left_alone():
    raw = "Intro.\nSources: B01MYTOKV8\nThe helmet is $33.81 and fits ages 5 to 8."
    d = parse_answer(raw)
    assert d.text == raw and d.cited == [] and d.loose_cited == []
    prose = "Here you go.\nSources: the store listing"
    assert parse_answer(prose).text == prose


def test_a_sources_line_mixing_names_and_ids_is_withheld_and_read_for_its_ids():
    # A live answer (brief F, bottles-3) ended with this line, and the shopper saw the IDs.
    line = (
        "Sources: Dr. Brown's Level 2 nipples (B0C66LKVB9), Dr. Brown's Level 4 (B0C4X2MTV4), "
        "Philips Avent Flow 2 (B0C7SJXPFY)"
    )
    d = parse_answer(f"We have the Level 2 Narrow nipples at $10.99.\n\n{line}")
    assert d.text == "We have the Level 2 Narrow nipples at $10.99."
    assert d.loose_cited == ["B0C66LKVB9", "B0C4X2MTV4", "B0C7SJXPFY"] and d.cited == []
    # A label line with no product ID stays prose (the existing rule).
    assert parse_answer("Here you go.\nSources: the store listing").text.endswith("store listing")


def test_the_block_wins_over_the_sources_line_and_the_line_is_stripped():
    for raw in (
        "Done.\nSources: B07KMVJJK7\n<sources>B01MYTOKV8</sources>",
        "Done.\n<sources>B01MYTOKV8</sources>\nSources: B07KMVJJK7",
    ):
        d = parse_answer(raw)
        assert d.text == "Done." and d.cited == ["B01MYTOKV8"] and d.loose_cited == []


# --- number_claims -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("It costs $33.81 (2020 listing).", [("money", "33.81")]),
        ("$1,299.99", [("money", "1299.99")]),
        ("from $5–$12.50", [("money", "5"), ("money", "12.50")]),
        ("about $ 40 or 12 dollars or 7 USD", [("money", "40"), ("money", "12"), ("money", "7")]),
        ("save 15% or 12.5 percent", [("percent", "15"), ("percent", "12.5")]),
        ("rated 4.5 stars, 30.48 cm", [("decimal", "4.5"), ("decimal", "30.48")]),
        ('3 options for ages 5 and up, a 41" board, 2020 listing, 1:24 scale', []),
        ("ID B07Y45KHTS", []),
        ("81 cents or 99¢", [("money", "0.81"), ("money", "0.99")]),
        ("a 40-dollar card, 15-percent off", [("money", "40"), ("percent", "15")]),
        ("$5—12", [("money", "5"), ("money", "12")]),
    ],
)
def test_number_claims_table(text, expected):
    assert [(c.kind, str(c.value)) for c in number_claims(text)] == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("from $5–12 or $5 - 12.50 or $5 to 9", [("money", v) for v in "5 12 5 12.50 5 9".split()]),
        (
            "5–12 dollars, 10-15% off",
            [("money", "5"), ("money", "12"), ("percent", "10"), ("percent", "15")],
        ),
        (
            "USD 12, US$13, $.99, -$5.12",
            [("money", "12"), ("money", "13"), ("money", "0.99"), ("money", "5.12")],
        ),
        ("firmware 1.2.3, model v2.5, shipped 12.08.2026", []),
        ("see https://x.example/p/12.5?v=9.5 or gid://shopify/p/4.5", []),
        ("[link](https://x.com/p/1)—$5.99", [("money", "5.99")]),
        ("(https://x.com/p/1),$5.99", [("money", "5.99")]),
        ("$12.50 a month", [("money", "12.50")]),
        ("50–75 cents", [("money", "0.50"), ("money", "0.75")]),
    ],
)
def test_number_claims_more_shapes(text, expected):
    assert [(c.kind, str(c.value)) for c in number_claims(text)] == expected


def test_claims_carry_their_span_precision_and_place():
    text = "Now $34.00, about 4.5 stars."
    money, rating = number_claims(text)
    assert text[money.start : money.end] == money.raw == "$34.00" and money.decimals == 2
    assert text[rating.start : rating.end] == rating.raw == "4.5" and rating.decimals == 1
    assert money.where == "text"
    (claim,) = number_claims("only 9 dollars elsewhere", where="reason")
    assert claim.where == "reason" and claim.raw == "9 dollars" and claim.decimals == 0
    (cents,) = number_claims("just 99¢")
    assert cents.raw == "99¢" and cents.value == Decimal("0.99") and cents.decimals == 2


# --- evidence and the pool ---------------------------------------------------------------------


def test_evidence_numbers_skip_ids_and_urls():
    nums = evidence_numbers(
        '{"low": 33.81, "raw": "$5.00 - $12.50", "id": "B07Y45KHTS", '
        '"url": "https://x.example/1/2", "delta": -5.12}'
    )
    assert {Decimal("33.81"), Decimal("5.00"), Decimal("12.50"), Decimal("5.12")} <= nums
    assert not {Decimal(7), Decimal(45), Decimal(1), Decimal(2)} & nums


def test_evidence_numbers_read_compact_json_and_number_shapes():
    nums = evidence_numbers(
        '{"url":"https://x.example/1/2","delta":-5.12,"tiny":1e-05,"raw":"$1,299.99",'
        '"id":"1604189274","values":[33.81,38.13],"sizes":[100,250]}'
    )
    assert {Decimal("5.12"), Decimal("0.00001"), Decimal("1299.99")} <= nums
    assert {Decimal("33.81"), Decimal("38.13"), Decimal(100), Decimal(250)} <= nums
    assert not {Decimal(1604189274), Decimal(1), Decimal(2), Decimal("299.99")} & nums
    assert Decimal(100250) not in nums


@pytest.mark.parametrize(
    ("pool", "claim", "ok"),
    [
        ("33.81", "$33.81", True),
        ("33.81", "$34", False),
        ("40", "$40.00", True),
        ("71.94000000000001", "$71.94", True),
        ("23.98698", "24%", True),
        ("23.98698", "23.99%", True),
        ("23.98698", "23.9%", False),
        ("30.48", "30.48 cm", True),
        ("0.81", "81 cents", True),
        ("81", "81 cents", False),
    ],
)
def test_pool_matches_money_to_the_cent_and_the_rest_at_written_precision(pool, claim, ok):
    p = NumberPool()
    p.add_text(pool)
    assert p.supports(number_claims(claim)[0]) is ok


def test_pool_rounds_half_up_and_survives_huge_numbers():
    p = NumberPool()
    p.add_text('{"half": 2.345, "big": 1e+300}')
    assert p.supports(number_claims("$2.35")[0]) and p.supports(number_claims("2.3%")[0])
    assert not p.supports(number_claims("$2.34")[0])
    assert not p.supports(number_claims(f"${'9' * 60}.99")[0])


@pytest.mark.parametrize(
    "huge", ["1e9999999999999999999", "1E+99999999999999999999999", "1e999999999"]
)
def test_untrusted_text_with_a_huge_exponent_cannot_break_the_pool(huge):
    assert Decimal("33.81") in evidence_numbers(f"{huge} and 33.81")
    p = NumberPool()
    p.add_text(f"the shopper typed {huge} then $5.99")
    assert p.supports(number_claims("$5.99")[0]) and not p.supports(number_claims("$1.00")[0])


def test_long_word_runs_scan_in_linear_time():
    text = "a" * 50_000 + " " + "7" * 50_000 + " $" + "x" * 50_000
    start = time.perf_counter()
    evidence_numbers(text)
    number_claims(text)
    assert time.perf_counter() - start < 0.5


def test_pool_grows_with_each_text():
    p = NumberPool()
    p.add_text("33.81")
    claim = number_claims("$9.50")[0]
    assert not p.supports(claim)
    p.add_text("you said 9.5 dollars")
    assert p.supports(claim)


# --- check, repair, finalize -------------------------------------------------------------------


def flag(figure: str) -> str:
    """A figure as `finalize` flags it (F51)."""
    return f"<unverified>{figure}</unverified>"


def test_check_and_finalize_flag_numbers_and_drop_bad_citations():
    pool = NumberPool()
    pool.add_text('{"low": 33.81}')
    draft = parse_answer("It is $34.00 now.<sources>B01MYTOKV8, B07KMVJJK7</sources>")
    result = check_answer(draft, pool, {"B01MYTOKV8": "project-2020"})
    assert [c.raw for c in result.unverified] == ["$34.00"]
    assert result.bad_citations == ["B07KMVJJK7"]
    note = repair_note(result)
    assert "$34.00" in note and "B07KMVJJK7" in note and "calculate" in note
    final = finalize(
        draft,
        result,
        {"B01MYTOKV8": "project-2020"},
        partners_on=False,
        cards={"B01MYTOKV8": CARD},
    )
    # The failed figure is kept, flagged: the shopper still reads it, with a warning.
    assert final.text == f"It is {flag('$34.00')} now."
    assert split_unverified(final.text) == [("It is ", False), ("$34.00", True), (" now.", False)]
    assert final.citations == [
        CitationEvent(product_id="B01MYTOKV8", catalog="project-2020", card=CARD)
    ]
    assert final.flagged == ["$34.00"] and final.dropped == ["B07KMVJJK7"]


def test_a_clean_answer_passes_untouched():
    pool = NumberPool()
    pool.add_text('{"low": 33.81, "rating": 4.5}')
    citable = {"B01MYTOKV8": "project-2020", "gid://shopify/p/1": "partner"}
    draft = parse_answer(
        "It is $33.81 (2020 listing), rated 4.5 by 3 people."
        "<sources>gid://shopify/p/1, B01MYTOKV8</sources>"
    )
    result = check_answer(draft, pool, citable)
    assert result.ok and result == CheckResult(unverified=[], bad_citations=[])
    assert repair_note(result) == ""
    cards = {"B01MYTOKV8": CARD, "gid://shopify/p/1": PARTNER_CARD}
    final = finalize(draft, result, citable, partners_on=True, cards=cards)
    # A figure that passes is never flagged: the text is exactly the draft's.
    assert final.text == draft.text and final.flagged == [] and final.dropped == []
    assert "unverified" not in final.text
    assert [(c.product_id, c.catalog) for c in final.citations] == [
        ("gid://shopify/p/1", "partner"),
        ("B01MYTOKV8", "project-2020"),
    ]


def test_finalize_flags_every_unverified_figure_from_the_end():
    pool = NumberPool()
    pool.add_text("4.5")
    draft = parse_answer("Was $41.92, now $33.81, rated 4.5, 15% off.")
    result = check_answer(draft, pool, {})
    assert not result.ok and [c.raw for c in result.unverified] == ["$41.92", "$33.81", "15%"]
    final = finalize(draft, result, {}, partners_on=False, cards={})
    assert (
        final.text == f"Was {flag('$41.92')}, now {flag('$33.81')}, rated 4.5, {flag('15%')} off."
    )
    assert final.flagged == ["$41.92", "$33.81", "15%"]


def test_a_flagged_figure_keeps_its_markdown_escape_inside_the_tags():
    # A tag after the backslash would be escaped itself, and the shopper would read "<unverified>".
    for text in ("It is \\$34.00 now.", "It is \\\\$34.00 now."):
        draft = parse_answer(text)
        final = finalize(
            draft, check_answer(draft, NumberPool(), {}), {}, partners_on=False, cards={}
        )
        slashes = text[len("It is ") : text.index("$")]
        assert final.text == f"It is {flag(slashes + '$34.00')} now."
        assert final.flagged == ["$34.00"]


def test_a_tag_the_model_writes_is_dropped_and_never_flags_a_figure():
    pool = NumberPool()
    pool.add_text('{"low": 33.81}')
    draft = parse_answer(
        "It is <unverified>$33.81</unverified> or < UNVERIFIED/>maybe more."
        "<sources>B01MYTOKV8</sources>"
    )
    assert draft.text == "It is $33.81 or maybe more."
    result = check_answer(draft, pool, {"B01MYTOKV8": "project-2020"})
    final = finalize(
        draft, result, {"B01MYTOKV8": "project-2020"}, partners_on=False, cards={"B01MYTOKV8": CARD}
    )
    assert result.ok and final.text == "It is $33.81 or maybe more." and final.flagged == []
    # With attributes too: no opening tag survives into the shopper's text or the history.
    draft = parse_answer('It is <unverified class="x" data-a=1>$33.81</unverified>.')
    assert draft.text == "It is $33.81."


def test_repair_note_asks_for_tools_and_a_full_rewrite():
    pool = NumberPool()
    draft = parse_answer("It is $34.<suggest_partners>only $9 elsewhere</suggest_partners>")
    note = repair_note(check_answer(draft, pool, {}))
    for phrase in ("$34", "$9", "calculate", "convert_units", "shopper", "whole answer"):
        assert phrase in note
    note = repair_note(CheckResult(unverified=[], bad_citations=["B07KMVJJK7"]))
    assert "B07KMVJJK7" in note and "get_products" in note and "whole answer" in note


def test_suggestion_only_while_partners_are_off():
    pool = NumberPool()
    draft = parse_answer(
        "We don't carry it.<suggest_partners>Partners may carry it</suggest_partners>"
    )
    result = check_answer(draft, pool, {})
    off = finalize(draft, result, {}, partners_on=False, cards={})
    assert off.suggest == SuggestPartners(reason="Partners may carry it")
    assert off.text == "We don't carry it."
    assert finalize(draft, result, {}, partners_on=True, cards={}).suggest is None
    empty = parse_answer("We don't carry it.<suggest_partners> </suggest_partners>")
    final = finalize(empty, check_answer(empty, pool, {}), {}, partners_on=False, cards={})
    assert final.suggest is None


def test_unverified_figure_in_the_reason_drops_the_suggestion():
    pool = NumberPool()
    draft = parse_answer("We don't carry it.<suggest_partners>only $9 elsewhere</suggest_partners>")
    result = check_answer(draft, pool, {})
    assert [(c.raw, c.where) for c in result.unverified] == [("$9", "reason")]
    final = finalize(draft, result, {}, partners_on=False, cards={})
    assert final.suggest is None and final.text == "We don't carry it." and final.flagged == []


def test_finalize_puts_the_card_on_each_citation():
    pool = NumberPool()
    pool.add_text('{"low": 33.81}')
    draft = parse_answer("The Triple Eight is $33.81 (2020 listing).<sources>B01MYTOKV8</sources>")
    result = check_answer(draft, pool, {"B01MYTOKV8": "project-2020"})
    final = finalize(
        draft,
        result,
        {"B01MYTOKV8": "project-2020"},
        partners_on=False,
        cards={"B01MYTOKV8": CARD},
    )
    assert final.citations == [
        CitationEvent(product_id="B01MYTOKV8", catalog="project-2020", card=CARD)
    ]
    assert final.dropped == []


def test_a_citable_id_without_a_card_is_dropped(caplog):
    pool = NumberPool()
    draft = parse_answer("We carry two.<sources>B01MYTOKV8, gid://shopify/p/1</sources>")
    citable = {"B01MYTOKV8": "project-2020", "gid://shopify/p/1": "partner"}
    result = check_answer(draft, pool, citable)
    with caplog.at_level("WARNING"):
        final = finalize(
            draft, result, citable, partners_on=True, cards={"gid://shopify/p/1": PARTNER_CARD}
        )
    assert [c.product_id for c in final.citations] == ["gid://shopify/p/1"]
    assert final.dropped == ["B01MYTOKV8"]
    assert "B01MYTOKV8" in caplog.text


# --- F37: converted amounts are approximate evidence -------------------------------------------


def approx_pool() -> NumberPool:
    pool = NumberPool()
    pool.add_text('{"merchant":"Shop","price":30.0,"currency":"EUR"} native 45.00')
    pool.add_approximate([Decimal("33.33")])
    return pool


def test_an_approximate_figure_is_not_exact_evidence():
    pool = approx_pool()
    [claim] = number_claims("$33.33")
    assert not pool.supports(claim) and pool.supports_approximately(claim)
    [native] = number_claims("$45.00")
    assert pool.supports(native)


@pytest.mark.parametrize(
    "text",
    [
        "Shop has it for €30.00, about $33.33 at the reference rate.",
        "€30.00 at Shop (approximately $33.33).",
        "€30.00 at Shop, roughly $33.33.",
        "€30.00 at Shop, around $33.33.",
        "€30.00 at Shop, approx. $33.33.",
        "€30.00 at Shop (~$33.33).",
        "€30.00 at Shop (≈ $33.33).",
        "- Shop: €30.00, about $33.33\n- Other: $45.00",
        "Shop asks €30.00, which is about $33.",  # an approximation may round further
        "EUR 30.00 (≈USD 33.33 at the reference rate).",  # the report's own token
        "€30.00 at Shop, about USD 33.33.",
    ],
)
def test_an_approximate_figure_marked_where_it_stands_passes(text):
    result = check_answer(DraftAnswer(text=text, cited=[], suggest_reason=None), approx_pool(), {})
    assert result.ok, result


@pytest.mark.parametrize(
    "text",
    [
        "Shop has it for $33.33.",
        "About this one: it is good. Shop has it for $33.33.",
        "- Shop: about €30.00\n- In dollars: $33.33",
        # A marker elsewhere in the sentence is not about the figure (review I1).
        "Here is what I found about partner offers: Shop lists it at $33.33 today.",
        "Shop sells it for $33.33 and it ships in about a week.",
        "Shop sells it for $33.33, around the corner from you.",
        "Shop: $33.33; about €30.00 locally.",
        "Shop has it for €30.00 ($33.33), about the same as ours.",
        "About $45.00 at home, Shop has it for $33.33.",
    ],
)
def test_an_unmarked_approximate_figure_fails_and_is_named_as_approximate(text):
    draft = DraftAnswer(text=text, cited=[], suggest_reason=None)
    result = check_answer(draft, approx_pool(), {})
    assert not result.ok
    assert [c.raw for c in result.unverified] == [c.raw for c in result.unmarked_approximate]
    final = finalize(draft, result, {}, partners_on=True, cards={})
    assert final.flagged == [c.raw for c in result.unverified]
    assert all(flag(c.raw) in final.text for c in result.unverified)


def test_an_approximation_rounded_the_wrong_way_fails():
    draft = DraftAnswer("Shop asks €30.00, which is about $34.", [], None)
    result = check_answer(draft, approx_pool(), {})
    assert [c.raw for c in result.unverified] == ["$34"] and not result.unmarked_approximate


def test_the_repair_note_tells_the_model_how_to_state_an_approximation():
    draft = DraftAnswer(text="It is $33.33, not $99.99.", cited=[], suggest_reason=None)
    result = check_answer(draft, approx_pool(), {})
    assert [c.raw for c in result.unverified] == ["$33.33", "$99.99"]
    assert [c.raw for c in result.unmarked_approximate] == ["$33.33"]
    note = repair_note(result)
    approximate_line = next(line for line in note.splitlines() if "approximate" in line)
    assert "$33.33" in approximate_line and '"about"' in approximate_line
    assert "merchant's own price" in approximate_line and "$99.99" not in approximate_line
    other_line = next(line for line in note.splitlines() if "match no number" in line)
    assert "$99.99" in other_line and "$33.33" not in other_line


def test_exact_evidence_needs_no_marker_even_when_an_approximation_matches():
    pool = approx_pool()
    pool.add_text("a native offer of 33.33")
    result = check_answer(DraftAnswer("It is $33.33.", [], None), pool, {})
    assert result.ok


def test_bare_values_are_classified_to_the_cent_or_their_written_precision():
    pool = approx_pool()
    assert pool.is_approximate_only(Decimal("33.33"))
    assert pool.classify(Decimal("33.330")) == "approximate"
    assert pool.classify(Decimal("33.3333")) is None  # more places than any value has
    assert pool.classify(Decimal("33.3")) is None  # a rounded converted figure is not one
    assert pool.classify(Decimal("45")) == "exact" and pool.classify(Decimal("30.0")) == "exact"
    assert pool.classify(Decimal("12.34")) is None


# --- the singular <source> tag -----------------------------------------------------------------


def test_the_singular_source_tag_is_the_block_and_is_withheld():
    d = parse_answer("It is $33.81.\n<source>B01MYTOKV8, fx-p1</source>")
    assert d.text == "It is $33.81." and d.cited == ["B01MYTOKV8", "fx-p1"] and d.loose_cited == []
    d = parse_answer("It is $33.81.\n<SOURCE>B01MYTOKV8</Source>\n<source>fx-p1")
    assert d.text == "It is $33.81." and d.cited == ["B01MYTOKV8", "fx-p1"]


def test_the_singular_tag_and_the_block_cite_together_once_each():
    d = parse_answer("Hi.<source>B01MYTOKV8</source><sources>B01MYTOKV8, fx-p1</sources>")
    assert d.text == "Hi." and d.cited == ["B01MYTOKV8", "fx-p1"]


def test_the_singular_tag_is_held_to_the_same_strict_rule():
    draft = parse_answer("It is $33.81.<source>B01MYTOKV8, B07KMVJJK7</source>")
    pool = NumberPool()
    pool.add_text('{"low": 33.81}')
    result = check_answer(draft, pool, {"B01MYTOKV8": "project-2020"})
    assert result.bad_citations == ["B07KMVJJK7"] and not result.ok
    final = finalize(
        draft, result, {"B01MYTOKV8": "project-2020"}, partners_on=False, cards={"B01MYTOKV8": CARD}
    )
    assert [c.product_id for c in final.citations] == ["B01MYTOKV8"]
    assert final.dropped == ["B07KMVJJK7"] and "source" not in final.text.lower()


def test_a_source_tag_next_to_a_suggestion_does_not_swallow_it():
    d = parse_answer("No.<source>B01MYTOKV8<suggest_partners>More colors</suggest_partners>")
    assert d.cited == ["B01MYTOKV8"] and d.suggest_reason == "More colors" and d.text == "No."


# --- "we don't carry" after a failed search ----------------------------------------------------

ABSENT = [
    "We don't carry that.",
    "Sorry, we do not carry hoverboards.",
    "WE DON'T HAVE any of those.",
    "We don’t sell it.",
    "We don't currently stock them.",
    "The store doesn't carry it.",
    "That item is not in our catalog.",
    "It isn't in our catalog.",
    "That's not something we carry.",
    "We don't have that.",
    "We don't have any of those in stock.",
]
PRESENT = [
    "We carry the Triple Eight helmet.",
    "Here is what we have: a helmet.",
    "We have a helmet in stock.",
    "Part of the store couldn't be searched just now.",
    "I didn't find it in the project catalog.",
    "We don't have a size chart for it.",
    "We don't have any photos of it.",
    "We don't have information about the weight in the listing.",
]


def _absence(text: str, **kwargs):
    return check_answer(DraftAnswer(text, [], None), NumberPool(), {}, **kwargs)


@pytest.mark.parametrize("text", ABSENT)
def test_an_absence_claim_after_a_failed_search_is_flagged(text):
    result = _absence(text, search_failed=True)
    assert result.absence_after_failed_search and not result.ok
    assert result.unverified == [] and result.bad_citations == []


@pytest.mark.parametrize("text", ABSENT)
def test_an_absence_claim_when_every_search_ran_passes(text):
    assert _absence(text, search_failed=False).ok and _absence(text).ok


@pytest.mark.parametrize("text", PRESENT)
def test_no_absence_claim_after_a_failed_search_passes(text):
    assert _absence(text, search_failed=True).ok


def test_the_absence_repair_note_says_part_of_the_store_was_not_searched():
    note = repair_note(_absence("We don't carry that.", search_failed=True))
    assert "couldn't be searched just now" in note and "whole answer" in note
    assert "searches that did run" in note
    assert "Partners" not in note and "calculate" not in note


# --- the Partners button described with no tag -------------------------------------------------

PROSE = [  # calls to action
    "Tap the Partners button to see other stores.",
    "You can turn on Partners to check other merchants.",
    "Turn on the Partners toggle.",
    "Switch on partner search and I'll look.",
    "Try partner search for it.",
    "Press Partners and I'll look.",
    "Please click the Partners button.",
    "Turn Partners on and ask again.",
]
NO_PROSE = [  # statements, and answers with no mention
    "We carry the Triple Eight helmet.",
    "Our partner program is not part of this answer.",
    "The helmet ships from a partner of the manufacturer.",
    "We don't carry it.",
    "Partner search is off, so I looked only in our store.",
    "The Partners button searches other stores, live, when you turn it on.",
    "I can't search partners myself; that happens when you start it.",
    "Partner search covers other merchants and shows their current prices.",
]


def _partner(text: str, reason: str | None = None, **kwargs):
    draft = DraftAnswer(text, [], reason)
    return check_answer(draft, NumberPool(), {}, **kwargs)


@pytest.mark.parametrize("text", PROSE)
def test_partner_prose_without_the_tag_is_flagged_while_partners_are_off(text):
    result = _partner(text, partners_suggestable=True)
    assert result.partner_prose_without_tag and not result.ok
    assert result.unverified == [] and result.bad_citations == []


@pytest.mark.parametrize("text", PROSE)
def test_partner_prose_passes_with_the_tag_or_with_partners_on(text):
    assert _partner(text, "Partners may have it", partners_suggestable=True).ok
    assert _partner(text, "", partners_suggestable=True).ok  # a tag is a tag
    assert _partner(text, partners_suggestable=False).ok  # partners on, or not wired
    assert _partner(text).ok


@pytest.mark.parametrize("text", NO_PROSE)
def test_no_partner_prose_passes(text):
    assert _partner(text, partners_suggestable=True).ok


def test_the_partner_repair_note_asks_for_the_tag_and_to_drop_the_prose():
    note = repair_note(_partner("Tap the Partners button.", partners_suggestable=True))
    assert "<suggest_partners>" in note and "only way" in note
    assert "take the instruction out" in note
    assert "whole answer" in note and "couldn't be searched" not in note


# --- the rules share the one repair round ------------------------------------------------------


def test_one_note_carries_every_flag_and_the_text_is_left_alone():
    draft = DraftAnswer(
        "We don't carry that. Tap the Partners button. It is $34.00.", ["B07KMVJJK7"], None
    )
    result = check_answer(draft, NumberPool(), {}, search_failed=True, partners_suggestable=True)
    assert result.absence_after_failed_search and result.partner_prose_without_tag
    note = repair_note(result)
    assert note.count("whole answer") == 1 and note.count("did not pass") == 1
    for phrase in ("$34.00", "B07KMVJJK7", "couldn't be searched just now", "<suggest_partners>"):
        assert phrase in note
    # A failed repair keeps today's behaviour: finalize touches neither prose rule's text.
    final = finalize(draft, result, {}, partners_on=False, cards={})
    assert "We don't carry that. Tap the Partners button." in final.text


def test_partner_prose_is_skipped_when_the_shopper_names_partners():
    flagged = "Tap the Partners button to see other stores."
    for asked in (
        "What does the Partners button do?",
        "can you check partners?",
        "PARTNER search?",
    ):
        assert _partner(flagged, partners_suggestable=True, shopper_text=asked).ok
    assert not _partner(flagged, partners_suggestable=True, shopper_text="Do you sell jetpacks?").ok


# --- an answer that names products cites them --------------------------------------------------

# The saved case (Dec 9, 12:56): "I'm looking for an electric tooth brush that will last more than
# just a few days". Three searches (two of the project catalog, one of the extended range) and
# one get_products of four; the answer named three products with prices and cited none, so the
# shopper saw no cards. These are the turn's observed products, their titles and prices as the
# records give them.
UNCITED_QUESTION = (
    "I'm looking for an electric tooth brush that will last more than just a few days"
)
UNCITED_OBSERVED = {
    "project-2020": {
        "B00ZPS8YEG": ("Brush Buddies Shopkins Brite Beatz Toothbrush", 8.54),
        "B00BHHLQ5I": ("Dynamite 1200mAh 7.2V NiMH Battery Long with EC3: Minis, DYN1473", 18.99),
        "B07L76SGH4": (
            "Henoh Electric Scooter, 8.5 inch Tire 20 Miles Long-Range PANASONIC Battery, Up to "
            "22 MPH, Easy Fold and Carry Design, Ultra-Lightweight Aluminum Alloy",
            89.99,
        ),
        "B000XFERPG": ("Spektrum 6.0V NiMh 2700mAh Receiver Pack", 9.99),
        "B002IPGW4S": ("Power Wheels Toddler 6-Volt Rechargeable Replacement Battery", 32.69),
        "B0051VV3BS": ("Hitec RCD 44154 EH Battery Balancer Adapter for X4 Charger", 8.66),
        "B004YNQXFK": (
            "Venom 25C 2S 4100mAh 7.4V Hard Case LiPo Battery with Universal Plug 2.0 (Traxxas / "
            "Deans / EC3)",
            44.99,
        ),
        "B001GIQVRG": (
            "Brilliant Baby’s 1st Toothbrush Teether - Premium Silicone First Toothbrush for "
            "Babies and Toddlers - Kids Love Them, Blue, 1 Count",
            7.86,
        ),
        "B00CCQ5NX4": ("Bright Starts Vibrations Teether, (Style may vary)", 6.92),
        "B0752YJF1X": (
            "oogaa Home Octopus Teether Easy Clean, Baby Safe High-Grade Silicone, Green",
            8.99,
        ),
        "B07M7D6PY3": (
            "Itzy Ritzy Teething Ball & Training Toothbrush – Silicone, BPA-Free Bitzy Biter "
            "Lemon-Shaped Teething Ball Featuring Multiple Textures to Soothe Gums",
            13.50,
        ),
        "B000Z9449Y": ("Case-Soap - 1 - each (Assorted Colors)", 6.99),
        "B019EGMUOY": (
            "Bumkins Silicone Teether, Textured, Soft, Flexible, Bacteria Resistant – Whale",
            6.95,
        ),
        "B0752QVJ9V": ("Oli & Carol Origami Boat, Mint", 16.92),
    },
    "extended-2023": {
        "B0C6J63P1M": (
            "Philips One by Sonicare Rechargeable Toothbrush, Shadow Black, HY1200/06",
            29.96,
        ),
        "B0BXRB6QC1": (
            "Oral-B 7500 Electric Toothbrush with Replacement Brush Heads and Travel Case, "
            "Rose Gold",
            134.94,
        ),
        "B08L7K1GY7": (
            "kingheroes Electric Toothbrush Set, Sonic Toothbrush with 4 Modes, 42000 VPM Motor, "
            "One Charge for 60 Days, Comes with 8 Brush Heads & Travel Case (White)",
            16.99,
        ),
        "B0C7JVZW98": (
            "7AM2M Sonic Electric Toothbrush with 6 Brush Heads for Adults Kids, One Charge for "
            "100 Days, IPX7 Waterproof, 5 Modes with 2 Minutes Build in Smart Timer,Electric "
            "Toothbrushes(Midnight Black)",
            23.99,
        ),
        "B00F9X34XS": (
            "Electric Toothbrush, Oral-B 7000 SmartSeries Black Electronic Power Rechargeable "
            "Toothbrush with Bluetooth Connectivity Powered by Braun , 8 Piece Set",
            218.49,
        ),
        "B083FWP5FK": (
            "Philips Sonicare DailyClean 1100 Rechargeable Electric Power Toothbrush, White, "
            "HX3411/04",
            28.5,
        ),
        "B0BJ24P169": (
            "Oral-B Genius X Limited, Electric Toothbrush with Artificial Intelligence, "
            "Rechargeable Toothbrush (1) Replacement Brush Head, Travel Case, White",
            199.99,
        ),
        "B08BJSKWT2": (
            "Philips Sonicare ProtectiveClean 5100 Gum Health, Rechargeable Electric Power "
            "Toothbrush, Black, HX6850/60",
            89.96,
        ),
    },
}
UNCITED_ANSWER = (
    "Found some good ones with long battery life, all from our extended range:\n\n"
    "- **7AM2M Sonic Electric Toothbrush** – $23.99 (2023 listing). One charge reportedly lasts up "
    "to 100 days of normal use (the listing says 90–100 days), it's IPX7 waterproof, has 5 modes "
    "and a 2-minute timer, and comes with 6 replacement heads (~18 months' worth) plus a 1-year "
    "warranty per the listing. Rated 4.4 from ~19,300 ratings.\n"
    "- **kingheroes Sonic Electric Toothbrush Set** – $16.99 (2023 listing). The listing claims "
    "42,000 vibrations per minute, 4 modes, roughly 2 months on one charge, and includes 8 brush "
    "heads and a travel case. Rated 4.4 from ~6,000 ratings.\n"
    "- **Philips One by Sonicare** – $29.96 (2023 listing). A slimmer, travel-friendly option "
    "with up to 30 days of battery life, a 2-minute timer and its own USB charger. Rated 4.5 from "
    "~22,800 ratings.\n\n"
    "If long time between charges is what matters most, the 7AM2M is the standout — 90+ days per "
    "charge beats everything else here. And since you mentioned lasting beyond a few days rather "
    "than just the battery: the 7AM2M's six spare heads also cover about 18 months of brushing, "
    "so you won't be out of usable parts anytime soon."
)
NAMED_IN_ORDER = ["B0C7JVZW98", "B08L7K1GY7", "B0C6J63P1M"]


def uncited_cards() -> dict[str, ProductCard]:
    return {
        product_id: ProductCard(
            product_id=product_id,
            source=catalog,
            title=title,
            price_low=price,
            price_high=price,
            listed_year=2020 if catalog == "project-2020" else 2023,
        )
        for catalog, products in UNCITED_OBSERVED.items()
        for product_id, (title, price) in products.items()
    }


def uncited_check(text: str, **kwargs) -> tuple[DraftAnswer, CheckResult]:
    cards = uncited_cards()
    citable = {product_id: card.source for product_id, card in cards.items()}
    pool = NumberPool()
    pool.add_text(" ".join(f"{card.price_low}" for card in cards.values()))
    pool.add_text("ratings 4.4, 4.4 and 4.5")  # the three records' ratings
    draft = parse_answer(text)
    kwargs.setdefault("shopper_text", UNCITED_QUESTION)
    return draft, check_answer(draft, pool, citable, observed=cards, **kwargs)


def test_the_saved_uncited_answer_fails_and_names_the_three_products_it_recommends():
    draft, result = uncited_check(UNCITED_ANSWER)
    assert not result.ok and result.unverified == [] and result.bad_citations == []
    assert result.uncited == NAMED_IN_ORDER and result.named == NAMED_IN_ORDER
    # Read with get_products but never named: never flagged, never cited.
    assert "B08BJSKWT2" not in result.uncited
    note = repair_note(result, uncited_cards())
    assert "cites none of them" in note and "<sources>ID, ID</sources>" in note
    assert 'B0C7JVZW98 ("7AM2M Sonic Electric Toothbrush with 6 Brush Heads for' in note
    assert 'B0C6J63P1M ("Philips One by Sonicare Rechargeable Toothbrush, Shadow' in note
    assert "end with an empty <sources></sources>" in note and "keep it as it is" not in note
    assert note.endswith("in the same format.")


def test_the_same_answer_with_its_sources_passes():
    _, result = uncited_check(f"{UNCITED_ANSWER}\n<sources>{', '.join(NAMED_IN_ORDER)}</sources>")
    assert result.ok and result.uncited == [] and result.named == []
    # One valid citation is enough: the rule is about an answer that cites nothing.
    _, partly = uncited_check(f"{UNCITED_ANSWER}\n<sources>B0C6J63P1M</sources>")
    assert partly.ok


def test_an_answer_still_citing_nothing_gets_citations_for_what_it_clearly_names():
    draft, result = uncited_check(UNCITED_ANSWER)
    cards = uncited_cards()
    citable = {product_id: card.source for product_id, card in cards.items()}
    final = finalize(draft, result, citable, partners_on=False, cards=cards)
    assert [c.product_id for c in final.citations] == NAMED_IN_ORDER
    assert final.attached == NAMED_IN_ORDER and final.dropped == []
    assert all(
        c.card == cards[c.product_id] and c.catalog == "extended-2023" for c in final.citations
    )


def test_code_never_adds_a_citation_to_an_answer_that_cites_something():
    draft, result = uncited_check(f"{UNCITED_ANSWER}\n<sources>B0C6J63P1M</sources>")
    cards = uncited_cards()
    citable = {product_id: card.source for product_id, card in cards.items()}
    final = finalize(draft, result, citable, partners_on=False, cards=cards)
    assert [c.product_id for c in final.citations] == ["B0C6J63P1M"] and final.attached == []


@pytest.mark.parametrize(
    ("text", "clear", "mentioned"),
    [
        # Name and price in one sentence: a title word no other observed title has, and its price.
        ("The DailyClean 1100 is $28.50.", ["B083FWP5FK"], ["B083FWP5FK"]),
        ("Our Oral-B 7500 Electric Toothbrush is $134.94.", ["B0BXRB6QC1"], ["B0BXRB6QC1"]),
        # The start of a title, written as a name, that no other title has.
        ("Brush Buddies Shopkins Brite Beatz Toothbrush is fun.", ["B00ZPS8YEG"], ["B00ZPS8YEG"]),
        # A price alone, or a model code alone, may name a product: a repair, never a citation.
        ("The cheapest is $16.99.", [], ["B08L7K1GY7"]),
        ("Try the 7AM2M.", [], ["B0C7JVZW98"]),
        # A title run that isn't the title's start ("Sonic Electric Toothbrush" of the 7AM2M).
        ("A Sonic Electric Toothbrush lasts.", [], ["B0C7JVZW98"]),
        # A run several titles share ("Philips Sonicare"), lowercase prose, and the absence of a
        # product: none names one.
        ("The Philips Sonicare line is popular.", [], []),
        ("a long battery life and a travel case", [], []),
        ("For long battery life, look at **Long Battery Life** models.", [], []),
        ("We don't carry the Brush Buddies Shopkins Toothbrush.", [], ["B00ZPS8YEG"]),
        ("We don't carry anything like that.", [], []),
    ],
)
def test_named_products_prefers_precision(text, clear, mentioned):
    found = named_products(text, uncited_cards(), shopper_text=UNCITED_QUESTION)
    assert (found.clear, found.mentioned) == (clear, mentioned)


def test_the_shoppers_own_words_never_name_a_product():
    # "Do you sell the PlayStation 5 console?" with only accessories observed: the answer
    # repeating the shopper's words names no listing.
    cards = {
        "B0TESTPS51": ProductCard(
            product_id="B0TESTPS51",
            source="extended-2023",
            title="PlayStation 5 Console Cover, Dust Proof",
            price_low=12.99,
            price_high=12.99,
            listed_year=2023,
        )
    }
    asked = "Do you sell the PlayStation 5 Console?"
    found = named_products("We don't carry the PlayStation 5 Console.", cards, shopper_text=asked)
    assert found.clear == [] and found.mentioned == []
    named = named_products(
        "We don't carry it, but the PlayStation 5 Console Cover is $12.99.",
        cards,
        shopper_text=asked,
    )
    assert named.clear == ["B0TESTPS51"]


def test_no_observed_products_or_none_named_passes():
    draft = parse_answer("Flow is an online store.")
    assert check_answer(draft, NumberPool(), {}, observed={}).ok
    assert check_answer(draft, NumberPool(), {}, observed=uncited_cards()).ok
    # Without `observed` the rule checks nothing (callers that don't pass it).
    _, result = uncited_check(UNCITED_ANSWER)
    plain = check_answer(parse_answer(UNCITED_ANSWER), NumberPool(), {})
    assert result.uncited and plain.uncited == [] and plain.named == []


# The baby-bottle test (Dec 9, the lead's session): the answer offers the right nipple (Level 2,
# narrow) and rules out another (Level 4, wide-neck, 9m+). A product mentioned only to rule it out
# gets no card, so code must never cite it.
BOTTLE_QUESTION = (
    "He's 3 months and fussing at his bottle. The flow seems too slow. What do I need?"
)
BOTTLE_OBSERVED = {
    "B0C66LKVB9": (
        "Dr. Brown’s Natural Flow Level 2 Narrow Baby Bottle Silicone Nipple, Medium Flow, 3m+, "
        "100% Silicone Bottle Nipple, 6 Count (Pack of 1)",
        10.99,
    ),
    "B0C4X2MTV4": (
        "Dr. Brown’s Natural Flow Level 4 Wide-Neck Baby Bottle Silicone Nipple, Fast Flow, 9m+, "
        "100% Silicone Bottle Nipple, 6 Pack",
        14.49,
    ),
    "B0BZXB1CK6": (
        "MAM Bottle Nipples Slow Flow Nipple Level 1, for Newborns and Older, SkinSoft Silicone "
        "Nipples for Baby Bottles, Fits All MAM Bottles, 2 Pack",
        6.16,
    ),
    "B0C7SJXPFY": (
        "Philips AVENT Natural Response Baby Bottle Nipples Flow 2, 0M+, 4pk, SCY962/04",
        11.89,
    ),
    "B00DHC57CO": (
        "Philips Avent Natural Baby Bottle Fast Flow Nipple, 6M+, Flow 4, SCF654/43, (Pack of 4)",
        18.99,
    ),
    "B0044XE67W": ("Philips AVENT BPA Free Classic Fast Flow Nipple, 2-Pack", 12.87),
}
# Run A5's answer as the shopper saw it (it cited both; here it cites nothing, as after a failed
# repair).
BOTTLE_A5 = (
    "The photo shows four Dr. Brown's Natural Flow bottles — matching nipples are our best bet "
    "here, and we carry those in our extended range. Since he's 3 months, the Dr. Brown's Level 2 "
    "Medium Flow nipple ($10.99, 2023 listing) is the one whose suggested age starts right around "
    "where he is — its listing notes each level keeps a consistent flow rate so babies feed at "
    "their own pace, and adds that \"baby's preferred flow rate may vary.\" It's soft 100% "
    "silicone, BPA free, and fits all Dr. Brown's narrow bottles.\n\n"
    "One caution: the Dr. Brown's Level 4 Fast Flow nipples ($14.49, 2023 listing) are suggested "
    "for 9 months+, and they fit only Options+ wide-neck bottles — likely both too big for him "
    "now. I can't tell the exact bottle model from the photo, so double-check whether yours is a "
    "narrow or wide-neck bottle before ordering.\n\n"
    "Both are from our extended range, if you'd like me to add either to your cart."
)
# Run A1's rule-out: "I'd skip ...".
BOTTLE_A1 = (
    "That photo looks like Dr. Brown's Natural Flow bottles with the internal-vent system — and "
    "good news: the very next step up exists for exactly this age. We don't carry replacement "
    "nipples ourselves, but our extended range has Dr. Brown's **Level 2 Narrow Nipple, Medium "
    "Flow** ($10.99, 2023 listing) — it fits all Dr. Brown's narrow bottles.\n\n"
    "One caution: I'd skip the faster Dr. Brown's **Level 4 Wide-Neck Fast Flow** nipple we "
    "found ($14.49) — its listing rates it for 9 months+, likely too much flow for a 3-month-old."
)


def bottle_cards() -> dict[str, ProductCard]:
    return {
        product_id: ProductCard(
            product_id=product_id,
            source="extended-2023",
            title=title,
            price_low=price,
            price_high=price,
            listed_year=2023,
        )
        for product_id, (title, price) in BOTTLE_OBSERVED.items()
    }


@pytest.mark.parametrize("answer", [BOTTLE_A5, BOTTLE_A1])
def test_code_never_cites_a_product_the_answer_rules_out(answer):
    cards = bottle_cards()
    citable = {product_id: card.source for product_id, card in cards.items()}
    pool = NumberPool()
    pool.add_text("10.99 14.49 100")
    draft = parse_answer(answer)
    result = check_answer(draft, pool, citable, observed=cards, shopper_text=BOTTLE_QUESTION)
    # Both are named, so the uncited answer goes back once; the repair note lists both and says
    # to leave out a product mentioned only to rule it out.
    assert result.uncited == ["B0C66LKVB9", "B0C4X2MTV4"]
    assert "Leave out a product you mention only to rule it out" in repair_note(result, cards)
    # If it still cites nothing, code cites only the product the answer offers.
    assert result.named == ["B0C66LKVB9"]
    final = finalize(draft, result, citable, partners_on=False, cards=cards)
    assert [c.product_id for c in final.citations] == ["B0C66LKVB9"] == final.attached


def test_without_the_rule_out_the_same_sentence_would_name_the_product():
    # What the rule-out filter keeps out: the Level 4 sentence names it with its price and a word
    # only its title has ("wide"), so stated plainly it is named clearly.
    plain = "The Dr. Brown's Level 4 Fast Flow nipples ($14.49) fit Options+ wide-neck bottles."
    assert named_products(plain, bottle_cards()).clear == ["B0C4X2MTV4"]
    # Only the final period changes: "Dr." and "$14.49" keep theirs.
    for ruled in (
        f"One caution: {plain}",
        plain.replace("fit Options+", "fit only Options+"),
        plain[:-1] + ", so I'd skip them.",
        plain[:-1] + ", too big a jump for now.",
    ):
        found = named_products(ruled, bottle_cards())
        assert found.clear == [] and found.mentioned == ["B0C4X2MTV4"], ruled


def test_each_rule_out_variant_needs_the_filter():
    # Every variant above still names the Level 4 when the filter finds no rule-out, so each one
    # tests the filter (a variant that broke the name-and-price match would pass with it off).
    plain = "The Dr. Brown's Level 4 Fast Flow nipples ($14.49) fit Options+ wide-neck bottles."
    variants = (
        f"One caution: {plain}",
        plain.replace("fit Options+", "fit only Options+"),
        plain[:-1] + ", so I'd skip them.",
        plain[:-1] + ", too big a jump for now.",
    )
    import nackshop.agent.checks as checks

    real = checks._ruled_out_spans
    try:
        checks._ruled_out_spans = lambda text: checks._RuledOut([], [])
        for variant in variants:
            assert named_products(variant, bottle_cards()).clear == ["B0C4X2MTV4"], variant
    finally:
        checks._ruled_out_spans = real


# --- the code fallback never cites a ruled-out product (the review's I1) -------------------------

LEVEL_4 = "The Dr. Brown's Level 4 Wide-Neck nipple ($14.49)"


@pytest.mark.parametrize(
    "sentence",
    [
        f"{LEVEL_4} is over your budget.",
        f"{LEVEL_4} is above your $12 budget.",
        f"{LEVEL_4} is outside your budget.",
        f"{LEVEL_4} is not a match for narrow bottles.",
        f"{LEVEL_4} would not suit narrow bottles.",
        f"{LEVEL_4} wouldn't fit narrow bottles.",
        f"{LEVEL_4} is meant for older babies, 9 months and up.",
        f"{LEVEL_4} is for wide-neck bottles only.",
        f"{LEVEL_4} fits Options+ wide-neck bottles only.",
        f"{LEVEL_4} may be a bit soon for a 3-month-old.",
        f"One heads-up: {LEVEL_4} lists 9 months and up.",
    ],
)
def test_more_rule_out_phrasings_keep_code_from_citing(sentence):
    found = named_products(sentence, bottle_cards(), shopper_text=BOTTLE_QUESTION)
    assert found.clear == [] and found.mentioned == ["B0C4X2MTV4"]


@pytest.mark.parametrize(
    "sentence",
    [
        f"{LEVEL_4} fits Options+ wide-neck bottles.",
        f"{LEVEL_4} is made for babies 9 months and older.",
        f"{LEVEL_4} is great for travel and only $14.49 here.",
        f"{LEVEL_4} is the only fast-flow nipple for wide-neck bottles.",
    ],
)
def test_an_offer_with_similar_words_is_still_named(sentence):
    # Precision first, but not every "only" or "older" rules a product out.
    assert named_products(sentence, bottle_cards()).clear == ["B0C4X2MTV4"]


def test_a_pronoun_led_rule_out_carries_back_to_the_product_named_before_it():
    text = (
        "We carry the Dr. Brown's Level 2 Narrow nipple at $10.99, which fits your narrow "
        "bottles. There's also the Dr. Brown's Level 4 Wide-Neck nipple at $14.49. It is for "
        "wide-neck bottles, so it would not suit yours."
    )
    found = named_products(text, bottle_cards(), shopper_text=BOTTLE_QUESTION)
    assert found.clear == ["B0C66LKVB9"]
    assert found.mentioned == ["B0C66LKVB9", "B0C4X2MTV4"]


# Round 2's find-01, repeat 1 (Dec 9): the model rightly left the Pet Mazes pad uncited ("so it may
# feel geared a bit older"). A part of that turn's observed products, their titles and prices as the
# records give them.
PAINTS_QUESTION = "Do you have any paints for a 3-year-old for $5 or less?"
PAINTS_OBSERVED = {
    "B0044SH6JC": ("Crayola Watercolor, Green Watercolor Refill, 6 Pans", 4.99),
    "B0044SAUK4": ("Crayola Oval Pans Watercolor Refills, Violet Purple", 4.48),
    "B0120Z9DDC": (
        "Melissa & Doug On the Go Water Wow! Pet Mazes Activity Pad (The Original Reusable "
        "Coloring Book, Refillable Water Pen, Great Gift for Girls and Boys - Best for 3, 4, 5, 6, "
        "and 7 Year Olds)",
        4.85,
    ),
    "B078XXY69N": (
        "Melissa & Doug On The Go Water Wow! Adventure Activity Pad (Reusable Water-Reveal "
        "Coloring Book, Refillable Water Pen, Great Gift for Girls and Boys - Best for 3, 4, 5, 6, "
        "and 7 Year Olds)",
        4.99,
    ),
    "B009B7M4Q6": (
        "Melissa & Doug On the Go Color by Numbers Kids' Design Board - Unicorns, Ballet, Kittens, "
        "and More (Great Gift for Girls and Boys - Best for 5, 6, 7, 8, 9 Year Olds and Up)",
        4.99,
    ),
    "B008OCJC2I": (
        "PRANG Ready-to-Use Washable Tempera Paint, 32-Ounce Bottle, Green (10904)",
        4.49,
    ),
}
PAINTS_ANSWER = (
    "Yes! A few right at that price, and each one states an age starting at 36 months:\n\n"
    "- **Crayola Watercolor Refill, Green, 6 Pans** – $4.99, non-toxic semimoist pans; the "
    "listing rates them 36 months–15 years and calls them washable.\n"
    "- **Crayola Oval Pans Watercolor Refills, Violet Purple** – $4.48, same deal in purple.\n"
    "- **Melissa & Doug Water Wow! Adventure Activity Pad** – $4.99, a no-mess paint-with-water "
    "book with reusable pages and a chunky water pen; listed for 36 months–7 years. (Its sister "
    "pad, Pet Mazes, is $4.85, but its listing says 4–6 years, so it may feel geared a bit "
    "older.)\n\n"
    "If you'd rather have classic bottle paint than watercolors or paint books, I can look for "
    "washable tempera too — just say the word."
)


def test_the_eval_answers_ruled_out_sister_pad_is_never_cited_by_code():
    cards = {
        pid: ProductCard(
            product_id=pid,
            source="project-2020",
            title=title,
            price_low=price,
            price_high=price,
            listed_year=2020,
        )
        for pid, (title, price) in PAINTS_OBSERVED.items()
    }
    found = named_products(PAINTS_ANSWER, cards, shopper_text=PAINTS_QUESTION)
    assert "B0120Z9DDC" in found.mentioned and "B0120Z9DDC" not in found.clear
    # The pad it offers is named in the unit before, but the rule-out names its own product.
    assert found.clear[:2] == ["B0044SH6JC", "B0044SAUK4"]


def test_an_empty_sources_block_is_the_model_citing_nothing_on_purpose():
    empty = parse_answer("We have it.\n<sources></sources>")
    assert empty.sources_block and empty.cited == [] and empty.text == "We have it."
    assert not parse_answer("We have it.").sources_block
    assert parse_answer("We have it.\n<sources>B01MYTOKV8</sources>").sources_block
    none = parse_answer("We have it.\n<sources>none</sources>")
    assert none.sources_block and none.cited == [] and none.text == "We have it."


def test_code_cites_nothing_after_an_empty_sources_block():
    # The heuristic sees no rule-out in "its listing says 9 months and up", so only the model's
    # empty block keeps the Level 4 card off an answer that offers nothing. That block is the
    # model's "none", on a first draft too: no repair round for it (the re-review's N2).
    cards = bottle_cards()
    citable = {product_id: card.source for product_id, card in cards.items()}
    pool = NumberPool()
    pool.add_text("14.49 9")
    text = (
        "The Dr. Brown's Level 4 Wide-Neck nipple is $14.49, and its listing says 9 months and up."
    )
    assert named_products(text, cards).clear == ["B0C4X2MTV4"]
    for raw, uncited, attached in (
        # no block: a format failure, as in the 12:56 case: a repair, then code's citation
        (text, ["B0C4X2MTV4"], ["B0C4X2MTV4"]),
        (f"{text}\n<sources></sources>", [], []),
        (f"{text}\n<sources>none</sources>", [], []),
    ):
        draft = parse_answer(raw)
        result = check_answer(draft, pool, citable, observed=cards, shopper_text=BOTTLE_QUESTION)
        assert result.uncited == uncited and result.bad_citations == []
        assert result.ok == (not uncited)
        final = finalize(draft, result, citable, partners_on=False, cards=cards)
        assert final.attached == attached
        assert [c.product_id for c in final.citations] == attached


# --- name and price needs a price only one product has (the review's I2) -------------------------

BATH = {
    "B0000000A1": ("Zest Rubber Duck Bath Toy", 9.99),
    "B0000000B2": ("Munchkin Floating Boat Bath Toy for Toddlers", 9.99),
}


def bath_cards(prices: dict[str, float] | None = None) -> dict[str, ProductCard]:
    return {
        pid: ProductCard(
            product_id=pid,
            source="project-2020",
            title=title,
            price_low=(prices or {}).get(pid, price),
            price_high=(prices or {}).get(pid, price),
            listed_year=2020,
        )
        for pid, (title, price) in BATH.items()
    }


def test_a_shared_price_names_neither_product_by_a_word_alone():
    cards = bath_cards()
    # "toddlers" is a word only the boat's title has, and $9.99 is its price too: the boat is
    # still not named. The duck is, by the start of its title.
    found = named_products(
        "For toddlers, the Zest Rubber Duck at $9.99 is a classic.", cards, shopper_text="bath toy"
    )
    assert found.clear == ["B0000000A1"]
    vague = named_products("The duck at $9.99 floats well, and toddlers love it.", cards)
    assert vague.clear == [] and vague.mentioned == ["B0000000A1", "B0000000B2"]
    # With a price only the duck has, a word of its title is enough.
    alone = named_products("The duck at $9.99 floats well.", bath_cards({"B0000000B2": 12.99}))
    assert alone.clear == ["B0000000A1"]


def test_attributed_prices_reads_whose_price_each_figure_is():
    cards = bath_cards({"B0000000B2": 12.99})
    text = (
        "The Zest Rubber Duck is $9.99, and the Munchkin boat is $12.99. The duck I'd skip at "
        "$9.99. Something else is $12.99."
    )
    got = [(c.raw, named) for c, named in attributed_prices(text, cards)]
    assert got == [
        ("$9.99", ["B0000000A1"]),
        ("$12.99", ["B0000000B2"]),
        ("$9.99", ["B0000000A1"]),  # a rule-out still says whose price it is
        ("$12.99", []),  # no product named in its sentence
    ]
    # A misattribution: the boat's price said of the duck names no product it belongs to.
    wrong = attributed_prices("The Zest Rubber Duck is $12.99.", cards)
    assert [(c.raw, named) for c, named in wrong] == [("$12.99", [])]
