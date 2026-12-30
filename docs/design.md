# Design

An app has no colours of its own: they come from the installation's brand, and
the parts from the kit. The rules are in the contract,
[Brand tokens](../contract/CONTRACT.md#brand-tokens),
[The style kit](../contract/CONTRACT.md#the-style-kit) and
[The look](../contract/CONTRACT.md#the-look).

## The brand's tokens

`design = "nexpatch/1"` means **version 1 of the `--np-*` token contract** of
the brand kit (NexPatch/infra plan 020, D132: `--np-page`, `--np-card`,
`--np-tile`, `--np-fg`, `--np-muted`, `--np-sep`, `--np-line`, `--np-chev`,
`--np-accent`, `--np-accent-strong`, `--np-green`, `--np-red`, `--np-radius`,
`--np-font`), not a palette. The kit carries **no colour values**: its CSS
(`shell.css`, `app.css`) and its layout use only `var(--np-*)`, and a test
fails on any colour literal.

| Path | Served by | What |
|---|---|---|
| `/_brand/tokens.css`, `/_brand/logo.svg`, `logo-dark.svg`, `icon.svg`, `fonts.css` (+ `font-*.woff2`) | apphost, from the installation's brand kit; the app's own copy is the fallback: neutral, with the app's title for a logo | the colours, marks and fonts |
| `/_brand/skins/<skin>.css` | the installation only, when it sets `NEXPATCH_SKIN` | a skin: more `--np-*` values |
| `/_kit/shell.css`, `app.css`, `send.js` | the app (`platform.setup`) | the kit |

A container page loads `/_brand/tokens.css` **first**, then the fonts, the
skin, the kit's CSS, then its own. A client installation gets its own brand,
and an app another skin, without changing the app. The kit's CSS follows the
company style guide (`/_brand/guide.md`: Space Grotesk headings, H2 in
capitals, mono labels, 2 px corners, glass panels over a glow).

**One header, one navigation.** The top bar, the side bar and the footer
are the platform's shell, drawn from one macro file, `nexpatch/shell.html`
(plan 045, D309), the same as home's, docs', people's and the sign-in's
(infra renders theirs from the same file of the kit release it pins): Home,
the Apps menu with its search (Ctrl K or ⌘K), the app as the current item, the
person's menu, the style
guide and the app's version in the footer, in `NEXPATCH_LANGUAGE`. See
[Pages](pages.md) for an app's pages.

**Every app agrees to the style kit** (contract, "The style kit"):
`nexpatch-app check` refuses a contract 3 app whose pages do not extend
`nexpatch/base.html` or whose CSS carries a colour, a font name, a font
file, an outside import or a corner of its own (contracts 1 and 2: a
warning).

The fallback `src/nexpatch_app/brand/tokens.css` is **generated**, never
edited: `scripts/gen_tokens.py` renders `brand/tokens.css.j2` and
`brand/tokens-motion.css.j2` (copies of infra's
`ansible/roles/stack/templates/brand/`; the motion tokens `--np-motion-*`
since infra plan 048, D338) with
`brand/brand.toml` (the neutral `[brand]` values of NexPatch/brand-template),
as infra's stack role does. CI and a test fail when it is stale. To refresh
it, with a brand-template clone at its release:
`uv run python scripts/gen_tokens.py --from <infra clone> <brand-template clone>`.

**Without a brand kit an app looks neutral** (infra plan 061, D445): grey, the
device's fonts, the app's title instead of a logo and its first letter as the
icon; Home is the app's own start page and there is no Docs link. That is what
you see on your own computer. The company's look is never in the kit: it comes
from the installation, whose brand repository is the one source.

**Static apps** (AgenticOS pages: sandboxed, no outside CSS) get the
generated tokens **inlined at build time**: `nexpatch-app bundle <dir>`
turns the page's `<link href="/_brand/tokens.css">`, `/_kit/*.css`,
`/_kit/send.js` and `/_brand/*.svg` into inline `<style>`, `<script>` and
`data:` URLs (without the font). `--brand <folder>` or `NEXPATCH_BRAND_DIR`
names the installation's brand kit (a folder with its `tokens.css` and logos);
without one the page is neutral and `bundle` says so.

## The look: the style guide's parts

Every app looks like the style guide (`/_brand/guide.html`) because the
guide's parts are the kit's (infra plan 051, D365). `base.html` loads
`/_kit/look.css` after `app.css`; the macros are in `nexpatch/look.html`.
Only `--np-*` tokens, so the installation's brand decides every colour.

```toml
# app.toml (contract 3, container apps, optional)
[look]
artwork = "bioai-flock"  # a key of the installation's [[brand.artwork]]
density = "compact"      # or "comfortable" (the default)
```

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
| `picture_band(title=None, text=None)` | the band at the top of an overview: the artwork `[look] artwork` names, as the installation has it, dimmed, with the hex motif and its credit line; a title, a text and the actions of a call block sit on glass. Without artwork (or without `NEXPATCH_LOOK`): the glow |
| `icon_tile(name, label=None, tone=None, size=None)` | a Lucide line icon in the guide's square tile; `tone` is `accent`, `working`, `needs`, `done` or `failed`; `size="large"`. With `label` the icon says something to a screen reader, without it only goes with text |
| `icon(name, label=None)` | the icon alone, in the text's colour. The names are `nexpatch_app.look.ICONS` (`/_kit/icons.svg`); an unknown name draws the hexagon |
| `poster(title, href, image, video, alt, meta, ratio, state, fallback_icon)` | a media-first card: the picture fills it, the title and meta sit on glass over it, the picture is the link. A video plays its preview without sound only while the card is hovered or focused, never on its own, never with `prefers-reduced-motion` (`/_kit/look.js`). `ratio` `4x5`, `1x1`, `16x9` or `9x16`; without `image` the glow, the hex motif and `fallback_icon`. Chips and actions go in a call block, under the picture. In a `gallery` page write `<li>{{ poster(...) }}</li>`: the poster is then the gallery's card (class `np-media`; the gallery's own poster slot `np-poster` is another thing) |
| `empty(text, href, label, icon=None)` | (ui.html) the hex motif sits beside every empty state; `icon` puts an icon tile on it |
| `icon` on `[[pages]]` | the side bar draws it in a small tile before the page's label (the accent's on the current page; not in the tabs on phones) |
| `data-np-state="<state>"` on a `.card`, a `poster`, a `<tr>` or a list item | the state's colour at its edge (`state_badge`'s names); "needs you" also gets a faint wash and never moves. List it first |
| `[look] density = "compact"` | tighter tables, lists, cards and grids in every page of the app (`<html data-np-density>`) |

`artwork` is the artwork's own `key` in the installation's
`[[brand.artwork]]`, else its file name without the extension
(`bioai-flock`). apphost reads the label `look`, looks the artwork up and
passes it as `NEXPATCH_LOOK` (`{"artwork": {"src",
"alt", "credit"}, "density"}`, contract/CONTRACT.md, "The look"); pages read
it as `kit.look`. The calm rules stay (UX L6): colour and pictures where they
carry meaning, nothing moves but a preview the person points at and the
working state's ring.

**Icons.** The sprite holds the icons in `look.ICONS`, from Lucide (ISC,
`kit/icons-lucide-LICENSE.txt`). To add one, add its Lucide name to
`ICONS`, unpack the npm package `lucide-static` and run
`python scripts/gen_icons.py <lucide-static>`; a test compares the sprite with
the list.
