"""One turn's evidence (ARCHITECTURE.md 7.1): the numbers an answer may state, the product IDs it
may cite (each with its product card), and the order rule's memory of which catalogs were searched
in which step.

The loop builds it from the shopper's messages and, from the verified signed state, the cart and
the partner reports, then adds each tool outcome after its step. The tool runtime only reads it.
"""

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

from nackshop.agent.cards import card_from_partner
from nackshop.agent.checks import CitationCatalog, NumberPool
from nackshop.agent.partners import render_report
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import Cart, cart_subtotal
from nackshop.contracts.partners import PartnerReport
from nackshop.contracts.products import Catalog

if TYPE_CHECKING:
    from nackshop.agent.tools import ToolOutcome

ORDER_RULE_MESSAGE = (
    "The extended range opens only after the project catalog. Search project-2020 first "
    "(filters {} searches it), read those results, and then search extended-2023 "
    '(filters {"catalogs": ["extended-2023"]}) in a later step.'
)

_PROJECT: Catalog = "project-2020"
_EXTENDED: Catalog = "extended-2023"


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
        self._project_opened_at: int | None = None  # the first step with a project search
        for text in shopper_texts:
            self.pool.add_text(text)
        if cart is not None and cart.lines:
            self._add_cart(cart)
        for report in partner_reports:  # a later report's record wins, over the cart's too
            self.pool.add_text(render_report(report))  # the text the model reads
            for record in report.records:
                self.citable[record.partner_id] = "partner"
                self.cards[record.partner_id] = card_from_partner(record)

    def _add_cart(self, cart: Cart) -> None:
        """The cart already in the state: its products citable with their cards, and its figures
        (each line's quantity, unit price and total, and the subtotal) as evidence. Only the
        figures: a number in a title the model didn't read this turn is no evidence."""
        figures = {
            "lines": [
                {
                    "quantity": line.quantity,
                    "unit_price": line.unit_price,
                    "line_total": cart_subtotal([line]),
                }
                for line in cart.lines
            ],
            "subtotal": cart.subtotal,
        }
        self.pool.add_text(json.dumps(figures))
        for line in cart.lines:
            self.citable[line.card.product_id] = line.card.source
            self.cards[line.card.product_id] = line.card

    def order_refusal(self, catalogs: Sequence[Catalog], step: int) -> str | None:
        """ORDER_RULE_MESSAGE when `catalogs` asks for the extended range and no successful
        project-catalog `search` or `facets` happened in an earlier step; otherwise None."""
        if _EXTENDED not in catalogs:
            return None
        if self._project_opened_at is not None and self._project_opened_at < step:
            return None
        return ORDER_RULE_MESSAGE

    def add(self, outcome: "ToolOutcome", step: int) -> None:
        """Take in a tool outcome from `step`: its numbers, its citable IDs with their cards, and
        the catalogs it searched. Error outcomes (refusals included) add nothing."""
        if outcome.is_error:
            return
        self.pool.add_text(outcome.content)
        self.citable.update(outcome.citable)
        self.cards.update(outcome.cards)
        if _PROJECT in outcome.searched and (
            self._project_opened_at is None or step < self._project_opened_at
        ):
            self._project_opened_at = step
