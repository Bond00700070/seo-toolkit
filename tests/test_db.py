import os
import tempfile
from pathlib import Path

import importlib


def test_db_roundtrip(monkeypatch):
    tmpdir = Path(tempfile.mkdtemp())
    monkeypatch.setenv("SEO_TK_DATA_DIR", str(tmpdir))

    # reload modules so SETTINGS picks up the new DATA_DIR
    import seo_toolkit.config as cfg
    importlib.reload(cfg)
    import seo_toolkit.db as db
    importlib.reload(db)

    db.init_db()
    rid = db.save_keyword_run("seed", "en-US", {"keywords": [{"keyword": "x"}]})
    assert rid > 0
    runs = db.list_keyword_runs(limit=5)
    assert any(r["id"] == rid for r in runs)

    aid = db.save_content_analysis("https://x", "kw", "en-US", {"target": {}})
    got = db.get_content_analysis(aid)
    assert got and got["target_url"] == "https://x"
