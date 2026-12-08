"""Test helpers: fixtures and fakes for offline tests (lead; read-only to seats).

`nackshop.testing.acceptance` (`skip_if_stub`) imports pytest, so it is not re-exported here.
"""

from nackshop.testing.documents import simple_document
from nackshop.testing.embedder import FakeEmbedder
from nackshop.testing.fixtures import (
    COMPARABLE_GROUP,
    FIXTURES,
    ROOT,
    fixture_colors,
    fixture_image,
    fixture_manifest,
    fixture_records,
    raw_2020_sample,
    raw_2023_sample,
)
from nackshop.testing.llm import ScriptedLLM, ScriptedReply
from nackshop.testing.partners import FakePartnerCatalog, fixture_partner_products
from nackshop.testing.retriever import FixtureRetriever

__all__ = [
    "COMPARABLE_GROUP",
    "FIXTURES",
    "ROOT",
    "FakeEmbedder",
    "FakePartnerCatalog",
    "FixtureRetriever",
    "ScriptedLLM",
    "ScriptedReply",
    "fixture_colors",
    "fixture_image",
    "fixture_manifest",
    "fixture_partner_products",
    "fixture_records",
    "raw_2020_sample",
    "raw_2023_sample",
    "simple_document",
]
