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


def test_app_js_is_render_only():
    content = (Path(__file__).parent.parent / "web" / "app.js").read_text()

    # Game rules and data live in the Python engine, reached through the API
    for duplicated in ("TYPE_CHART", "SeededPRNG", "calculateDamage", "chooseRedMove", "CANDIDATE_POOL", "Math.random", "DAILY_RED_BOSSES"):
        assert duplicated not in content, duplicated
    for route in ("/api/daily/", "/api/battle"):
        assert route in content, route
    assert "toggleSelect" in content


def test_index_html_3ds_battle_console():
    content = (Path(__file__).parent.parent / "web" / "index.html").read_text()

    for element_id in (
        'id="battlefield"',
        'id="opp-sprite"',
        'id="player-sprite"',
        'id="opp-trainer"',
        'id="ds-message"',
        'id="ds-menu"',
        'id="fight-btn"',
        'id="ds-fight"',
        'id="move-buttons-grid"',
        'id="switch-modal"',
        'id="result-overlay"',
    ):
        assert element_id in content, element_id
    assert 'class="ds-console"' in content
    assert "gamedata.js" not in content
    assert "Odds: 14%" not in content  # Odds come from the engine, not hardcoded
    assert "play.pokemonshowdown.com/sprites/trainers/red.png" in content


def test_app_js_uses_showdown_sprites_with_fallback():
    content = (Path(__file__).parent.parent / "web" / "app.js").read_text()

    assert "https://play.pokemonshowdown.com" in content
    assert "function toShowdownId" in content
    assert "function spriteUrl" in content
    # Animated X/Y sprites first, static gen5 sprites as the fallback
    for sprite_dir in ('"ani-back"', '"ani"', '"gen5-back"', '"gen5"'):
        assert sprite_dir in content, sprite_dir
    assert "sprite-missing" in content
    assert "prefers-reduced-motion" in content


def test_style_css_respects_reduced_motion_and_phone_width():
    content = (Path(__file__).parent.parent / "web" / "style.css").read_text()

    assert "@media (prefers-reduced-motion: reduce)" in content
    assert "@media (max-width: 640px)" in content


def test_app_js_forced_switch_and_replay_flow():
    content = (Path(__file__).parent.parent / "web" / "app.js").read_text()
    assert "mustSwitch" in content  # player picks their replacement after a faint
    back = content[content.index("function backToDraft"):]
    assert "updateUI()" in back[: back.index("\n}\n")]  # Start button re-enabled on Play Again
