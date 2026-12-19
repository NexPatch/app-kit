"""nexpatch-app check sees the UX rules it can (contract/UX.md, plan 042, D287):
each rule finds what breaks it and leaves alone what follows it."""

from pathlib import Path

import pytest

from nexpatch_app import uxcheck
from nexpatch_app.uxcheck import (
    css_findings,
    frontend_findings,
    python_findings,
    template_findings,
    words_findings,
)

ROOT = Path(__file__).resolve().parent.parent


def rules(findings):
    return {(f.rule, f.firm) for f in findings}


@pytest.mark.parametrize(
    "css",
    [
        "a { color: navy; }",
        ".x { border: 1px solid white; }",
        ".x { background: Canvas; }",
        ".x { outline-color: CanvasText; }",
    ],
)
def test_colour_names_are_refused(css):
    assert rules(css_findings(css, "s.css")) == {("N3", True)}


@pytest.mark.parametrize(
    "css",
    [
        ".x { color: var(--np-red); border-color: currentColor; }",
        ".x { background: transparent; }",
        ".x { animation: red-pulse 1s; } @media (prefers-reduced-motion: reduce) { .x { animation: none } }",
        ".x { -webkit-mask: linear-gradient(black, transparent); }",
        ".x { grid-template-areas: 'field mark'; }",
        "/* color: white */ .x { color: var(--np-fg); }",
    ],
)
def test_tokens_masks_names_and_comments_pass(css):
    assert css_findings(css, "s.css") == []


def test_shadows_and_motion_without_reduced_motion_are_refused():
    assert rules(css_findings(".c { box-shadow: 0 1px 2px var(--np-line); }", "s.css")) == {
        ("N3", True)
    }
    assert css_findings(".c { box-shadow: none; }", "s.css") == []
    # D400: the kit's sheet is the one depth an app may give.
    assert css_findings(".c { box-shadow: var(--kit-sheet); }", "s.css") == []
    found = css_findings("@keyframes spin { to { transform: rotate(1turn) } }", "s.css")
    assert rules(found) == {("L6", True)}


PAGE_OK = """{% extends "nexpatch/base.html" %}
{% from "nexpatch/ui.html" import state_badge with context %}
{% block title %}{{ say.title }}{% endblock %}
{% block main_more %} wide-page{% endblock %}
{% block content %}
  <h1>{{ say.title }}</h1>
  <p>{{ say.intro }}&nbsp;{{ job.created_at | when }}</p>
  {{ state_badge(job.state) }}<th>{{ say.state }}</th>
  <img src="/_brand/icon.svg" alt="">
  <form method="post" action="/go" data-np-busy><button type="submit">{{ say.go }}</button>
    <button type="submit" class="secondary" name="no">{{ say.no }}</button></form>
  <script type="application/json" id="w">{{ say_json("js_") }}</script>
{% endblock %}
{% block scripts %}<script src="/static/app.js"></script>{% endblock %}"""


def test_a_page_that_follows_the_rules_has_no_finding():
    assert template_findings(PAGE_OK, "app/templates/ok.html") == []


@pytest.mark.parametrize(
    ("snippet", "rule", "firm"),
    [
        ('<p style="color: var(--np-red)">{{ say.x }}</p>', "N3", True),
        ("<script>alert(1)</script>", "N3", True),
        ('<script src="https://cdn.example/x.js"></script>', "N3", True),
        ('<img src="/static/a.png">', "N7", True),
        ('{{ job.created_at.strftime("%d.%m.%Y") }}', "N8", True),
        ("{{ job.state }}", "F3", True),
        ('<form method="post" action="/x"><button>{{ say.go }}</button></form>', "F1", True),
        ("{% block lang %}de{% endblock %}", "N4", False),
        ('<meta http-equiv="refresh" content="3">', "F3", False),
        ("<button>{{ say.a }}</button><button>{{ say.b }}</button>", "L1", False),
        ("<p>Hello world</p>", "N4", False),
    ],
)
def test_each_template_rule_finds_what_breaks_it(snippet, rule, firm):
    assert (rule, firm) in rules(template_findings(snippet, "app/templates/x.html"))


def test_a_form_with_more_than_five_fields_is_advice():
    form = '<form method="post" data-np-busy>' + '<input name="a">' * 6 + "</form>"
    assert rules(template_findings(form, "x.html")) == {("L7", False)}
    hidden = '<form method="post" data-np-busy>' + '<input type="hidden" name="a">' * 6
    assert template_findings(hidden + "</form>", "x.html") == []


def test_a_front_end_with_its_own_top_bar_is_refused():
    assert rules(frontend_findings("<header className='bar'/>", "web/app/shell.tsx")) == {
        ("L5", True)
    }
    with_shell = '<link rel="stylesheet" href="/_kit/shell.css"/><html lang="de">'
    assert frontend_findings(with_shell, "web/app/layout.tsx") == []


def test_words_need_both_languages_and_say_sie():
    assert words_findings('WORDS = {"de": {"a": "x"}, "en": {"a": "x"}}', "w.py") == []
    found = words_findings('WORDS = {"de": {"a": "x"}, "en": {"b": "y"}}', "w.py")
    assert rules(found) == {("N4", True)}
    assert rules(words_findings('WORDS = {"en": {"a": "x"}}', "w.py")) == {("N4", True)}
    du = words_findings('WORDS = {"de": {"a": "Hast du Zeit?"}, "en": {"a": "Time?"}}', "w.py")
    assert rules(du) == {("N4", False)}
    assert words_findings("WORDS = make_words()", "w.py") == []  # not literal: not read
    # No words of its own (all the kit's, as a briefing app): both empty is fine.
    assert words_findings('WORDS = {"de": {}, "en": {}}', "w.py") == []
    assert rules(words_findings('WORDS = {"de": {}, "en": {"a": "x"}}', "w.py")) == {("N4", True)}


def test_turning_off_the_kits_headers_is_advice():
    assert rules(python_findings("platform.setup(app, security_headers=False)", "m.py")) == {
        ("N3", False)
    }


def test_an_app_folder_is_read_but_dependencies_and_tests_are_not(tmp_path):
    (tmp_path / "app" / "templates").mkdir(parents=True)
    (tmp_path / "app" / "templates" / "x.html").write_text("{{ job.state }}")
    (tmp_path / "app" / "static").mkdir()
    (tmp_path / "app" / "static" / "s.css").write_text("a { color: navy }")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "lib.css").write_text("a { color: navy }")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.tsx").write_text("<header/>")
    found = uxcheck.ux_findings(tmp_path, "container")
    assert sorted(f.where for f in found) == ["app/static/s.css", "app/templates/x.html"]


def test_the_rules_named_are_the_rules_in_ux_md():
    text = (ROOT / "contract" / "UX.md").read_text()
    for rule in ("N3", "N4", "N7", "N8", "F1", "F3", "L1", "L5", "L6", "L7"):
        assert f"**{rule}**" in text
