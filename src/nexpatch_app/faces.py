"""An agent's face as AgenticOS draws it (infra plan 057): the generated blob
from the agent's handle and colour slot, a port of AgenticOS's
``frontend/src/lib/avatar-blob.ts`` (Apache-2.0, Copyright 2026 Vstorm; the
blob's shapes are Blobatar's, MIT, Copyright 2026 Alain; see
``faces-NOTICE.txt``). Standard library only.

The same id always draws the same blob, so an agent looks the same in the
kit's window as in AgenticOS's console. ``blob_svg`` is ``blobSvg``: the same
document, character for character (``tests/fixtures/agenticos-blobs.json``,
made from the TypeScript by ``scripts/gen_blob_fixtures.mjs``, proves it).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# The body, a soft squircle centred on (50.9, 51.4) in a 100 x 100 box.
BLOB_BODY = (
    "M84.91 51.44C84.91 71.47 72.07 83.63 50.89 83.63C29.72 83.63 16.87 71.47 16.87 51.44"
    "C16.87 31.41 29.72 19.26 50.89 19.26C72.07 19.26 84.91 31.41 84.91 51.44Z"
)
BLOB_LEFT_EYE = (
    "M47.24 45.43C47.13 52.95 46.91 53.47 43.77 53.42C40.64 53.37 40.43 52.85 40.54 45.34"
    "C40.65 37.82 40.87 37.3 44.01 37.35C47.14 37.4 47.35 37.92 47.24 45.43Z"
)
BLOB_RIGHT_EYE = (
    "M65.15 45.55C65.37 54.87 65.14 55.52 61.7 55.6C58.26 55.68 58 55.04 57.79 45.72"
    "C57.57 36.41 57.79 35.76 61.24 35.68C64.68 35.59 64.93 36.24 65.15 45.55Z"
)
BLOB_SHEEN = "M30 34c5-8 14-11 21-11-9 3-15 8-18 16z"
# The house style's dusk pastels, which a seed picks from when nobody chose one.
DUSK_PASTELS = ("#bbd1ff", "#c7b8ff", "#9db4ff", "#f3c6e3", "#ffd2b8", "#a8e6d6")
SCALE_X = (1, 0.9, 1.08, 0.96, 1.04)
SCALE_Y = (1, 1.08, 0.92, 1.03, 0.96)
EYE_SHIFT = (0, -3, 3, -1.5, 1.5)
IN_DISC = 0.86
BARE = 0.98
EYE_SCALE = 1.12
EYES_AT = (52.85, 45.5)
BLOB_INK = "#0b0f18"
DISC_TINT = 0.3
THINKING_EYES = "translate(1.5 -2.5)"
# The ten colour slots (AgenticOS's --avatar-1..10), as oklch L, C, H.
AVATAR_SLOT_OKLCH = (
    (0.86, 0.085, 265),
    (0.85, 0.09, 300),
    (0.84, 0.095, 330),
    (0.83, 0.1, 20),
    (0.86, 0.1, 55),
    (0.89, 0.11, 95),
    (0.87, 0.1, 140),
    (0.86, 0.08, 175),
    (0.85, 0.08, 205),
    (0.85, 0.085, 240),
)
AVATAR_COLOR_COUNT = len(AVATAR_SLOT_OKLCH)

# The blink, glance and thinking bob inside the image (blobSvg's IMAGE_MOTION).
IMAGE_MOTION = "".join(
    [
        ".e,.l{transform-box:fill-box;transform-origin:center}",
        ".e{animation:blink 5.2s ease-in-out infinite}",
        ".l{animation:look 7.5s ease-in-out infinite}",
        ".t .b{animation:bob 2.6s ease-in-out infinite}",
        "@keyframes blink{0%,44%,50%,100%{transform:scaleY(1)}47%{transform:scaleY(.1)}}",
        "@keyframes look{0%,30%,100%{transform:translateX(0)}38%,55%{transform:translateX(7%)}"
        "63%,80%{transform:translateX(-6%)}}",
        "@keyframes bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}",
        "@media (prefers-reduced-motion:reduce){*{animation:none!important}}",
    ]
)


def js(number: float) -> str:
    """A number as JavaScript writes it in a template string."""
    if isinstance(number, int) or float(number).is_integer():
        return str(int(number))
    text = repr(float(number))
    if "e" in text:
        mantissa, exponent = text.split("e")
        sign = "-" if exponent.startswith("-") else "+"
        text = f"{mantissa}e{sign}{exponent.lstrip('+-').lstrip('0') or '0'}"
    return text


def _hash(seed: str) -> int:
    """FNV-1a, 32-bit, over UTF-16 code units (JavaScript's charCodeAt)."""
    h = 2166136261
    data = seed.encode("utf-16-le")
    for i in range(0, len(data), 2):
        h ^= data[i] | (data[i + 1] << 8)
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def chosen_slot(color_slot: object) -> int | None:
    """A colour slot the picker can store (1..10), or None."""
    if isinstance(color_slot, bool) or not isinstance(color_slot, int):
        return None
    return color_slot if 1 <= color_slot <= AVATAR_COLOR_COUNT else None


@dataclass(frozen=True)
class BlobLook:
    body: str
    scale_x: float
    scale_y: float
    eye_shift: float


def blob_look(seed: str, color_slot: int | None = None) -> BlobLook:
    h = _hash(seed)
    slot = chosen_slot(color_slot)
    return BlobLook(
        body=DUSK_PASTELS[h % len(DUSK_PASTELS)] if slot is None else f"var(--avatar-{slot})",
        scale_x=SCALE_X[h % len(SCALE_X)],
        scale_y=SCALE_Y[(h >> 3) % len(SCALE_Y)],
        eye_shift=EYE_SHIFT[(h >> 5) % len(EYE_SHIFT)],
    )


def blob_transform(look: BlobLook, background: bool) -> str:
    size = IN_DISC if background else BARE
    return (
        f"translate(50 {54 if background else 52}) "
        f"scale({js(size * look.scale_x)} {js(size * look.scale_y)}) translate(-50.9 -51.4)"
    )


def eye_shift_transform(look: BlobLook) -> str:
    return f"translate({js(look.eye_shift)} 0)"


EYE_SIZE_TRANSFORM = (
    f"translate({js(EYES_AT[0])} {js(EYES_AT[1])}) scale({js(EYE_SCALE)}) "
    f"translate({js(-EYES_AT[0])} {js(-EYES_AT[1])})"
)


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _to_gamma(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _hex_to_oklab(value: str) -> tuple[float, float, float]:
    r, g, b = (_to_linear(int(value[at : at + 2], 16) / 255) for at in (1, 3, 5))
    l_ = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (
        0.2104542553 * l_ + 0.793617785 * m - 0.0040720468 * s,
        1.9779984951 * l_ - 2.428592205 * m + 0.4505937099 * s,
        0.0259040371 * l_ + 0.7827717662 * m - 0.808675766 * s,
    )


def _js_round(x: float) -> int:
    return math.floor(x + 0.5)


def _oklab_to_hex(lab: tuple[float, float, float]) -> str:
    big_l, a, b = lab
    l_ = (big_l + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (big_l - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (big_l - 0.0894841775 * a - 1.291485548 * b) ** 3
    rgb = (
        4.0767416621 * l_ - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l_ + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l_ - 0.7034186147 * m + 1.707614701 * s,
    )
    return "#" + "".join(f"{_js_round(min(1, max(0, _to_gamma(c))) * 255):02x}" for c in rgb)


def oklch_to_hex(lightness: float, chroma: float, hue: float) -> str:
    rad = hue * math.pi / 180
    return _oklab_to_hex((lightness, chroma * math.cos(rad), chroma * math.sin(rad)))


def mix_hex(a: str, weight: float, b: str) -> str:
    x, y = _hex_to_oklab(a), _hex_to_oklab(b)
    return _oklab_to_hex(tuple(x[i] * weight + y[i] * (1 - weight) for i in range(3)))


def body_colour(seed: str, color_slot: int | None = None) -> str:
    """The body's fill as hex: the chosen slot's colour, else the seed's pastel."""
    slot = chosen_slot(color_slot)
    return blob_look(seed).body if slot is None else oklch_to_hex(*AVATAR_SLOT_OKLCH[slot - 1])


def blob_svg(
    seed: str,
    color_slot: int | None = None,
    *,
    background: bool = True,
    thinking: bool = False,
    motion: bool = True,
    size: int | None = None,
    color: str | None = None,
) -> str:
    """``blobSvg``: the blob as a self-contained SVG document, every colour
    worked out to hex."""
    look = blob_look(seed, color_slot)
    slot = chosen_slot(color_slot)
    body = color or (look.body if slot is None else oklch_to_hex(*AVATAR_SLOT_OKLCH[slot - 1]))
    dimensions = "" if size is None else f' width="{size}" height="{size}"'
    disc = (
        f'<circle cx="50" cy="50" r="50" fill="{mix_hex(body, DISC_TINT, "#ffffff")}"/>'
        if background
        else ""
    )
    eyes = (
        f'<g fill="{BLOB_INK}" transform="{eye_shift_transform(look)}">'
        f'<g transform="{EYE_SIZE_TRANSFORM}"><g class="l"><g class="e">'
        f'<path d="{BLOB_LEFT_EYE}"/><path d="{BLOB_RIGHT_EYE}"/></g></g></g></g>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"{dimensions}'
        + (' class="t"' if thinking else "")
        + ">"
        + (f"<style><![CDATA[{IMAGE_MOTION}]]></style>" if motion else "")
        + disc
        + f'<g class="b"><g transform="{blob_transform(look, background)}">'
        + f'<path d="{BLOB_BODY}" fill="{body}"/>'
        + f'<path d="{BLOB_SHEEN}" fill="#fff" fill-opacity="0.4"/>'
        + (f'<g transform="{THINKING_EYES}">{eyes}</g>' if thinking else eyes)
        + "</g></g></svg>"
    )


def face_svg(seed: str, color_slot: int | None = None, *, thinking: bool = False) -> str:
    """The face the kit draws inline (AgenticOS's ``AgentAvatar`` unframed: no
    disc, the body filling the portrait): ``blob_svg`` without its own
    stylesheet (the page's Content-Security-Policy allows none; the kit's
    agent.css moves the same classes), decorative."""
    svg = blob_svg(seed, color_slot, background=False, thinking=thinking, motion=False)
    head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"'
    head += ' class="t">' if thinking else ">"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"'
        f' class="np-agent-blob{" t" if thinking else ""}" aria-hidden="true" focusable="false">'
        + svg[len(head) :]
    )
