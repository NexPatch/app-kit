"""Calm glass (D400–D402): sheets, not boxes; quiet labels and states;
corners by size; capitals only in a section's header."""

import re

from nexpatch_app import design

KIT = design.KIT_DIR


def rule(css: str, selector: str) -> str:
    """The declarations of the first rule that starts with ``selector {``."""
    start = re.search(r"(?m)^" + re.escape(selector) + r" \{", css).start()
    return css[start : css.index("}", start)]


def test_a_sheet_has_depth_from_its_shadow_not_a_border():
    app = (KIT / "app.css").read_text()
    card = rule(app, ".card")
    assert "border: 0;" in card and "box-shadow: var(--kit-sheet);" in card
    assert "border-radius: var(--kit-surface);" in card
    assert (
        "--kit-sheet:" in app
        and "--kit-surface: var(--np-radius-surface, var(--np-radius));" in app
    )
    # No second drawn line on a sheet (the guide's old hairline).
    assert ".card::before" not in (KIT / "look.css").read_text()


def test_nothing_is_framed_inside_a_sheet():
    app = (KIT / "app.css").read_text()
    inner = rule(app, ".card .card")
    assert "box-shadow: none;" in inner and "padding: 0;" in inner
    assert "border" not in rule(app, ".np-empty")
    assert "border" not in rule(app, ".np-decision")


def test_states_are_quiet_pills_with_a_dot_and_their_word():
    app = (KIT / "app.css").read_text()
    assert "background: color-mix(in srgb, currentColor 12%, transparent);" in rule(
        app, ".badge.np-state"
    )
    assert "border-radius: 50%;" in rule(app, ".badge.np-state::before")
    labels = rule(app, ".label, .badge, .tag")
    assert "uppercase" not in labels and "var(--np-font)" in labels
    agent = (KIT / "agent.css").read_text()
    assert "border-left" not in rule(agent, ".np-agent-item")
    assert "background: var(--np-state-needs);" in agent


def test_capitals_only_in_a_sections_header():
    app = (KIT / "app.css").read_text()
    assert "uppercase" not in rule(app, "h2")
    assert "text-transform: uppercase;" in rule(app, ".np-section-head > h2")
    assert not re.search(r"\.np-group \{[^}]*uppercase", (KIT / "shell.css").read_text())


def test_quiet_controls_and_fields_that_keep_their_edge():
    app = (KIT / "app.css").read_text()
    secondary = rule(app, "button.secondary, .button.secondary")
    assert "background: var(--kit-wash);" in secondary and "border-color: transparent;" in secondary
    # WCAG 1.4.11: a field's edge stays visible.
    assert "border: 1px solid var(--np-sep);" in app


def test_corners_by_size_pass_the_design_check():
    assert design.css_problems(".a { border-radius: var(--np-radius-surface); }", "a") == []
    assert (
        design.css_problems(
            ".a { border-radius: var(--np-radius-control, var(--np-radius)); }", "a"
        )
        == []
    )
    assert design.css_problems(".a { border-radius: 12px; }", "a")  # a value of its own: no


def test_less_transparency_makes_sheets_solid():
    app = (KIT / "app.css").read_text()
    block = app[app.index("@media (prefers-reduced-transparency: reduce)") :]
    assert "background: var(--np-card);" in block[: block.index("}\n}")]


def test_in_dark_the_depth_is_the_pages_never_a_light_halo():
    """The text colour is light in dark: as a shadow it would glow under the
    sheet. Dark sheets and menus take their depth from the page colour; the
    text colour only for the inner light edge."""
    for name in ("app.css", "shell.css", "glass.css"):
        css = (KIT / name).read_text()
        dark = css[css.index("@media (prefers-color-scheme: dark)") :]
        dark = dark[: dark.index("\n}\n")]
        outer = [t for t in re.split(r",\s*(?![^()]*\))", dark) if "inset" not in t and "px" in t]
        assert outer and not any("var(--np-fg)" in t for t in outer), (name, outer)


# --- liquid glass (D403) -----------------------------------------------------------


def test_every_page_loads_the_liquid_glass():
    base = (design.TEMPLATES_DIR / "nexpatch" / "base.html").read_text()
    assert (
        '{{ kit.path }}/glass.css{{ kit.v }}">' in base
        and '{{ kit.path }}/glass.js{{ kit.v }}" defer>' in base
    )
    assert base.index("/look.css") < base.index("/glass.css")
    assert design.css_problems((KIT / "glass.css").read_text(), "glass.css") == []


def test_only_the_layer_above_the_content_bends():
    js = (KIT / "glass.js").read_text()
    bend = js[js.index("var BEND = [") : js.index("];", js.index("var BEND = ["))]
    light = js[js.index("var LIGHT = [") : js.index("];", js.index("var LIGHT = ["))]
    for part in (".np-bar", ".np-band-panel", ".np-media-glass"):
        assert f'"{part}"' in bend
    # Large surfaces that stay while the page scrolls get light, not the bend (60 fps).
    for part in (".np-agent-on > .np-agent", ".np-panel"):
        assert f'"{part}"' in light and f'"{part}"' not in bend
    # The agent window (plan 057) looks like AgenticOS's own: no glass (D410).
    assert "np-agent-window" not in js and "np-agent-launch" not in js
    assert ".card" not in bend  # never the content itself


def test_liquid_glass_steps_back_when_asked():
    js = (KIT / "glass.js").read_text()
    assert 'matchMedia("(prefers-reduced-transparency: reduce)").matches) { return; }' in js
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in js
    css = (KIT / "glass.css").read_text()
    assert "@media (prefers-reduced-transparency: reduce)" in css
    # Where the bend is not drawn, frost with the same light.
    assert '[data-np-glass="frost"] .np-glass' in css
