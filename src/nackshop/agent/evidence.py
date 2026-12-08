"""One turn's evidence (ARCHITECTURE.md 7.1): the numbers an answer may state, the product IDs it
may cite, and the order rule's memory of which catalogs were searched in which step.

The loop builds it from the shopper's messages and the verified partner reports in the signed
state, then adds each tool outcome after its step. The tool runtime only reads it.
"""

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

from nackshop.agent.checks import CitationCatalog, NumberPool
from nackshop.agent.partners import compact_report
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
        self, *, shopper_texts: Sequence[str], partner_reports: Sequence[PartnerReport]
    ) -> None:
        self.pool = NumberPool()
        self.citable: dict[str, CitationCatalog] = {}
        self._project_opened_at: int | None = None  # the first step with a project search
        for text in shopper_texts:
            self.pool.add_text(text)
        for report in partner_reports:
            # The compact report the model reads. ensure_ascii=False: an escape such as \u2019
            # would put its digits in the pool.
            self.pool.add_text(json.dumps(compact_report(report), ensure_ascii=False))
            for record in report.records:
                self.citable[record.partner_id] = "partner"

    def order_refusal(self, catalogs: Sequence[Catalog], step: int) -> str | None:
        """ORDER_RULE_MESSAGE when `catalogs` asks for the extended range and no successful
        project-catalog `search` or `facets` happened in an earlier step; otherwise None."""
        if _EXTENDED not in catalogs:
            return None
        if self._project_opened_at is not None and self._project_opened_at < step:
            return None
        return ORDER_RULE_MESSAGE

    def add(self, outcome: "ToolOutcome", step: int) -> None:
        """Take in a tool outcome from `step`: its numbers, its citable IDs and the catalogs it
        searched. Error outcomes (refusals included) add nothing."""
        if outcome.is_error:
            return
        self.pool.add_text(outcome.content)
        self.citable.update(outcome.citable)
        if _PROJECT in outcome.searched and (
            self._project_opened_at is None or step < self._project_opened_at
        ):
            self._project_opened_at = step
