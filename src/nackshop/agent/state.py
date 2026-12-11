"""Signed conversation state (ARCHITECTURE.md 7.4, 9).

The client carries the state between turns as one token, `<payload>.<sig>`: both parts unpadded
base64url, the payload being the state's JSON and the signature an HMAC-SHA256 over the payload
text as received. Anything that does not verify is refused with `StateError`; nothing is ever
repaired or reset silently. Partner reports inside the state carry their own signatures, so a
report can never be forged or edited by the client.

The state also carries the shopper's simulated cart (decision F31). It is a defaulted field, so a
token signed before the cart existed still verifies, with an empty cart (`v` stays 1). A cart line
holds its product card and price, so an edited cart fails the signature like any other edit.
`/api/chat` turns update the state too, so nothing here assumes only the partners endpoint
changes it. `locked` (F97, a stopped conversation) is defaulted the same way: a token signed before
it existed verifies as not locked.

The same signer signs each turn's record (`sign_record`, decision drafted as F77): the tool
results a finished turn carries into later turns, which the client keeps beside that turn's answer.
A record token is `<payload>.<sig>` like the state's, under its own domain, its payload the
record's JSON compressed with zlib (tool results are repetitive JSON: about four times smaller).
`verify_record` checks the signature before it decompresses anything, bounds what it inflates, and
refuses a record from another conversation; the caller drops a record that fails (never the turn).
"""

import base64
import binascii
import hashlib
import hmac
import zlib
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nackshop.contracts.cart import Cart
from nackshop.contracts.partners import PartnerReport, SignedPartnerReport
from nackshop.contracts.records import TurnRecord

MIN_SECRET_BYTES = 16
_STATE_DOMAIN = b"nackshop/state/v1\n"
_REPORT_DOMAIN = b"nackshop/partner-report/v1\n"
_RECORD_DOMAIN = b"nackshop/turn-record/v1\n"
# The most a verified record's payload may inflate to: far above any real turn's (a 20-step turn of
# full searches is about 1 MB of JSON), and a bound even on the server's own payloads.
MAX_RECORD_JSON_BYTES = 8 * 1024 * 1024


class StateError(ValueError):
    """The state token is malformed, oversized, tampered with, foreign or of an unknown version."""


class ConversationState(BaseModel):
    """Everything the server needs to remember about one conversation, carried by the client."""

    model_config = ConfigDict(extra="forbid")

    v: Literal[1] = 1
    conversation_id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[0-9a-f]{32}$")
    partners_on: bool = False
    # The number of user messages in the conversation when the shopper turned partners on.
    partners_on_at: int | None = None
    partner_reports: list[SignedPartnerReport] = Field(default_factory=list)
    cart: Cart = Field(default_factory=Cart)
    # The conversation was stopped: a message tried to change how NACK works (F97). Signed with
    # the rest, so a client can't clear it; `/api/chat` and `/api/partners` refuse such a state.
    locked: bool = False

    def with_partners_on(self, user_messages: int) -> "ConversationState":
        """Partners on, remembering the first moment (a repeat call changes nothing)."""
        if self.partners_on:
            return self
        return self._updated(partners_on=True, partners_on_at=user_messages)

    def with_report(self, report: SignedPartnerReport) -> "ConversationState":
        """The state with one more signed partner report appended."""
        return self._updated(partner_reports=[*self.partner_reports, report])

    def with_cart(self, cart: Cart) -> "ConversationState":
        """The state with its cart replaced by `cart`."""
        return self._updated(cart=cart)

    def _updated(self, **changes: object) -> "ConversationState":
        """A new state built through validation, sharing no lists with this one."""
        return ConversationState.model_validate({**self.model_dump(), **changes})


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    """Strict unpadded base64url: no padding, no stray characters."""
    try:
        raw = text.encode("ascii")
        return base64.b64decode(raw + b"=" * (-len(raw) % 4), altchars=b"-_", validate=True)
    except (UnicodeEncodeError, binascii.Error) as exc:
        raise StateError("bad state token") from exc


class StateSigner:
    """Signs and verifies state tokens and partner reports with one server secret."""

    __slots__ = ("_secret",)

    def __init__(self, secret: bytes) -> None:
        if len(secret) < MIN_SECRET_BYTES:
            raise ValueError(f"the signing secret must be at least {MIN_SECRET_BYTES} bytes")
        self._secret = bytes(secret)

    def __repr__(self) -> str:  # never show the secret
        return "StateSigner(secret=<hidden>)"

    def _mac(self, domain: bytes, message: bytes) -> bytes:
        return hmac.new(self._secret, domain + message, hashlib.sha256).digest()

    def sign_state(self, state: ConversationState) -> str:
        payload = _b64(state.model_dump_json().encode())
        return f"{payload}.{_b64(self._mac(_STATE_DOMAIN, payload.encode('ascii')))}"

    def token_bytes(self, state: ConversationState) -> int:
        """The length of `state`'s signed token in UTF-8 bytes, as `verify_state` measures it."""
        return len(self.sign_state(state).encode("utf-8"))

    def fits(self, state: ConversationState, *, max_bytes: int) -> bool:
        """Whether `state`'s signed token is at most `max_bytes` long, so it verifies next turn."""
        return self.token_bytes(state) <= max_bytes

    def verify_state(self, token: str, *, max_bytes: int) -> ConversationState:
        """The state a token carries, or `StateError`; embedded reports are re-verified."""
        if not isinstance(token, str):
            raise StateError("bad state token")
        if len(token.encode("utf-8", "replace")) > max_bytes:
            raise StateError("state token too large")
        payload, dot, sig = token.partition(".")
        if not dot or not payload or not sig or "." in sig:
            raise StateError("bad state token")
        try:
            payload_bytes, sig_bytes = payload.encode("ascii"), sig.encode("ascii")
        except UnicodeEncodeError as exc:
            raise StateError("bad state token") from exc
        # Compare the signature text itself, so a non-canonical spelling of the same bytes fails.
        expected = _b64(self._mac(_STATE_DOMAIN, payload_bytes)).encode("ascii")
        if not hmac.compare_digest(expected, sig_bytes):
            raise StateError("bad state signature")
        try:
            state = ConversationState.model_validate_json(_unb64(payload))
        except (ValidationError, ValueError) as exc:
            raise StateError("bad state payload") from exc
        if not all(self.verify_report(r) for r in state.partner_reports):
            raise StateError("bad partner report signature")
        return state

    def sign_report(self, report: PartnerReport) -> SignedPartnerReport:
        return SignedPartnerReport(report=report, signature=self._report_mac(report))

    def verify_report(self, signed: SignedPartnerReport) -> bool:
        return hmac.compare_digest(
            self._report_mac(signed.report).encode("ascii"),
            signed.signature.encode("utf-8", "replace"),
        )

    def _report_mac(self, report: PartnerReport) -> str:
        return self._mac(_REPORT_DOMAIN, report.model_dump_json().encode()).hex()

    def sign_record(self, record: TurnRecord) -> str:
        """A turn record's token: its JSON compressed, then signed like the state."""
        payload = _b64(zlib.compress(record.model_dump_json().encode(), 6))
        return f"{payload}.{_b64(self._mac(_RECORD_DOMAIN, payload.encode('ascii')))}"

    def verify_record(self, token: str, *, max_bytes: int, conversation_id: str) -> TurnRecord:
        """The record a token carries, or `StateError`: malformed, longer than `max_bytes`,
        tampered with, signed for something else, too large inflated, or of another
        conversation. The signature is checked before anything is decompressed."""
        if not isinstance(token, str):
            raise StateError("bad record token")
        if len(token.encode("utf-8", "replace")) > max_bytes:
            raise StateError("record token too large")
        payload, dot, sig = token.partition(".")
        if not dot or not payload or not sig or "." in sig:
            raise StateError("bad record token")
        try:
            payload_bytes, sig_bytes = payload.encode("ascii"), sig.encode("ascii")
        except UnicodeEncodeError as exc:
            raise StateError("bad record token") from exc
        expected = _b64(self._mac(_RECORD_DOMAIN, payload_bytes)).encode("ascii")
        if not hmac.compare_digest(expected, sig_bytes):
            raise StateError("bad record signature")
        inflate = zlib.decompressobj()
        try:
            data = inflate.decompress(_unb64(payload), MAX_RECORD_JSON_BYTES)
        except zlib.error as exc:
            raise StateError("bad record payload") from exc
        if inflate.unconsumed_tail or not inflate.eof:
            raise StateError("bad record payload")
        try:
            record = TurnRecord.model_validate_json(data)
        except (ValidationError, ValueError) as exc:
            raise StateError("bad record payload") from exc
        if not hmac.compare_digest(record.conversation_id, conversation_id):
            raise StateError("record of another conversation")
        return record
