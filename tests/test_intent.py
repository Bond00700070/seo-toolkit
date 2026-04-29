from seo_toolkit.modules.keyword_research import classify_intent


def test_transactional():
    intent, _ = classify_intent("buy gold ea cheap")
    assert intent == "transactional"


def test_commercial():
    intent, _ = classify_intent("best gold ea review")
    assert intent == "commercial"


def test_informational():
    intent, _ = classify_intent("how to use mt5 expert advisor")
    assert intent == "informational"


def test_navigational():
    intent, _ = classify_intent("metaquotes login")
    assert intent == "navigational"


def test_neutral_default():
    intent, _ = classify_intent("gold scalper")
    assert intent in {"informational", "commercial", "transactional", "navigational"}
