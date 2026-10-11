from pathlib import Path


def test_web_assets_exist():
    base_dir = Path(__file__).parent.parent / "web"
    index_html = base_dir / "index.html"
    style_css = base_dir / "style.css"
    app_js = base_dir / "app.js"

    assert index_html.exists()
    assert style_css.exists()
    assert app_js.exists()


def test_index_html_structure():
    base_dir = Path(__file__).parent.parent / "web"
    content = (base_dir / "index.html").read_text()

    assert "<!DOCTYPE html>" in content
    assert "<title>Daily Red" in content
    assert 'href="style.css"' in content
    assert 'src="app.js"' in content
    assert 'id="draft-grid"' in content
    assert 'id="draft-counter"' in content
    assert 'id="start-battle-btn"' in content


def test_app_js_candidate_pool():
    base_dir = Path(__file__).parent.parent / "web"
    content = (base_dir / "app.js").read_text()

    assert "CANDIDATE_POOL" in content
    assert "SeededPRNG" in content
    assert "getDailyCandidates" in content
    assert "toggleSelect" in content
