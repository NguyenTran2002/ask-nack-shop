"""The Recall@k harness core: ranks, ties, Recall@1/5/10 and MRR (Retrieval seat).

A query has one target product. A search returns product IDs best first; the target's rank is
its position (1 is first), or None when it is not in the list.

**Ties.** Some products cannot be told apart: identical document text (text queries), or a
photo with identical bytes (photo queries). They get identical vectors, so which one comes first
is arbitrary. Two ranks are kept for every query:

- **strict**: the position of the target itself;
- **lenient** (the headline): the position of the first product in the target's tie group, the
  target included. A result that is indistinguishable from the target counts as a hit.

Both are reported side by side, so the size of the tie effect is always visible.
"""

import math
import random
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

KS: tuple[int, ...] = (1, 5, 10)


@dataclass(frozen=True)
class EvalQuery:
    """One query and the product it should find. A text query has `text`, a photo query `image`
    (bytes); `id` names it in reports."""

    id: str
    target: str
    text: str | None = None
    image: bytes | None = field(default=None, repr=False)


def tie_groups(keys: Mapping[str, str]) -> dict[str, frozenset[str]]:
    """For every product, the products that share its key (itself included): the same document
    text, or the same photo bytes. A product with a unique key is its own group."""
    by_key: dict[str, set[str]] = {}
    for product_id, key in keys.items():
        by_key.setdefault(key, set()).add(product_id)
    return {pid: frozenset(by_key[key]) for pid, key in keys.items()}


def rank_of(ids: Sequence[str], accepted: Collection[str]) -> int | None:
    """The 1-based position of the first of `ids` that is in `accepted`, or None."""
    for position, product_id in enumerate(ids, start=1):
        if product_id in accepted:
            return position
    return None


@dataclass(frozen=True)
class Metrics:
    """Recall@k and MRR over `n` queries. `recall_ci` is the 95% Wilson interval of each recall;
    `mrr_ci` a 95% bootstrap interval of the MRR."""

    n: int
    recall: dict[int, float]
    recall_ci: dict[int, tuple[float, float]]
    mrr: float
    mrr_ci: tuple[float, float]


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """The Wilson score interval of a proportion."""
    if n == 0:
        return (0.0, 0.0)
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def score(
    ranks: Sequence[int | None],
    ks: Iterable[int] = KS,
    *,
    bootstrap: int = 1000,
    seed: int = 0,
) -> Metrics:
    """Recall@k (the share of queries whose rank is at most k) and MRR (the mean of 1/rank, 0 for
    a miss) over `ranks`."""
    n = len(ranks)
    reciprocal = [1 / rank if rank else 0.0 for rank in ranks]
    recall, recall_ci = {}, {}
    for k in ks:
        hits = sum(1 for rank in ranks if rank is not None and rank <= k)
        recall[k] = hits / n if n else 0.0
        recall_ci[k] = wilson(hits, n)
    mrr = sum(reciprocal) / n if n else 0.0
    if n and bootstrap:
        rng = random.Random(seed)
        means = sorted(
            sum(reciprocal[rng.randrange(n)] for _ in range(n)) / n for _ in range(bootstrap)
        )
        mrr_ci = (means[int(0.025 * bootstrap)], means[int(0.975 * bootstrap) - 1])
    else:
        mrr_ci = (mrr, mrr)
    return Metrics(n=n, recall=recall, recall_ci=recall_ci, mrr=mrr, mrr_ci=mrr_ci)


@dataclass(frozen=True)
class Result:
    """The scores of one setup on one query set, strict and lenient."""

    strict: Metrics
    lenient: Metrics
    strict_ranks: list[int | None] = field(repr=False)
    lenient_ranks: list[int | None] = field(repr=False)


def evaluate(
    queries: Sequence[EvalQuery],
    search: Callable[[EvalQuery], list[str]],
    ties: Mapping[str, frozenset[str]],
    *,
    bootstrap: int = 1000,
) -> Result:
    """Run every query through `search` (product IDs, best first; at least as many as the largest
    k) and score it. `ties` maps a product to its tie group (`tie_groups`)."""
    strict: list[int | None] = []
    lenient: list[int | None] = []
    for query in queries:
        ids = search(query)
        strict.append(rank_of(ids, {query.target}))
        lenient.append(rank_of(ids, ties.get(query.target, frozenset({query.target}))))
    return Result(
        strict=score(strict, bootstrap=bootstrap),
        lenient=score(lenient, bootstrap=bootstrap),
        strict_ranks=strict,
        lenient_ranks=lenient,
    )


def table(results: Mapping[str, Result], *, which: str = "lenient") -> str:
    """A Markdown table of `results` (setup name -> Result): Recall@1/5/10 and MRR with their 95%
    intervals, strict or lenient."""
    header = (
        "| Setup | n | Recall@1 | Recall@5 | Recall@10 | MRR |\n"
        "| --- | --- | --- | --- | --- | --- |"
    )
    rows = []
    for name, result in results.items():
        m: Metrics = getattr(result, which)
        cells = [f"{m.recall[k]:.3f} ({m.recall_ci[k][0]:.3f}-{m.recall_ci[k][1]:.3f})" for k in KS]
        rows.append(
            f"| {name} | {m.n} | " + " | ".join(cells) + f" | {m.mrr:.3f} "
            f"({m.mrr_ci[0]:.3f}-{m.mrr_ci[1]:.3f}) |"
        )
    return "\n".join([header, *rows])
