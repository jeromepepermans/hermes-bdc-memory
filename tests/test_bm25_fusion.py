"""BM25 and RRF: the sparse half and the fusion, tested without a model."""

from __future__ import annotations

from bdc_memory import bm25, fusion


def _corpus():
    return [
        ("a", "le fournisseur facture la livraison au poids"),
        ("b", "la livraison est facturée au kilo"),
        ("c", "le paramétrage du thème change les couleurs"),
    ]


def test_a_rare_term_outweighs_a_common_one():
    index = bm25.BM25().index(_corpus())
    rare = index.scores("thème")
    common = index.scores("livraison")
    assert set(rare) == {"c"}
    assert set(common) == {"a", "b"}
    assert max(rare.values()) > 0 and max(common.values()) > 0


def test_scores_are_zero_for_absent_terms():
    index = bm25.BM25().index(_corpus())
    assert index.scores("xylophone") == {}
    assert index.scores("") == {}


def test_length_normalisation_prefers_the_focused_document():
    short = "livraison facturée au kilo"
    long = "livraison facturée au kilo " + "remarque diverse " * 40
    index = bm25.BM25().index([("short", short), ("long", long)])
    ranked = index.search("livraison kilo")
    assert ranked[0][0] == "short", "an equally relevant but shorter note must win"


def test_explain_returns_per_term_contributions():
    index = bm25.BM25().index(_corpus())
    detail = bm25.explain("livraison facture", index, "a")
    assert set(detail) <= {"livraison", "facture"}
    assert all(value > 0 for value in detail.values())


def test_rrf_prefers_a_document_seen_by_both_branches():
    dense = ["x", "y"]
    sparse = ["y"]
    fused = fusion.rrf([dense, sparse])
    assert fused[0].key == "y", "1/62 + 1/61 beats a lone 1/61"
    assert fused[0].contributions == 2
    assert fused[0].score > fused[1].score


def test_rrf_on_disjoint_branches_interleaves_and_says_so():
    dense = ["d1", "d2", "d3"]
    sparse = ["s1", "s2", "s3"]
    fused = fusion.rrf([dense, sparse])
    assert {item.key for item in fused} == set(dense) | set(sparse)
    assert all(item.contributions == 1 for item in fused), "disjoint lists must not claim two branches"


def test_rrf_scores_are_the_documented_formula():
    fused = fusion.rrf([["only"]], k=60)
    assert fused[0].score == 1 / 61


def test_contributed_by_names_the_branches():
    dense = ["a", "b"]
    sparse = ["b", "c"]
    assert fusion.contributed_by([dense, sparse], "b") == [0, 1]
    assert fusion.contributed_by([dense, sparse], "a") == [0]
    assert fusion.contributed_by([dense, sparse], "z") == []


def test_weights_are_honoured_and_mismatched_lengths_rejected():
    fused = fusion.rrf([["a"], ["b"]], weights=[1.0, 5.0])
    assert fused[0].key == "b"
    try:
        fusion.rrf([["a"], ["b"]], weights=[1.0])
    except ValueError as exc:
        assert "one weight" in str(exc)
    else:
        raise AssertionError("a weight per ranking is required")
