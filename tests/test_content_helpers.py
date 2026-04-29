from seo_toolkit.modules.content_analyzer import _density, _term_score_in_doc, _first_n_words


def test_density():
    text = " ".join(["hello"] * 5 + ["world"] * 95)
    assert _density(text, "hello") == 5.0


def test_term_score():
    doc = "alpha beta alpha gamma alpha beta"
    score = _term_score_in_doc("alpha", doc)
    # 3 occurrences in 6 words = 500/1000 words
    assert abs(score - 500.0) < 1e-3


def test_first_n_words():
    text = "a b c d e f g"
    assert _first_n_words(text, 3) == "a b c"
