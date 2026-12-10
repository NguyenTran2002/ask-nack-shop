"""One turn's evidence (ARCHITECTURE.md 7.1): the numbers an answer may state, the product IDs it
may cite (each with its product card), the products the cart held this turn (`in_cart`: the check
that an answer naming products cites them leaves those out), and the order rule's memory of which
catalogs were searched in which step.

The loop builds it from the shopper's messages and, from the verified signed state, the cart and
the partner reports, then adds each tool outcome after its step. The tool runtime only reads it.

A partner report's converted amounts (marked `≈USD`, F37) enter as approximate evidence only, and
so does every number of an outcome marked approximate (a calculation over one of them); an
outcome marked unverified (a calculation over a number from nowhere) adds no numbers at all.
`input_support` is how the tool runtime decides which a calculation is.

Results an earlier turn's verified record re-feeds (`add_carried`) count exactly like this turn's.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from nackshop.agent.cards import card_from_partner
from nackshop.agent.cart import render_cart_tail
from nackshop.agent.checks import CitationCatalog, NumberPool, evidence_numbers
from nackshop.agent.partners import render_report
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import Cart
from nackshop.contracts.partners import PartnerReport
from nackshop.contracts.products import Catalog
from nackshop.partners.fx import split_approximate

if TYPE_CHECKING:
    from nackshop.agent.tools import ToolOutcome
    from nackshop.contracts.records import CarriedEvidence

ORDER_RULE_MESSAGE = (
    "The extended range opens only after the project catalog. Search project-2020 first "
    "(filters {} searches it), read those results, and then search extended-2023 "
    '(filters {"catalogs": ["extended-2023"]}) in a later step.'
)

_PROJECT: Catalog = "project-2020"
_EXTENDED: Catalog = "extended-2023"

# Counts a shopper writes in words ("make it two", "a dozen", "half off"): valid `calculate`
# inputs, though never evidence for a figure in an answer.
_NUMBER_WORDS: dict[str, tuple[int | str, ...]] = {
    **{
        word: (value,)
        for value, word in enumerate(
            "zero one two three four five six seven eight nine ten eleven twelve thirteen "
            "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
        )
    },
    "dozen": (12,),
    "pair": (2,),
    "couple": (2,),
    "both": (2,),
    "twice": (2,),
    "double": (2,),
    "triple": (3,),
    "half": ("0.5", 50),
    "quarter": ("0.25", 25),
}
_NUMBER_WORD = re.compile(rf"\b(?:{'|'.join(_NUMBER_WORDS)})\b", re.IGNORECASE)

Support = Literal["exact", "approximate", "none"]


class TurnEvidence:
    def __init__(
        self,
        *,
        shopper_texts: Sequence[str],
        partner_reports: Sequence[PartnerReport],
        cart: Cart | None = None,
    ) -> None:
        self.pool = NumberPool()
        self.citable: dict[str, CitationCatalog] = {}
        self.cards: dict[str, ProductCard] = {}  # the same IDs as `citable`
        # Every product the cart held this turn, in the state or in a cart tool's result. A reply
        # about the cart names its lines, and the shopper sees them in the cart, so the check
        # that an answer naming products cites them leaves these out (`check_answer`'s
        # `in_cart`). A partner product reaches the cart only from a report, which the signed
        # state carries into every later turn, so without this a Checkout reply naming it would
        # be sent back.
        self.in_cart: set[str] = set()
        self._project_opened_at: int | None = None  # the first step with a project search
        self.counts: set[Decimal] = set()  # counts the shopper wrote in words
        for text in shopper_texts:
            self.pool.add_text(text)
            for word in _NUMBER_WORD.findall(text):
                self.counts.update(Decimal(v) for v in _NUMBER_WORDS[word.lower()])
        if cart is not None and cart.lines:
            self._add_cart(cart)
        for report in partner_reports:  # a later report's record wins, over the cart's too
            self._add_partner_text(render_report(report))  # the text the model reads
            for record in report.records:
                self.citable[record.partner_id] = "partner"
                self.cards[record.partner_id] = card_from_partner(record)

    def _add_partner_text(self, text: str) -> None:
        _add_partner_text(self.pool, text)

    def _add_cart(self, cart: Cart) -> None:
        """The cart already in the state: its products citable with their cards, and as evidence
        the very text the model reads of it near the end of its prompt (`render_cart_tail`): each
        line's quantity, unit price and total, the subtotal, and the numbers in its titles,
        which come from records and signed reports."""
        self.pool.add_text(render_cart_tail(cart))
        for line in cart.lines:
            self.citable[line.card.product_id] = line.card.source
            self.cards[line.card.product_id] = line.card
            self.in_cart.add(line.card.product_id)

    def input_support(
        self, values: Iterable[float], *, also: Sequence["ToolOutcome"] = ()
    ) -> Support:
        """What a calculation over `values` may count as: "exact" when every value is exact
        evidence or a count the shopper wrote in words, "approximate" when one is only an
        approximate value, "none" when one matches nothing (its result proves nothing). `also`
        are outcomes of the same step, not yet added, read as `add` would read them."""
        pool = self.pool
        if also:
            pool = pool.copy()
            for outcome in also:
                _add_numbers(pool, outcome)
        kinds = []
        for value in values:
            number = Decimal(repr(value))
            kind = pool.classify(number)
            if kind is None and abs(number) in self.counts:
                kind = "exact"
            kinds.append(kind)
        if any(kind is None for kind in kinds):
            return "none"
        return "approximate" if "approximate" in kinds else "exact"

    def order_refusal(self, catalogs: Sequence[Catalog], step: int) -> str | None:
        """ORDER_RULE_MESSAGE when `catalogs` asks for the extended range and no successful
        project-catalog `search` or `facets` happened in an earlier step; otherwise None."""
        if _EXTENDED not in catalogs:
            return None
        if self._project_opened_at is not None and self._project_opened_at < step:
            return None
        return ORDER_RULE_MESSAGE

    def add(self, outcome: "ToolOutcome", step: int) -> None:
        """Take in a tool outcome from `step`: its numbers, its citable IDs with their cards (in
        the cart, when a cart tool returned them), and the catalogs it searched. Error outcomes
        (refusals included) add nothing."""
        if outcome.is_error:
            return
        _add_numbers(self.pool, outcome)
        self.citable.update(outcome.citable)
        self.cards.update(outcome.cards)
        if outcome.from_cart:
            self.in_cart.update(outcome.cards)
            if outcome.cart is not None:
                self.in_cart.update(line.card.product_id for line in outcome.cart.lines)
        if _PROJECT in outcome.searched and (
            self._project_opened_at is None or step < self._project_opened_at
        ):
            self._project_opened_at = step

    def add_carried(
        self,
        content: str,
        kind: "CarriedEvidence",
        citable: Mapping[str, CitationCatalog],
        cards: Mapping[str, ProductCard],
    ) -> None:
        """Take in one result an earlier turn's verified record re-feeds (`nackshop.agent.carry`):
        its numbers as its own turn counted them, its citable IDs and their cards, exactly as
        `add` takes in this turn's. It neither opens the extended range (the order rule is per
        turn) nor counts as the cart (the state's cart is the cart)."""
        if kind == "exact":
            self.pool.add_text(content)
        elif kind == "approximate":
            self.pool.add_approximate(evidence_numbers(content))
        elif kind == "partner":
            _add_partner_text(self.pool, content)
        for product_id, catalog in citable.items():
            card = cards.get(product_id)
            if card is None:  # a citable product needs its card (a citation carries it)
                continue
            self.citable[product_id] = catalog
            self.cards[product_id] = card


def _add_partner_text(pool: NumberPool, text: str) -> None:
    """A partner report as the model reads it: its marked (converted) amounts as approximate
    evidence, everything else as exact."""
    exact, approximate = split_approximate(text)
    pool.add_text(exact)
    pool.add_approximate(approximate)


def _add_numbers(pool: NumberPool, outcome: "ToolOutcome") -> None:
    """A successful outcome's numbers, by what they count as (`ToolOutcome.numbers`)."""
    if outcome.is_error:
        return
    if outcome.partner_report is not None:
        _add_partner_text(pool, outcome.content)
    elif outcome.numbers == "approximate":
        pool.add_approximate(evidence_numbers(outcome.content))
    elif outcome.numbers == "exact":
        pool.add_text(outcome.content)
