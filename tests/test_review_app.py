import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "review-app"


def test_manifest():
    manifest = json.loads((HERE / "manifest.json").read_text())
    assert manifest["name"] == "NexPatch Review"
    assert manifest["public"] is False
    assert manifest["default_events"] == []
    assert manifest["default_permissions"] == {
        "checks": "write",
        "contents": "read",
        "pull_requests": "read",
        "metadata": "read",
    }


def test_create_page_sends_the_manifest():
    page = (HERE / "create.html").read_text()
    value = re.search(r"name=\"manifest\" value='(.*?)'>", page).group(1)
    assert json.loads(html.unescape(value)) == json.loads((HERE / "manifest.json").read_text())
