"""Unit tests for the Recall@k harness core: ranks, ties, Recall@k, MRR and intervals."""

import pytest

from nackshop.retrieval.evaluation import (
    EvalQuery,
    evaluate,
    rank_of,
    score,
    table,
    tie_groups,
    wilson,
)


def test_tie_groups_gather_products_that_share_a_key():
    groups = tie_groups({"A": "x", "B": "x", "C": "y", "D": "x"})

    assert groups["A"] == groups["B"] == groups["D"] == frozenset({"A", "B", "D"})
    assert groups["C"] == frozenset({"C"})  # a unique key is its own group


def test_rank_of_is_one_based_and_none_for_a_miss():
    assert rank_of(["x", "y", "z"], {"x"}) == 1
    assert rank_of(["x", "y", "z"], {"z", "y"}) == 2  # the first accepted one
    assert rank_of(["x", "y"], {"q"}) is None
    assert rank_of([], {"q"}) is None


def test_recall_and_mrr_from_ranks():
    metrics = score([1, 2, 5, 11, None], bootstrap=0)

    assert metrics.n == 5
    assert metrics.recall == {1: 0.2, 5: 0.6, 10: 0.6}
    # rank 11 misses Recall@10 but still adds 1/11 to the MRR
    assert metrics.mrr == pytest.approx((1 + 1 / 2 + 1 / 5 + 1 / 11) / 5)


def test_scores_over_no_queries_are_zero():
    metrics = score([], bootstrap=0)

    assert metrics.n == 0 and metrics.mrr == 0.0 and metrics.recall[1] == 0.0


def test_wilson_interval_brackets_the_proportion():
    low, high = wilson(50, 100)

    assert low < 0.5 < high
    assert 0.40 < low and high < 0.60
    assert wilson(0, 10)[0] == 0.0 and wilson(10, 10)[1] == 1.0
    assert wilson(0, 0) == (0.0, 0.0)


def test_the_bootstrap_interval_contains_the_mrr_and_is_repeatable():
    ranks = [1, 2, 3, None] * 25

    first = score(ranks, bootstrap=200, seed=1)
    again = score(ranks, bootstrap=200, seed=1)

    assert first.mrr_ci == again.mrr_ci
    assert first.mrr_ci[0] <= first.mrr <= first.mrr_ci[1]


def test_lenient_counts_an_indistinguishable_twin_but_strict_does_not():
    ties = tie_groups({"A": "same", "B": "same", "C": "other"})
    queries = [
        EvalQuery(id="q1", target="A", text="..."),
        EvalQuery(id="q2", target="C", text="..."),
    ]
    answers = {"q1": ["B", "A", "C"], "q2": ["C", "A", "B"]}  # q1: the twin B comes first

    result = evaluate(queries, lambda q: answers[q.id], ties, bootstrap=0)

    assert result.strict_ranks == [2, 1] and result.lenient_ranks == [1, 1]
    assert result.strict.recall[1] == 0.5 and result.lenient.recall[1] == 1.0
    assert result.lenient.mrr >= result.strict.mrr


def test_a_target_outside_the_ties_map_is_its_own_group():
    result = evaluate([EvalQuery(id="q", target="Z", text="t")], lambda q: ["Z"], {}, bootstrap=0)

    assert result.lenient_ranks == [1]


def test_the_table_lists_each_setup_with_intervals():
    ties = tie_groups({"A": "a"})
    result = evaluate(
        [EvalQuery(id="q", target="A", text="t")], lambda q: ["A"], ties, bootstrap=50
    )

    text = table({"Voyage 1024": result})

    assert text.splitlines()[0].startswith("| Setup | n |")
    assert "| Voyage 1024 | 1 | 1.000 (" in text
