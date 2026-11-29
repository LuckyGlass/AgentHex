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
