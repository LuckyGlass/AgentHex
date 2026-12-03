"""Web workbench localization: complete keys, consistent locales, and static serving."""

from __future__ import annotations

import re
import threading
import urllib.request
from pathlib import Path

from agenthex import platform

WEB_DIR = Path(__file__).resolve().parent.parent / "agenthex" / "web"


def _dict_keys(source: str, locale: str) -> set[str]:
    marker = f"\n    {locale}: {{"
    start = source.index(marker) + len(marker)
    end = source.index("\n    },", start)
    block = source[start:end]
    return set(re.findall(r'^\s*"([^"]+)":', block, re.MULTILINE))


def test_i18n_en_and_zh_dictionaries_have_identical_keys() -> None:
    source = (WEB_DIR / "i18n.js").read_text(encoding="utf-8")
    en = _dict_keys(source, "en")
    zh = _dict_keys(source, "zh")
    assert en and zh
    assert en == zh, f"only in en: {sorted(en - zh)}; only in zh: {sorted(zh - en)}"


def test_every_referenced_i18n_key_exists_in_both_locales() -> None:
    i18n_src = (WEB_DIR / "i18n.js").read_text(encoding="utf-8")
    html_src = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    app_src = (WEB_DIR / "app.js").read_text(encoding="utf-8")

    en = _dict_keys(i18n_src, "en")
    zh = _dict_keys(i18n_src, "zh")

    html_keys = set(re.findall(r'data-i18n(?:-[a-z]+)*="([^"]+)"', html_src))
    app_keys = set(re.findall(r'\bt\(\s*"([^"]+)"', app_src))
    # Keys constructed via ternary expressions in app.js
    app_keys |= set(re.findall(r'"((?:top|wait|log|pkg|drawer|ack)\.[A-Za-z0-9_]+)"', app_src))

    referenced = html_keys | app_keys
    assert referenced, "expected i18n keys to be referenced"
    missing_en = sorted(referenced - en)
    missing_zh = sorted(referenced - zh)
    assert not missing_en, f"missing from en: {missing_en}"
    assert not missing_zh, f"missing from zh: {missing_zh}"


def test_a_cards_note_sits_behind_its_info_button() -> None:
    """D73: a heading does not spell out its note. The info button shows it, and is named by it."""
    html_src = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    i18n_src = (WEB_DIR / "i18n.js").read_text(encoding="utf-8")

    for line in html_src.splitlines():
        assert not (line.lstrip().startswith("<h2") and 'class="hint"' in line), line.strip()
    assert '"[data-i18n-tip]"' in i18n_src, "the page no longer translates a note"

    info = [tag for tag in re.findall(r"<button\b[^>]*>", html_src) if 'class="info"' in tag]
    assert info, "expected a card to have an info button"
    for tag in info:
        note = re.search(r'\bdata-i18n-tip="([^"]+)"', tag)
        name = re.search(r'\bdata-i18n-aria-label="([^"]+)"', tag)
        assert 'type="button"' in tag, tag
        # A button that shows a note and is not named by it is a button without a name.
        assert note is not None and name is not None, tag
        assert note.group(1) == name.group(1), tag


def test_collapsible_cards_default_states_and_structure() -> None:
    """D77/I88: Packages starts expanded; Locks and Message log start collapsed."""
    html_src = (WEB_DIR / "index.html").read_text(encoding="utf-8")

    expected = [
        ("packages-card", "packages", "packages-body-wrap", True),
        ("locks-card", "locks", "locks-body-wrap", False),
        ("log-card", "log", "log-body-wrap", False),
    ]
    for card_id, section_name, body_id, default_open in expected:
        pattern = rf'<section\b[^>]*id="{card_id}"[^>]*>.*?</section>'
        match = re.search(pattern, html_src, re.DOTALL)
        assert match is not None, f"missing section {card_id}"
        block = match.group(0)
        assert f'data-collapsible="{section_name}"' in block, block
        assert f'aria-controls="{body_id}"' in block, block
        expected_expanded = "true" if default_open else "false"
        assert f'aria-expanded="{expected_expanded}"' in block, block
        if default_open:
            assert 'class="card collapsible"' in block, block
            assert f'id="{body_id}">' in block, block
        else:
            assert 'class="card collapsible collapsed"' in block, block
            assert f'id="{body_id}" hidden>' in block, block
        # Info button must sit outside the toggle button so pointing/clicking it never toggles the card.
        toggle_end = block.index("</button>")
        info_start = block.index('class="info"')
        assert info_start > toggle_end, block


def test_real_web_assets_including_i18n_are_served(clock) -> None:
    server = platform.Server(("127.0.0.1", 0), platform.Handler)
    plat = platform.Platform(clock=clock, token="test-token")
    server.platform = plat
    platform.Handler.platform = plat
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        for path, mime in (
            ("/", "text/html; charset=utf-8"),
            ("/style.css", "text/css; charset=utf-8"),
            ("/i18n.js", "text/javascript; charset=utf-8"),
            ("/app.js", "text/javascript; charset=utf-8"),
        ):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
                assert resp.status == 200
                assert resp.headers["Content-Type"] == mime
                assert "script-src 'self'" in resp.headers["Content-Security-Policy"]
                body = resp.read()
                if path == "/":
                    assert b'src="/i18n.js"' in body
                    assert b'id="lang-switch"' in body
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
