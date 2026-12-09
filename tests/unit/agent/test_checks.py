import time
from decimal import Decimal

import pytest

from nackshop.agent.checks import (
    CheckResult,
    DraftAnswer,
    NumberPool,
    check_answer,
    evidence_numbers,
    finalize,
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
