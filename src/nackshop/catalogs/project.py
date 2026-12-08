"""The project catalog (2020): raw rows to product records (Catalogs seat)."""

import pandas as pd

from nackshop.contracts.products import ProductRecord
from nackshop.contracts.stub import stub


@stub
def build_project_records(raw: pd.DataFrame) -> list[ProductRecord]:
    """The raw 2020 rows (the pinned file's columns) as project-2020 records: one per product ID
    (a duplicate keeps its first row), prices as 2020 listings, the main photo by
    `nackshop.contracts.ids`. Never modifies `raw`.

    Acceptance test: tests/acceptance/catalogs/test_records.py.
    """
    raise NotImplementedError
