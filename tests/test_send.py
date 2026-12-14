from urllib.parse import parse_qs, urlsplit

import pytest

from nexpatch_app import send
from nexpatch_app.design import KIT_DIR

APP = "app_7kq2m9x4tc"


def test_payload():
    assert send.payload(APP, {"a": 1, "ä": "ö"}) == {"app": APP, "data": '{"a": 1, "ä": "ö"}'}
    with pytest.raises(send.SendError):
        send.payload("offers", {})


def test_form_link():
    link = send.form_link(
        "https://agents.example/forms/abc?lang=de",
        APP,
        {"firma": "Müller & Söhne", "anzahl": 3, "leer": None, "liste": ["a", "b"]},
    )
    parts = urlsplit(link)
    assert parts.scheme == "https" and parts.path == "/forms/abc"
    assert parse_qs(parts.query) == {
        "lang": ["de"],
        "app": [APP],
        "firma": ["Müller & Söhne"],
        "anzahl": ["3"],
        "liste": ['["a", "b"]'],
    }


def test_form_link_limits():
    with pytest.raises(send.SendError, match="https"):
        send.form_link("http://agents.example/f", APP, {})
    with pytest.raises(send.SendError, match="too much"):
        send.form_link("https://agents.example/f", APP, {"x": "y" * send.MAX_URL})


def test_send_js_matches():
    js = (KIT_DIR / "send.js").read_text()
    assert f'var ACTION = "{send.ACTION}";' in js
    assert f"var MAX_URL = {send.MAX_URL};" in js
    assert "/^app_[0-9a-hjkmnp-tv-z]{10}$/" in js
    # the workflows' trigger field data is text, sent through the page bridge
    assert "data: JSON.stringify(data)" in js
    assert "bridge.submit(values)" in js and "bridge.run" in js
    # a bridge that cannot send here falls back to the link
    assert 'e.message === "unavailable"' in js
