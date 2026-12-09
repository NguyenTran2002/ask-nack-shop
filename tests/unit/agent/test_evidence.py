from datetime import UTC, datetime

from nackshop.agent.cards import card_from_hit, card_from_partner, card_from_record
from nackshop.agent.cart import add_to_cart
from nackshop.agent.checks import DraftAnswer, check_answer, number_claims
from nackshop.agent.evidence import ORDER_RULE_MESSAGE, TurnEvidence
from nackshop.agent.prompts import render_cart_tail
from nackshop.agent.tools import ToolOutcome
from nackshop.contracts.cart import Cart
from nackshop.contracts.partners import PartnerOffer, PartnerReport
from nackshop.contracts.retrieval import Hit
from nackshop.testing.fixtures import fixture_records
from nackshop.testing.partners import fixture_partner_products

HIT = Hit(product_id="B01MYTOKV8", catalog="project-2020", score=1.0, title="Triple Eight")


def report() -> PartnerReport:
    return PartnerReport(
        query_understood="a black skate helmet",
        records=fixture_partner_products()[:2],  # fx-p1 ($42.00, $24.50), fx-p2 ($39.95, $21.00)
        text="Two partner helmets.",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
        catalog_calls=1,
    )


def outcome(content: str, *, is_error: bool = False, **fields) -> ToolOutcome:
    values = {"summary": "", "product_ids": [], "citable": {}, "searched": []}
    return ToolOutcome(content=content, is_error=is_error, **{**values, **fields})


def supported(evidence: TurnEvidence, text: str) -> bool:
    [claim] = number_claims(text)
    return evidence.pool.supports(claim)


def test_shopper_numbers_and_partner_reports_seed_the_evidence():
    ev = TurnEvidence(
        shopper_texts=["My budget is $45.50, or 10% less"], partner_reports=[report()]
    )
    assert supported(ev, "$45.50") and supported(ev, "10%")
    assert supported(ev, "$42.00") and supported(ev, "$21")  # the reports' offers
    assert not supported(ev, "$99.99")
    assert ev.citable == {"fx-p1": "partner", "fx-p2": "partner"}


def test_successful_outcomes_add_numbers_and_citable_ids():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    ev.add(
        outcome(
            '{"hits":[{"product_id":"B01MYTOKV8","price":{"low":33.81}}]}',
            citable={"B01MYTOKV8": "project-2020"},
            searched=["project-2020"],
        ),
        0,
    )
    assert supported(ev, "$33.81")
    assert ev.citable == {"B01MYTOKV8": "project-2020"}


def test_error_outcomes_add_nothing():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    ev.add(
        outcome(
            '{"error": "k must be at most 77.77"}',
            is_error=True,
            citable={"B01MYTOKV8": "project-2020"},
            searched=["project-2020"],
            cards={"B01MYTOKV8": card_from_hit(HIT)},
        ),
        0,
    )
    assert not supported(ev, "$77.77")
    assert ev.citable == {} and ev.cards == {}
    assert ev.order_refusal(["extended-2023"], 1) == ORDER_RULE_MESSAGE


def test_the_order_rule_opens_the_extended_range_in_a_later_step():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    assert ev.order_refusal(["project-2020"], 0) is None
    assert ev.order_refusal(["extended-2023"], 0) == ORDER_RULE_MESSAGE
    assert ev.order_refusal(["project-2020", "extended-2023"], 0) == ORDER_RULE_MESSAGE
    ev.add(outcome('{"field":"category","counts":[]}', searched=["project-2020"]), 2)
    assert ev.order_refusal(["extended-2023"], 2) == ORDER_RULE_MESSAGE  # same step
    assert ev.order_refusal(["extended-2023"], 3) is None
    assert ev.order_refusal(["project-2020", "extended-2023"], 3) is None


def test_an_extended_only_search_does_not_open_the_extended_range():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    ev.add(outcome('{"hits":[]}', searched=["extended-2023"]), 0)
    assert ev.order_refusal(["extended-2023"], 1) == ORDER_RULE_MESSAGE


def test_the_order_rule_message_names_both_catalogs():
    assert "project-2020" in ORDER_RULE_MESSAGE and "extended-2023" in ORDER_RULE_MESSAGE


def test_partner_text_enters_the_pool_unescaped():
    # An ASCII-escaped rendering would read \u2019 and put 2019 in the pool.
    products = fixture_partner_products()[:1]
    products[0].title = "Kids’ helmet"
    rich = report().model_copy(update={"records": products})
    ev = TurnEvidence(shopper_texts=[], partner_reports=[rich])
    assert not supported(ev, "$2019")


def test_every_citable_id_has_a_card():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[report()])
    assert set(ev.cards) == set(ev.citable) == {"fx-p1", "fx-p2"}
    assert ev.cards["fx-p1"].merchant == "Skate Supply Co" and ev.cards["fx-p1"].price_low == 42.0
    ev.add(
        outcome(
            '{"hits":[]}',
            citable={"B01MYTOKV8": "project-2020"},
            cards={"B01MYTOKV8": card_from_hit(HIT)},
            searched=["project-2020"],
        ),
        0,
    )
    assert set(ev.cards) == set(ev.citable) == {"fx-p1", "fx-p2", "B01MYTOKV8"}
    assert ev.cards["B01MYTOKV8"] == card_from_hit(HIT)


def test_every_product_the_cart_held_this_turn_is_in_cart():
    # The check that an answer naming products cites them leaves the cart's products out
    # (`in_cart`): what the state's cart holds and what any cart tool returned.
    records = {r.id: r for r in fixture_records("project-2020")}
    cart = add_to_cart(Cart(), card_from_record(records["B01MYTOKV8"], None), 1)
    ev = TurnEvidence(shopper_texts=[], partner_reports=[report()], cart=cart)
    assert ev.in_cart == {"B01MYTOKV8"}
    assert set(ev.cards) == {"fx-p1", "fx-p2", "B01MYTOKV8"}
    mongoose = card_from_record(records["B0714JQV6D"], None)
    ev.add(outcome("{}", citable={"B0714JQV6D": "project-2020"}, cards={"B0714JQV6D": mongoose}), 0)
    from_cart = card_from_partner(fixture_partner_products()[2])
    ev.add(
        outcome("{}", citable={"fx-p3": "partner"}, cards={"fx-p3": from_cart}, from_cart=True), 1
    )
    assert ev.in_cart == {"B01MYTOKV8", "fx-p3"}
    assert (
        set(ev.cards) == set(ev.citable) == {"fx-p1", "fx-p2", "B01MYTOKV8", "B0714JQV6D", "fx-p3"}
    )


def test_a_partner_product_in_the_cart_is_never_flagged_uncited():
    # A partner product reaches the cart only from a report, and the signed state carries that
    # report into every later turn: a reply naming the cart's line needn't cite it.
    partners = fixture_partner_products()
    cart = add_to_cart(Cart(), card_from_partner(partners[1]), 1)  # fx-p2, from the state
    ev = TurnEvidence(shopper_texts=["Checkout"], partner_reports=[report()], cart=cart)
    assert ev.in_cart == {"fx-p2"}
    reply = DraftAnswer(
        text="Your cart holds the Triple Eight Sweatsaver Helmet - Black Rubber (Small) from Ramp "
        "Life. The total is $39.95.",
        cited=[],
        suggest_reason=None,
    )
    result = check_answer(reply, ev.pool, ev.citable, observed=ev.cards, in_cart=ev.in_cart)
    assert result.ok and result.uncited == [] and result.named == []
    # Without `in_cart` the line is flagged; fx-p1 never is, since the cart line's title still
    # counts when names are matched ("Triple Eight Sweatsaver" is no longer fx-p1's own).
    flagged = check_answer(reply, ev.pool, ev.citable, observed=ev.cards)
    assert "fx-p2" in flagged.uncited and "fx-p1" not in flagged.named
    # A cart tool's result (here the new cart) puts its lines in the cart too.
    fuller = add_to_cart(cart, card_from_partner(partners[0]), 1)
    lines = {line.card.product_id: line.card for line in fuller.lines}
    ev.add(
        outcome(
            "{}",
            citable={pid: "partner" for pid in lines},
            cards=lines,
            cart=fuller,
            from_cart=True,
        ),
        0,
    )
    assert ev.in_cart == {"fx-p1", "fx-p2"}


def test_a_later_report_wins_the_card():
    newer = report()
    newer.records[0].offers.append(
        PartnerOffer(merchant="Helmet Hut", price=40.0, condition="new", url="https://h.example/1")
    )
    ev = TurnEvidence(shopper_texts=[], partner_reports=[report(), newer])
    assert (ev.cards["fx-p1"].merchant, ev.cards["fx-p1"].price_low) == ("Helmet Hut", 40.0)


# --- the cart in the state ---------------------------------------------------------------------


def a_cart() -> Cart:
    """2 x B01MYTOKV8 (33.81) and 1 x fx-p1 (42.00, Skate Supply Co): 109.62."""
    helmet = next(r for r in fixture_records("project-2020") if r.id == "B01MYTOKV8")
    helmet = helmet.model_copy(update={"title": "Helmet, fits 4.5 to 5.5 inch heads"})
    cart = add_to_cart(Cart(), card_from_record(helmet, None), 2)
    return add_to_cart(cart, card_from_partner(fixture_partner_products()[0]), 1)


def test_the_cart_in_the_state_seeds_the_evidence():
    cart = a_cart()
    ev = TurnEvidence(shopper_texts=[], partner_reports=[], cart=cart)
    assert ev.citable == {"B01MYTOKV8": "project-2020", "fx-p1": "partner"}
    assert ev.cards == {line.card.product_id: line.card for line in cart.lines}
    # Exactly the text the model reads of the cart: unit prices, line totals, the subtotal, and
    # the numbers in its titles (they come from records and signed reports).
    for figure in ("$33.81", "$67.62", "$42.00", "$109.62", "4.5", "5.5"):
        assert supported(ev, figure), figure
    assert not supported(ev, "$24.50")  # fx-p1's used offer is not in the cart
    assert not supported(ev, "$99.99")


def test_the_cart_evidence_is_the_cart_text_the_model_reads():
    cart = a_cart()
    ev = TurnEvidence(shopper_texts=[], partner_reports=[], cart=cart)
    claims = number_claims(render_cart_tail(cart))
    assert claims and all(ev.pool.supports(claim) for claim in claims)


def test_a_number_from_a_cart_lines_title_passes_the_check():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[], cart=a_cart())
    draft = DraftAnswer(
        text="The helmet in your cart fits 4.5 to 5.5 inch heads, at $33.81 (2020 listing).",
        cited=["B01MYTOKV8"],
        suggest_reason=None,
    )
    assert check_answer(draft, ev.pool, ev.citable).ok


def test_an_empty_cart_adds_nothing():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[], cart=Cart())
    assert ev.citable == {} and ev.cards == {}
    assert not supported(ev, "$0.00") and not supported(ev, "0.0")


def test_a_report_in_the_state_wins_the_card_over_the_cart():
    newer = report()
    newer.records[0].offers[0].price = 40.0  # fx-p1 new at 40.00 today; the cart holds it at 42.00
    ev = TurnEvidence(shopper_texts=[], partner_reports=[newer], cart=a_cart())
    assert ev.cards["fx-p1"].price_low == 40.0
    assert supported(ev, "$42.00") and supported(ev, "$40.00")  # both are evidence


# --- F37: converted amounts in partner reports are approximate evidence -------------------------


def converted_report() -> PartnerReport:
    return report().model_copy(
        update={"text": "Retained new offer: Shop; helmet; EUR 30.00 (≈USD 33.33 at the rate)."}
    )


def approximately(evidence: TurnEvidence, text: str) -> bool:
    [claim] = number_claims(text)
    return evidence.pool.supports_approximately(claim)


def test_a_reports_converted_figures_enter_only_as_approximate_evidence():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[converted_report()])
    assert not supported(ev, "$33.33") and approximately(ev, "$33.33")
    assert supported(ev, "$42.00")  # the merchants' own offers stay exact
    assert supported(ev, "30.00")


def test_an_ask_partners_outcome_is_read_the_same_way():
    from nackshop.agent.partners import render_report
    from nackshop.agent.state import StateSigner

    signed = StateSigner(b"k" * 32).sign_report(converted_report())
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    ev.add(outcome(render_report(signed.report), partner_report=signed), 0)
    assert not supported(ev, "$33.33") and approximately(ev, "$33.33")
    assert supported(ev, "$42.00")


def test_an_approximate_outcome_adds_only_approximate_evidence():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    ev.add(outcome('{"op":"sum","values":[33.33,5.0],"result":38.33}', numbers="approximate"), 0)
    assert not supported(ev, "$38.33") and approximately(ev, "$38.33")


def test_an_unverified_outcome_adds_no_numbers():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    ev.add(outcome('{"op":"sum","values":[99.99],"result":99.99}', numbers="none"), 0)
    assert not supported(ev, "$99.99") and not approximately(ev, "$99.99")


def test_a_model_numbers_digits_enter_the_pool_with_the_get_products_output():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[])
    ev.add(
        outcome(
            '{"products":[{"id":"B01MYTOKV8","model_number":"SC-130.5","title":"Helmet"},'
            '{"id":"B00M553N6G","model_number":"PTC106"}],"not_found":[]}',
            citable={"B01MYTOKV8": "project-2020"},
        ),
        0,
    )
    assert supported(ev, "130.5")  # the decimal inside "SC-130.5" is a figure the check reads
    text = "The model number is SC-130.5 (also PTC106)."
    draft = DraftAnswer(text=text, cited=[], suggest_reason=None)
    result = check_answer(draft, ev.pool, ev.citable)
    assert result.unverified == []
    empty = TurnEvidence(shopper_texts=[], partner_reports=[])
    assert [c.raw for c in check_answer(draft, empty.pool, empty.citable).unverified] == ["130.5"]
