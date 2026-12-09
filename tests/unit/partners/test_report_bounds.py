"""F42: five partner reports at the subagent's local bounds, plus a full cart, fit the signed
conversation state (F33's five runs per conversation, F36's `max_state_bytes`)."""

from datetime import UTC, datetime

from nackshop.agent.state import ConversationState, StateSigner
from nackshop.config import Settings
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import MAX_CART_LINES, Cart, CartLine, cart_subtotal
from nackshop.contracts.partners import PartnerOffer, PartnerProduct, PartnerReport
from nackshop.partners import subagent


def _product(index: int) -> PartnerProduct:
    return PartnerProduct(
        partner_id=f"gid://shopify/p/{index:04d}-" + "x" * 150,
        title="Synthetic long merchant title " * 8,
        image_url="https://cdn.example/" + "i" * 120,
        source="external",
        offers=[
            PartnerOffer(
                merchant=f"Händler {index}-{k} " + "m" * 60,
                price=19.99 + k,
                currency="EUR",
                condition="new",
                url=f"https://shop{index}-{k}.example/products/" + "p" * 120,
                inferred_fields=["condition"],
            )
            for k in range(4)
        ],
        attributes={f"offer:{k}:title": "Größe M, Farbe Schwarz " * 12 for k in range(4)},
    )


def _report_at_bounds(line: str = "") -> PartnerReport:
    records, total = [], 0
    for index in range(50):
        product = _product(index)
        size = len(product.model_dump_json().encode())
        if total + size > subagent._MAX_RECORD_BYTES:
            break
        records.append(product)
        total += size
    assert total > 0.9 * subagent._MAX_RECORD_BYTES  # the records really fill the bound
    line = line or "Retained new offer: Händler; EUR 30.00 (≈USD 33.33 at the reference rate).\n"
    text = (line * (subagent._MAX_REPORT_CHARS // len(line) + 1))[: subagent._MAX_REPORT_CHARS]
    return PartnerReport(
        query_understood="q" * 1000,
        records=records,
        text=text,
        created_at=datetime.now(UTC),
        catalog_calls=8,
    )


def _full_cart() -> Cart:
    lines = [
        CartLine(
            card=ProductCard(
                product_id=f"B0{index:08d}",
                source="project-2020",
                title="A long store product title " * 8,
                price_low=19.99,
                price_high=19.99,
                price_raw="$19.99",
                listed_year=2020,
                image_url="https://images.example/" + "i" * 120,
            ),
            quantity=10,
            unit_price=19.99,
            label="2020 listing",
        )
        for index in range(MAX_CART_LINES)
    ]
    return Cart(lines=lines, subtotal=cart_subtotal(lines))


def test_five_reports_at_the_bounds_and_a_full_cart_fit_the_signed_state():
    signer = StateSigner(b"k" * 32)
    report = signer.sign_report(_report_at_bounds())
    state = ConversationState().with_partners_on(1).with_cart(_full_cart())
    for _ in range(Settings.model_fields["max_partner_runs"].default):
        state = state.with_report(report)
    limit = Settings.model_fields["max_state_bytes"].default
    # Some room is left over for whatever else a conversation's state may carry.
    assert signer.token_bytes(state) <= 0.9 * limit


def test_five_reports_with_three_byte_text_still_fit_the_signed_state():
    # The text bound counts characters and the state limit counts bytes: report text that is all
    # 3-byte characters (CJK merchant text) still fits, with a full cart (review Minor 5).
    signer = StateSigner(b"k" * 32)
    report = signer.sign_report(_report_at_bounds("商品の比較：販売者の価格。" * 4 + "\n"))
    state = ConversationState().with_partners_on(1).with_cart(_full_cart())
    for _ in range(Settings.model_fields["max_partner_runs"].default):
        state = state.with_report(report)
    assert signer.token_bytes(state) <= Settings.model_fields["max_state_bytes"].default
