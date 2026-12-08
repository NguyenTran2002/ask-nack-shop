"""The extended range (2023): the selected raw records to product records (Catalogs seat)."""

from collections.abc import Iterable

import pandas as pd

from nackshop.contracts.products import ProductRecord
from nackshop.contracts.stub import stub


@stub
def build_extended_records(raw: Iterable[dict], manifest: pd.DataFrame) -> list[ProductRecord]:
    """The selected 2023 raw records as extended-2023 records, one per manifest product: prices
    as 2023 listings, `rating`/`rating_count` from `average_rating`/`rating_number`, `brand` from
    `store`, the main photo from the manifest (F19). Never modifies its inputs.

    Acceptance test: tests/acceptance/catalogs/test_records.py.
    """
    raise NotImplementedError
