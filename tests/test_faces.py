"""An agent's face as AgenticOS draws it (infra plan 057): nexpatch_app.faces
draws the very documents AgenticOS's avatar-blob.ts does, for handles,
colour slots and options (the fixture comes from the TypeScript itself:
scripts/gen_blob_fixtures.mjs)."""

import hashlib
import json
from pathlib import Path

import pytest

from nexpatch_app import faces

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "agenticos-blobs.json").read_text(encoding="utf-8")
)


def _svg(case: dict) -> str:
    opts = case["opts"]
    return faces.blob_svg(
        case["seed"],
        case["slot"],
        background=opts.get("background", True),
        thinking=opts.get("thinking", False),
        motion=opts.get("motion", True),
        size=opts.get("size"),
    )


def test_the_slot_colours_are_agenticos():
    assert [faces.oklch_to_hex(*lch) for lch in faces.AVATAR_SLOT_OKLCH] == FIXTURE["colours"]


@pytest.mark.parametrize("case", FIXTURE["whole"], ids=lambda c: f"{c['seed']}-{c['slot']}")
def test_whole_documents_are_equal(case):
    assert _svg(case) == case["svg"]


def test_every_case_is_equal():
    different = [
        (c["seed"], c["slot"], c["opts"])
        for c in FIXTURE["cases"]
        if hashlib.sha256(_svg(c).encode()).hexdigest() != c["sha256"]
    ]
    assert len(FIXTURE["cases"]) == 840
    assert different == []


def test_the_inline_face_is_the_bare_blob_without_a_stylesheet():
    svg = faces.face_svg("iris", 3)
    assert svg.startswith(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" class="np-agent-blob"'
        ' aria-hidden="true" focusable="false"><g class="b">'
    )
    assert "<style" not in svg and "<circle" not in svg
    assert (
        svg[svg.index('<g class="b">') :]
        == faces.blob_svg("iris", 3, background=False, motion=False)[
            len('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">') :
        ]
    )
    assert 'class="np-agent-blob t"' in faces.face_svg("iris", thinking=True)
