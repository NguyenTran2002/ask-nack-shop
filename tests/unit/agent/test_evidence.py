from datetime import UTC, datetime

from nackshop.agent.cards import card_from_hit
from nackshop.agent.checks import number_claims
from nackshop.agent.evidence import ORDER_RULE_MESSAGE, TurnEvidence
from nackshop.agent.tools import ToolOutcome
from nackshop.contracts.partners import PartnerOffer, PartnerReport
from nackshop.contracts.retrieval import Hit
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


def test_a_later_report_wins_the_card():
    newer = report()
    newer.records[0].offers.append(
        PartnerOffer(merchant="Helmet Hut", price=40.0, condition="new", url="https://h.example/1")
    )
    ev = TurnEvidence(shopper_texts=[], partner_reports=[report(), newer])
    assert (ev.cards["fx-p1"].merchant, ev.cards["fx-p1"].price_low) == ("Helmet Hut", 40.0)
