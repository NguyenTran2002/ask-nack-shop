"""The comparables judge: one model call that labels candidate listings (Prices & Partners
seat; ARCHITECTURE.md 7.3)."""

from nackshop.contracts.llm import ChatClient
from nackshop.contracts.pricing import JudgedListing, Listing
from nackshop.contracts.stub import stub


@stub
def judge_comparables(
    target: Listing,
    candidates: list[Listing],
    context: str | None,
    llm: ChatClient,
    *,
    model: str,
) -> list[JudgedListing]:
    """Label each candidate against `target` in one forced-JSON call to `model`; more than
    MAX_JUDGE_CANDIDATES candidates raises ValueError before any call. The reply's
    `message.content` is `{"judgments": [{"listing_id", "label", "reason"}, ...]}`; return one
    JudgedListing per candidate, dropping IDs it wasn't given. `context` reaches the model.

    Acceptance test: tests/acceptance/pricing/test_judge.py.
    """
    raise NotImplementedError
