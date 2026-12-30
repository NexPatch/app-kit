# Design

An app has no colours, fonts or logo of its own. They come from the
installation's brand; the parts come from the kit. So a client's installation
shows the client's brand without a change to the app.

```css
/* the app's own static/style.css */
.offer { background: var(--np-card); border-radius: var(--np-radius); }
```

Use only the `--np-*` tokens; the contract lists them under
[Brand tokens](../contract/CONTRACT.md#brand-tokens). `nexpatch-app check`
refuses colours, font names, font files, outside imports and other corners in a
contract 3 app ([The style kit](../contract/CONTRACT.md#the-style-kit)). The
style guide is at `/_brand/guide.html` and `/_brand/guide.md`.

## What a page loads

`nexpatch/base.html` loads these in order, then the app's own CSS:

| Path | From | What |
|---|---|---|
| `/_brand/tokens.css`, `fonts.css`, `logo.svg`, `logo-dark.svg`, `icon.svg` | the installation | colours, fonts and marks |
| `/_brand/skins/<skin>.css` | the installation, if it sets `NEXPATCH_SKIN` | other token values for this app |
| `/_kit/`: `shell.css`, `app.css`, `layouts.css`, `look.css` and others | the kit | the frame and the parts |

**On your own computer an app looks neutral**: grey, the device's fonts, and the
app's title instead of a logo. That is the kit's fallback, not an error. How it
is generated: [CONTRIBUTING.md](../CONTRIBUTING.md#the-brand-tokens).

The top bar, the side bar and the footer come from the kit too, the same as on
the platform's other pages. See [Pages](pages.md).

## Static pages

An AgenticOS page may not load outside CSS, so `bundle` puts everything into
one file:

```bash
nexpatch-app bundle <dir> --brand <folder>
```

It inlines the page's `/_brand/tokens.css`, `/_kit/*.css`, `/_kit/send.js` and
`/_brand/*.svg`, without the fonts. `--brand` (or `NEXPATCH_BRAND_DIR`) is a
folder with the installation's `tokens.css` and logos; without it the page is
neutral.

## The look: the style guide's parts

```html
{% from "nexpatch/look.html" import picture_band, icon_tile, icon, poster with context %}
{% call picture_band(say.claim, say.home_intro) %}
  <a class="button secondary" href="/brand">{{ say.brand_kit }}</a>
{% endcall %}
<div class="card" data-np-state="needs">{{ icon_tile("hand", tone="needs") }} …</div>
{% call poster(t.title, "/templates/" ~ t.name, image=t.preview, video=t.clip, meta=say.kind_video) %}
  <a class="button secondary" href="/make?template={{ t.name }}">{{ say.make_video }}</a>
{% endcall %}
```

| Part | What |
|---|---|
| `picture_band(title=None, text=None)` | the band at the top of an overview: the installation's artwork with its credit line, or a glow without one. Actions go in the call block |
| `icon_tile(name, label=None, tone=None, size=None)` | a line icon in a tile. `tone`: `accent`, `working`, `needs`, `done` or `failed`; `size="large"` |
| `icon(name, label=None)` | the icon alone, in the text's colour |
| `poster(title, href, image, video, ...)` | a card filled by its picture ([below](#posters)) |
| `empty(text, href, label, icon=None)` | an empty list with its first action (from `nexpatch/ui.html`) |
| `data-np-state="<state>"` | the state's colour at the edge of a `.card`, poster, `<tr>` or list item. Put "needs you" first in a list |

Give an icon a `label` when it stands without text, so a screen reader can say
it. Use colour and pictures only where they mean something.

### Artwork and density

Optional, in app.toml:

```toml
[look]
artwork = "bioai-flock"  # a key of the installation's [[brand.artwork]]
density = "compact"      # tighter tables, lists and cards; or "comfortable"
```

`artwork` is the artwork's `key`, else its file name without the extension.
Pages read both as `kit.look`. More in the contract,
[The look](../contract/CONTRACT.md#the-look).

### Posters

- The picture is the link; the title and `meta` sit on it. Chips and actions go
  in the call block, under the picture.
- `ratio` is `4x5` (the default), `1x1`, `16x9` or `9x16`.
- `alt` describes the picture; `state` shows an agent's state.
- A video plays, without sound, only while the card is hovered or focused, and
  never with `prefers-reduced-motion`.
- Without `image` the card shows a glow and `fallback_icon`.
- On a `gallery` page write `<li>{{ poster(...) }}</li>`.

### Icons

The names are in `nexpatch_app.look.ICONS`; an unknown name draws a hexagon. To
add one from [Lucide](https://lucide.dev/icons/):

1. Add its name to `ICONS`.
2. Unpack the npm package `lucide-static`.
3. Run `python scripts/gen_icons.py <lucide-static>`.
