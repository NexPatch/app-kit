"""One header on every page (infra plan 064): groups and descriptions in the
Apps menu, a second row for the page's own controls, and what a page whose
HTML is the same for everyone gives /_kit/bar.js to fill in the person."""

from __future__ import annotations

import json
import re

from nexpatch_app import design
from tests.test_frame import _macros
from tests.test_shell_v2 import MENU, SHELL, USER


def _bar(page: dict, menu: list[dict] = MENU, row: str = "") -> str:
    return _macros(
        "{{ s.top(shell, page, row | safe) }}", shell=SHELL | {"menu": menu}, page=page, row=row
    )


def _sections(html: str) -> dict[str, list[str]]:
    panel = html[html.index('class="np-apps-panel"') : html.index("</details>")]
    return {
        re.search(r'np-apps-head">([^<]*)<', part)[1]: re.findall(
            r"<li [^>]*><a [^>]*>([^<]*)<", part
        )
        for part in panel.split('<div class="np-apps-section">')[1:]
    }


GROUPED = [
    MENU[0] | {"group": "Work", "description": "Chat and calls"},
    MENU[1] | {"group": "Our apps"},
    {"section": "apps", "title": "Files", "href": "https://files.example.org/", "group": "Work"},
    MENU[2] | {"group": "Our apps"},
    {
        "section": "admin",
        "title": "Uptime",
        "href": "https://up.example.org/",
        "groups": ["admins"],
    },
]


def test_without_groups_the_menu_keeps_homes_sections():
    assert _sections(_bar({"user": USER})) == {
        "Apps": ["Chat", "Studio"],
        "Custom apps": ["Briefing"],
    }


def test_groups_head_the_menu_in_the_order_they_first_appear():
    admin = USER | {"groups": ["staff", "admins"]}
    assert _sections(_bar({"user": admin}, GROUPED)) == {
        "Work": ["Chat", "Files"],
        "Our apps": ["Studio", "Briefing"],
        "Admin": ["Uptime"],
    }
    assert "Admin" not in _sections(_bar({"user": USER}, GROUPED))


def test_the_description_is_the_entrys_title():
    html = _bar({"user": USER}, GROUPED)
    assert '<a href="https://chat.example.org/" title="Chat and calls">Chat</a>' in html
    assert '<a href="https://files.example.org/">Files</a>' in html


def test_the_search_waits_for_its_script():
    html = _bar({"user": USER})
    assert '<div class="np-apps-search" hidden>' in html
    assert 'placeholder="Find a tool"' in html and ">Nothing found</p>" in html


def test_a_second_row_only_for_a_page_that_has_one():
    assert "np-row" not in _bar({"user": USER})
    html = _bar({"user": USER}, row="<button>3D</button>")
    first, second = html.split('<div class="np-row">')
    assert "np-me" in first and "<button>3D</button>" in second
    assert second.rstrip().endswith("</header>")


def test_a_page_for_everyone_names_its_sign_in():
    html = _bar({"later": True, "current": "docs", "person_url": "/oauth2/userinfo"}, GROUPED)
    assert 'data-np-person="/oauth2/userinfo"' in html
    assert '<li data-np-pin="up" data-np-groups="admins" hidden>' in html
    # A page drawn for the person needs none, and home still fills in its own.
    assert "data-np-person" not in _bar({"user": USER, "person_url": "/oauth2/userinfo"})
    assert "data-np-person" not in _bar({"later": True, "current": "home"})


def test_a_page_may_keep_the_search_keys():
    assert "data-np-own-search" in _bar({"user": USER, "own_search": True})
    assert "data-np-own-search" not in _bar({"user": USER})


def test_the_menu_reads_groups_and_descriptions(monkeypatch):
    entry = {"section": "apps", "title": "X", "href": "https://x.example/"}
    monkeypatch.setenv(
        "NEXPATCH_APPS",
        json.dumps(
            [entry | {"group": " Work ", "description": "a\n b"}, entry | {"group": 3}, entry]
        ),
    )
    assert [(e.group, e.description) for e in design.apps_menu()] == [
        ("Work", "a b"),
        ("", ""),
        ("", ""),
    ]


def test_the_kit_ships_the_bars_script():
    script = (design.KIT_DIR / "bar.js").read_text()
    for part in ("data-np-person", "data-np-own-search", "np-apps-find"):
        assert part in script
    base = (design.TEMPLATES_DIR / "nexpatch/base.html").read_text()
    # Before pins.js, which reads the entries this one shows.
    assert base.index("/bar.js") < base.index("/pins.js")
