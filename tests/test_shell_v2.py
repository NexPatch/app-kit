"""The shell's second version (2026-12-20): Home, the Apps menu with a pin
button per entry, the person's pinned apps, the app you are in as a label;
the side bar as a rail of icons; the pages' CSP allows the pins address; a
list's filter bar; the agent window's one-line status."""

from __future__ import annotations

import jinja2

from nexpatch_app import design, pages, platform
from tests.test_frame import _macros

PINS = "https://apps.example.org/_me/pins"
MENU = [
    {"section": "apps", "title": "Chat", "href": "https://chat.example.org/", "groups": []},
    {
        "section": "apps",
        "title": "Studio",
        "href": "https://studio.apps.example.org/",
        "name": "studio",
        "groups": [],
        "pinned": True,
    },
    {
        "section": "custom",
        "title": "Briefing",
        "href": "https://briefing.apps.example.org/",
        "name": "briefing",
        "groups": ["staff"],
        "pinned": True,
    },
]
SHELL = {
    "home": "https://home.example.org/",
    "docs": "https://docs.example.org/",
    "words": design.WORDS["en"],
    "menu": MENU,
    "pins_url": PINS,
}
USER = {"display": "Ada", "initials": "AL", "groups": ["staff"]}


def _bar(page: dict, shell: dict | None = None) -> str:
    return _macros("{{ s.top(shell, page) }}", shell=shell or SHELL, page=page)


def test_the_bar_has_home_apps_pins_and_where_you_are():
    html = _bar({"title": "Offers", "name": "offers", "user": USER, "back": "https://o.example/x"})
    nav = html[html.index('<nav class="np-nav"') : html.index("</nav>")]
    order = [
        nav.index(p) for p in (">Home<", 'class="np-apps"', 'class="np-pins"', 'class="np-app"')
    ]
    assert order == sorted(order)
    assert ">Docs<" not in nav  # in the footer only
    pins = nav[nav.index('class="np-pins"') : nav.index("</ul>", nav.index('class="np-pins"'))]
    assert ">Studio</a>" in pins and ">Briefing</a>" in pins and ">Chat</a>" not in pins
    assert '<a class="np-app" href="/" aria-current="page">Offers</a>' in nav
    assert f'data-np-pins-url="{PINS}"' in html and 'data-np-current="offers"' in html


def test_a_pinned_app_is_marked_not_repeated():
    html = _bar({"title": "Studio", "name": "studio", "user": USER})
    pins = html[html.index('class="np-pins"') :]
    assert '<a href="https://studio.apps.example.org/" aria-current="page">Studio</a>' in pins
    assert '<a class="np-app" href="/" aria-current="page" hidden>Studio</a>' in html


def test_each_entry_has_a_pin_button_that_posts_and_returns():
    html = _bar(
        {"title": "Offers", "name": "offers", "user": USER, "back": "https://o.example/x?a=1"}
    )
    studio = html[html.index('<li data-np-pin="studio"') :]
    studio = studio[: studio.index("</li>")]
    assert f'<form method="post" action="{PINS}" class="np-pin-form">' in studio
    assert '<input type="hidden" name="app" value="studio">' in studio
    assert '<input type="hidden" name="pinned" value="0">' in studio  # pinned: the button unpins
    assert '<input type="hidden" name="return" value="https://o.example/x?a=1">' in studio
    assert 'aria-pressed="true"' in studio and 'title="Unpin from the bar"' in studio
    # An entry without an app name is pinned by its host's first part.
    assert '<li data-np-pin="chat"' in html
    assert '<input type="hidden" name="app" value="chat">' in html


def test_without_a_pins_address_there_are_no_pin_buttons():
    html = _bar({"title": "Offers", "user": USER}, SHELL | {"pins_url": ""})
    assert "np-pin-form" not in html and "data-np-pins-url" not in html
    assert ">Studio</a>" in html[html.index('class="np-pins"') :]  # the installation's pins stay


def test_a_pin_of_a_group_the_person_lacks_is_not_shown():
    html = _bar({"title": "Offers", "user": {"display": "Bo", "initials": "B", "groups": []}})
    assert ">Briefing</a>" not in html


def test_home_draws_every_pin_for_its_script():
    html = _bar({"later": True, "current": "home"})
    assert '<a class="np-home" href="https://home.example.org/" aria-current="page">' in html
    assert '<li data-np-pin="briefing" data-np-groups="staff" hidden>' in html
    assert 'data-np-current="home"' in html


def test_the_menu_carries_the_installations_pins(monkeypatch):
    monkeypatch.setenv(
        "NEXPATCH_APPS",
        '[{"section": "apps", "title": "Studio", "href": "https://s.example/", "name": "studio",'
        ' "pinned": true}, {"section": "apps", "title": "X", "href": "https://x.example/"}]',
    )
    entries = design.apps_menu()
    assert [e.pinned for e in entries] == [True, False]


def test_the_pages_may_talk_to_the_pins_address_only(monkeypatch):
    monkeypatch.delenv("NEXPATCH_PINS_URL", raising=False)
    assert platform.page_headers() == platform.SECURITY_HEADERS
    monkeypatch.setenv("NEXPATCH_PINS_URL", PINS)
    csp = platform.page_headers()["Content-Security-Policy"]
    assert "connect-src 'self' https://apps.example.org;" in csp
    assert "form-action 'self' https://apps.example.org;" in csp
    monkeypatch.setenv("NEXPATCH_PINS_URL", "http://plain.example/_me/pins")
    assert design.pins_url() == "" and platform.page_headers() == platform.SECURITY_HEADERS


def test_a_side_bar_with_every_icon_is_a_rail():
    shell = {"icons": "/_kit/icons.svg", "icon_names": ["images"]}
    nav = [{"items": [{"label": "Work", "href": "/work", "icon": "images"}]}]
    assert '<aside class="np-side" data-np-rail>' in _macros(
        "{{ s.side(shell, page) }}", shell=shell, page={"nav": nav}
    )
    nav[0]["items"].append({"label": "Other", "href": "/o", "icon": ""})
    html = _macros("{{ s.side(shell, page) }}", shell=shell, page={"nav": nav})
    assert '<aside class="np-side">' in html


def _filter_page(query: dict) -> str:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(design.TEMPLATES_DIR)), autoescape=True
    )
    source = (
        '{% from "nexpatch/ui.html" import filter_bar with context %}'
        '{{ filter_bar("/items", query, [("kind", "Kind", [("a", "A"), ("b", "B")])]) }}'
    )
    say = pages.Words({})
    return env.from_string(source).render(query=query, say=say, kit={"path": "/_kit"})


def test_the_filter_bar_is_one_row_that_applies_at_once():
    html = _filter_page({"text": "", "kind": ""})
    assert (
        '<form method="get" action="/items" class="np-filter-bar" role="search" data-np-filters>'
        in html
    )
    assert 'placeholder="Search"' in html and '<option value="">All</option>' in html
    assert "np-filter-clear" not in html and "np-filter-on" not in html
    html = _filter_page({"text": "", "kind": "b"})
    assert '<option value="b" selected>B</option>' in html
    assert '<label class="np-filter np-filter-on">' in html
    assert '<a class="np-filter-clear" href="/items">Clear</a>' in html


def test_the_kit_ships_the_pins_script():
    """/_kit/pins.js for apps; infra copies the same file to /_brand/ for home."""
    script = (design.KIT_DIR / "pins.js").read_text()
    assert "data-np-pins-url" in script and 'credentials: "include"' in script
