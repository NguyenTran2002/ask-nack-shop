import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from nackshop.agent.state import ConversationState, StateError, StateSigner
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import Cart, CartLine
from nackshop.contracts.partners import (
    PartnerOffer,
    PartnerProduct,
    PartnerReport,
    SignedPartnerReport,
)

SECRET = b"s" * 32
MAX = 100_000


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_by_hand(secret: bytes, payload_json: str) -> str:
    payload = b64(payload_json.encode())
    mac = hmac.new(secret, b"nackshop/state/v1\n" + payload.encode("ascii"), hashlib.sha256)
    return f"{payload}.{b64(mac.digest())}"


def make_report(price: float = 99.95) -> PartnerReport:
    offer = PartnerOffer(merchant="Acme", price=price, url="https://acme.example/p/1")
    product = PartnerProduct(
        partner_id="p1", title="Desk lamp", image_url=None, offers=[offer], source="shopify"
    )
    return PartnerReport(
        query_understood="desk lamp",
        records=[product],
        text="One lamp found.",
        created_at=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
        catalog_calls=1,
    )


def two_line_cart() -> Cart:
    """2 x a 2020 helmet at 33.81 and 1 x a partner product at 42.00: 109.62."""
    helmet = ProductCard(
        product_id="B01MYTOKV8",
        source="project-2020",
        title="Triple Eight helmet",
        price_low=33.81,
        price_high=33.81,
        price_raw="$33.81",
        listed_year=2020,
    )
    lamp = ProductCard(
        product_id="p1",
        source="partner",
        title="Desk lamp",
        price_low=42.0,
        price_high=42.0,
        merchant="Acme",
        offer_count=1,
        condition="new",
    )
    return Cart.from_lines(
        [
            CartLine(card=helmet, quantity=2, unit_price=33.81, label="2020 listing"),
            CartLine(card=lamp, quantity=1, unit_price=42.0, label="partner, today"),
        ]
    )


@pytest.fixture
def signer() -> StateSigner:
    return StateSigner(SECRET)


def test_state_round_trips(signer):
    state = ConversationState().with_partners_on(2)
    state = state.with_report(signer.sign_report(make_report()))
    token = signer.sign_state(state)
    assert signer.verify_state(token, max_bytes=MAX) == state
    assert signer.sign_state(state) == token


def test_new_states_get_distinct_valid_conversation_ids():
    a, b = ConversationState(), ConversationState()
    assert a.conversation_id != b.conversation_id and len(a.conversation_id) == 32
    assert not a.partners_on and a.partners_on_at is None and a.partner_reports == []


def test_state_forbids_unknown_fields_and_bad_ids():
    with pytest.raises(ValidationError):
        ConversationState(not_a_field=[])
    with pytest.raises(ValidationError):
        ConversationState(conversation_id="NOT-HEX")


def test_verify_rejects_a_changed_payload(signer):
    token = signer.sign_state(ConversationState())
    payload, sig = token.split(".")
    flipped = ("A" if payload[10] != "A" else "B").join([payload[:10], payload[11:]])
    with pytest.raises(StateError):
        signer.verify_state(f"{flipped}.{sig}", max_bytes=MAX)


def test_verify_rejects_a_changed_signature(signer):
    payload, sig = signer.sign_state(ConversationState()).split(".")
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    with pytest.raises(StateError):
        signer.verify_state(f"{payload}.{flipped}", max_bytes=MAX)
    with pytest.raises(StateError):
        signer.verify_state(f"{payload}.", max_bytes=MAX)


def test_verify_rejects_a_signature_with_padding_or_extra_parts(signer):
    token = signer.sign_state(ConversationState())
    for bad in (token + "=", token + ".x", token.replace(".", "..")):
        with pytest.raises(StateError):
            signer.verify_state(bad, max_bytes=MAX)


def test_verify_rejects_another_key(signer):
    token = signer.sign_state(ConversationState())
    with pytest.raises(StateError):
        StateSigner(b"t" * 32).verify_state(token, max_bytes=MAX)


@pytest.mark.parametrize("token", ["abc", "", ".", "a.b", "é.é", "a b.c d", "\x00.\x00"])
def test_verify_rejects_garbage(signer, token):
    with pytest.raises(StateError):
        signer.verify_state(token, max_bytes=MAX)


def test_verify_rejects_oversized_tokens(signer):
    token = signer.sign_state(ConversationState())
    assert signer.verify_state(token, max_bytes=len(token)).v == 1
    with pytest.raises(StateError):
        signer.verify_state(token, max_bytes=len(token) - 1)


def test_verify_rejects_an_unknown_version_even_when_signed(signer):
    body = ConversationState().model_dump()
    body["v"] = 2
    with pytest.raises(StateError):
        signer.verify_state(sign_by_hand(SECRET, json.dumps(body)), max_bytes=MAX)


def test_verify_rejects_signed_payloads_that_are_not_a_state(signer):
    for body in (
        "not json",
        "[]",
        '{"v": 1, "not_a_field": []}',
        '{"v": 1, "conversation_id": "x"}',
    ):
        with pytest.raises(StateError):
            signer.verify_state(sign_by_hand(SECRET, body), max_bytes=MAX)


def test_verify_accepts_a_hand_signed_state(signer):
    state = ConversationState(partners_on=True, partners_on_at=1)
    assert (
        signer.verify_state(sign_by_hand(SECRET, state.model_dump_json()), max_bytes=MAX) == state
    )


def test_verify_rejects_an_embedded_report_with_a_bad_signature(signer):
    good = signer.sign_report(make_report())
    forged = good.model_copy(deep=True)
    forged.report.records[0].offers[0].price = 1.0
    token = signer.sign_state(ConversationState(partner_reports=[good, forged]))
    with pytest.raises(StateError):
        signer.verify_state(token, max_bytes=MAX)


def test_verify_rejects_a_report_signed_with_another_key(signer):
    foreign = StateSigner(b"t" * 32).sign_report(make_report())
    token = signer.sign_state(ConversationState(partner_reports=[foreign]))
    with pytest.raises(StateError):
        signer.verify_state(token, max_bytes=MAX)


def test_report_signature_detects_a_changed_price(signer):
    signed = signer.sign_report(make_report())
    changed = signed.model_copy(deep=True)
    changed.report.records[0].offers[0].price = 1.0
    assert signer.verify_report(signed) and not signer.verify_report(changed)


def test_report_signature_survives_a_json_round_trip(signer):
    signed = signer.sign_report(make_report(1299.99))
    again = SignedPartnerReport.model_validate_json(signed.model_dump_json())
    assert signer.verify_report(again)


def test_report_verification_refuses_other_keys_and_junk_signatures(signer):
    signed = signer.sign_report(make_report())
    assert not StateSigner(b"t" * 32).verify_report(signed)
    for junk in ("x", "é" * 64, signed.signature.upper() + "0"):
        assert not signer.verify_report(signed.model_copy(update={"signature": junk}))


def test_a_report_signature_is_not_a_state_signature_and_the_reverse(signer):
    report = make_report()
    # A report signed under the state domain does not verify as a report.
    mac = hmac.new(
        SECRET, b"nackshop/state/v1\n" + report.model_dump_json().encode(), hashlib.sha256
    )
    assert not signer.verify_report(SignedPartnerReport(report=report, signature=mac.hexdigest()))
    # A state-style signature built under the report domain does not verify as a state.
    payload = b64(ConversationState().model_dump_json().encode())
    mac = hmac.new(SECRET, b"nackshop/partner-report/v1\n" + payload.encode(), hashlib.sha256)
    with pytest.raises(StateError):
        signer.verify_state(f"{payload}.{b64(mac.digest())}", max_bytes=MAX)


def test_with_partners_on_keeps_the_first_moment():
    s = ConversationState().with_partners_on(2).with_partners_on(5)
    assert s.partners_on and s.partners_on_at == 2


def test_state_updates_return_new_objects(signer):
    s = ConversationState()
    on = s.with_partners_on(1)
    with_report = on.with_report(signer.sign_report(make_report()))
    assert not s.partners_on and on.partner_reports == []
    assert len(with_report.partner_reports) == 1
    assert on.conversation_id == with_report.conversation_id == s.conversation_id


def test_with_methods_validate_at_once_and_share_no_list(signer):
    with pytest.raises(ValidationError):
        ConversationState().with_partners_on("two")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ConversationState().with_report("nope")  # type: ignore[arg-type]
    report = signer.sign_report(make_report())
    original = ConversationState().with_report(report)
    updated = original.with_partners_on(1)
    assert updated.partner_reports == original.partner_reports
    assert updated.partner_reports is not original.partner_reports
    updated.partner_reports.append(report)
    assert len(original.partner_reports) == 1


def test_signature_is_checked_before_the_payload_is_decoded(signer):
    with pytest.raises(StateError, match="signature"):
        signer.verify_state("!!!not-base64!!!.AAAA", max_bytes=MAX)


def test_a_non_string_token_is_refused_without_saying_too_large(signer):
    with pytest.raises(StateError) as err:
        signer.verify_state(None, max_bytes=MAX)  # type: ignore[arg-type]
    assert "large" not in str(err.value)


def test_with_report_appends_in_order(signer):
    first, second = signer.sign_report(make_report(1)), signer.sign_report(make_report(2))
    s = ConversationState().with_report(first).with_report(second)
    assert s.partner_reports == [first, second]


@pytest.mark.parametrize("secret", [b"", b"x" * 15])
def test_short_secret_is_refused(secret):
    with pytest.raises(ValueError):
        StateSigner(secret)


def test_the_minimum_secret_is_accepted():
    assert StateSigner(b"x" * 16)


def test_secret_never_appears_in_a_repr_or_str(signer):
    secret = b"very-secret-key-material-0123456789"
    s = StateSigner(secret)
    for text in (repr(s), str(s), f"{s!r}"):
        assert secret.decode() not in text and repr(secret) not in text


# --- the cart ----------------------------------------------------------------------------------


def test_a_new_state_has_an_empty_cart():
    assert ConversationState().cart == Cart() and Cart().subtotal == 0


def test_a_token_signed_before_the_cart_still_verifies(signer):
    body = ConversationState().model_dump(mode="json", exclude={"cart"})
    assert "cart" not in body
    assert signer.verify_state(sign_by_hand(SECRET, json.dumps(body)), max_bytes=MAX).cart == Cart()


def test_cart_round_trips_in_the_token(signer):
    state = ConversationState().with_partners_on(1).with_cart(two_line_cart())
    token = signer.sign_state(state)
    again = signer.verify_state(token, max_bytes=MAX)
    assert again == state and again.cart == two_line_cart() and again.cart.subtotal == 109.62
    assert signer.sign_state(again) == token


def test_an_edited_cart_is_refused(signer):
    token = signer.sign_state(ConversationState().with_cart(two_line_cart()))
    payload, sig = token.split(".")
    body = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    line = body["cart"]["lines"][0]
    line["unit_price"] = line["card"]["price_low"] = line["card"]["price_high"] = 1.0
    body["cart"]["subtotal"] = 44.0  # 2 x 1.00 + 42.00: a consistent, well-formed cart
    edited = json.dumps(body)
    with pytest.raises(StateError, match="signature"):
        signer.verify_state(f"{b64(edited.encode())}.{sig}", max_bytes=MAX)
    # Only the signature stops it: signed by the server, the same payload is a valid state.
    assert signer.verify_state(sign_by_hand(SECRET, edited), max_bytes=MAX).cart.subtotal == 44.0


def test_a_signed_cart_that_breaks_its_own_rules_is_refused(signer):
    body = ConversationState().with_cart(two_line_cart()).model_dump(mode="json")
    body["cart"]["subtotal"] = 1.0
    with pytest.raises(StateError, match="payload"):
        signer.verify_state(sign_by_hand(SECRET, json.dumps(body)), max_bytes=MAX)


def test_with_cart_keeps_the_rest_of_the_state_and_validates(signer):
    before = ConversationState().with_partners_on(1).with_report(signer.sign_report(make_report()))
    after = before.with_cart(two_line_cart())
    assert before.cart == Cart() and after.cart == two_line_cart()
    assert after.partner_reports == before.partner_reports and after.partners_on_at == 1
    assert after.conversation_id == before.conversation_id
    assert after.with_cart(Cart()).cart == Cart()
    with pytest.raises(ValidationError):
        ConversationState().with_cart("nope")  # type: ignore[arg-type]


def test_fits(signer):
    state = ConversationState().with_cart(two_line_cart())
    assert signer.fits(state, max_bytes=10**6)
    assert not signer.fits(state, max_bytes=100)
    size = signer.token_bytes(state)
    assert size == len(signer.sign_state(state).encode("utf-8"))
    assert signer.fits(state, max_bytes=size) and not signer.fits(state, max_bytes=size - 1)


# --- the lock (F97) ----------------------------------------------------------------------------


def test_state_locked_default_false_and_signed(signer):
    assert ConversationState().locked is False
    locked = ConversationState().with_cart(two_line_cart()).model_copy(update={"locked": True})
    token = signer.sign_state(locked)
    again = signer.verify_state(token, max_bytes=MAX)
    assert again == locked and again.locked and again.cart == two_line_cart()
    # The client can't clear it: an edited payload fails the signature.
    payload, sig = token.split(".")
    body = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert body["locked"] is True
    unlocked = json.dumps({**body, "locked": False})
    with pytest.raises(StateError, match="signature"):
        signer.verify_state(f"{b64(unlocked.encode())}.{sig}", max_bytes=MAX)
    # A token signed before the lock existed verifies, not locked.
    old = ConversationState().model_dump(mode="json", exclude={"locked"})
    assert "locked" not in old
    assert signer.verify_state(sign_by_hand(SECRET, json.dumps(old)), max_bytes=MAX).locked is False
