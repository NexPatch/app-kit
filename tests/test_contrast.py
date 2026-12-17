"""The agent-state colours reach the guide's 4.5:1 on every surface they sit on
(rule 8), in light and dark, in the kit's fallback brand (plan 042, D290)."""

import tomllib
from pathlib import Path

import pytest

from nexpatch_app.testing import contrast_ratio

BRAND = tomllib.loads((Path(__file__).resolve().parent.parent / "brand/brand.toml").read_text())[
    "brand"
]
# A state word is shown on the page, on a card and on a tile.
SURFACES = ("page", "card", "tile")
STATES = ("state_working", "state_needs", "state_done")
MINIMUM = 4.5


@pytest.mark.parametrize("theme", ["", "_dark"])
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("surface", SURFACES)
def test_every_state_colour_is_readable(state, surface, theme):
    ratio = contrast_ratio(BRAND[state + theme], BRAND[surface + theme])
    assert ratio >= MINIMUM, f"{state}{theme} on {surface}{theme}: {ratio:.2f}:1"


def test_the_ratio_follows_wcag():
    assert round(contrast_ratio("#000000", "#ffffff"), 1) == 21.0
    assert contrast_ratio("#777777", "#777777") == 1.0
