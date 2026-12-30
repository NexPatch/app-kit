# Pages

The pages of a container app: how to declare them, the seven layouts, and the
words, times, parts and errors every page gets. The rules are in the contract,
[Pages and navigation](../contract/CONTRACT.md#pages-and-navigation), and in
[UX.md](../contract/UX.md).

## Pages and navigation in app.toml

An app declares its pages in `app.toml`; nobody writes navigation code. The
kit builds the side bar, marks the current page from the request's path and
writes the `<title>` ("Posts · Studio") and a layout's `<h1>` from the page's
words (contract, "Pages and navigation"; D311):

```toml
[nav]
groups = ["make"]                 # the side bar's groups: keys of WORDS

[[pages]]
path = "/"
words = "overview"
layout = "page"

[[pages]]
path = "/posts"
words = "posts"
group = "make"
layout = "list"

[[pages]]
path = "/posts/{id}"
words = "post"
layout = "detail"
nav = false                       # reached from the list

[[pages]]
path = "/templates"
words = "templates"
group = "make"
layout = "gallery"
icon = "layout-template"          # optional (plan 051): a Lucide icon for the side bar
```

`nexpatch-app page add /posts --layout list --words posts --group make`
(`--icon file-text` for the icon) writes the entry, the route in
`app/main.py`, the page on its layout, the words in `app/words.py` and a
test. Each page extends one of **seven layouts** (D312, and plan 051's
`gallery` and `workspace`, D366), so every app has the same anatomy:

| Layout | Template | Blocks | Context |
|---|---|---|---|
| `page` | `nexpatch/layouts/page.html` | `heading`, `action` (the one primary action), `body` | |
| `list` | `nexpatch/layouts/list.html` | `heading`, `action`, `filters`, `list`, `empty` | `items` (empty: the empty state), `empty_text`, `empty_href`, `empty_label` |
| `gallery` | `nexpatch/layouts/gallery.html` | `heading`, `action`, `filters`, `cards` (one `<li>` per card), `empty` | as `list` |
| `form` | `nexpatch/layouts/form.html` | `heading`, `intro`, `fields`, `submit` | `errors`, `form_action`, `submit_label`, `submit_busy`, `cancel_url` |
| `detail` | `nexpatch/layouts/detail.html` | `heading`, `state`, `facts` (`<dt>`/`<dd>`), `actions`, `history` | `state` |
| `workspace` | `nexpatch/layouts/workspace.html` | `heading`, `state`, `actions`, `work`, `panel` (empty unless the app fills it), `panel_bar` | `state`, `about` (the item the agent window's messages are about), `panel_label` |
| `job` | `nexpatch/layouts/job.html` (= `nexpatch/job.html`) | see [Jobs](jobs.md) | |

**The width** (plan 051, D364) is the frame's, one for the top bar, the
pages and the footer: the whole window up to `--np-frame` (default 1920 px)
with a gutter `--np-gutter` that grows with the screen, both settable in an
installation's `tokens.css` or skin. A page with the side bar uses the whole
width, and what is inside keeps a measure so nothing stretches: paragraphs at
72 characters, a `form` page's form at 46rem, a table as wide as its columns
need (at least 48rem, at most the page), an empty state or error summary at
46rem. To use the width, put parts side by side in `<div class="np-grid">`
(columns of at least 20rem, as many as fit). An app sizes what is inside its
page, never the frame (S7).

A list known only at run time comes from a function:

```python
@platform.nav_children("/projects")
def projects(request):
    return [(p.title, f"/projects/{p.id}") for p in recent_projects()]
```

**Front ends** get the same shell from the server (D313):
`platform.front_end(app, "/ui", HERE / "ui")` answers the built front end's
`index.html` (and every route below `/ui/` that is not a file) inside
`base.html`: its scripts and styles in `<head>`, its body in `<main>`. An
exported page (`/ui/about.html`, Next.js `out/`) gets the shell the same way;
other files are served as they are. Never a shell in JavaScript.

**A gallery** (templates, a library, pictures, videos) draws its cards in
a grid that fills the page, each at least 280 px wide, one column on a
phone. A card is an `<li>`; the kit draws it as glass and lays out what is
in it: a poster first (the first `<img>`, `<picture>`, `<video>` or
`.np-media`, edge to edge, 16:9), a title (`<h2>` or `<h3>`; a link in it
makes the whole card its target), text, and `.np-actions` at the card's foot.

```html
{% extends "nexpatch/layouts/gallery.html" %}
{% block action %}<a class="button" href="/templates/new">{{ say.new_template }}</a>{% endblock %}
{% block cards %}{% for t in items %}
  <li>
    <img src="{{ t.poster }}" alt="">
    <h2><a href="/templates/{{ t.id }}">{{ t.title }}</a></h2>
    <p class="muted">{{ t.note }}</p>
  </li>
{% endfor %}{% endblock %}
```

**A workspace** is where a person and an agent work on one thing (a post, a
draft, a job's stages): the work fills the page, and a panel the app fills
itself (`{% block panel %}`) sits beside it, as long as the page and sticky
while the work scrolls. The agent is the window over every page
([Agent](agent.md#your-apps-agent)); its messages are about the context's
`about`. Where the workspace is narrower than 52rem (a phone, a tablet, a narrow window), the
panel turns into a bar at the bottom of the page (`{% block panel_bar %}`)
that opens it over the page, with the browser's popover: no script. Without
a panel the work takes the whole width.

```html
{% extends "nexpatch/layouts/workspace.html" %}
{% block state %}{{ state_badge(post.state) }}{% endblock %}
{% block actions %}<a class="button" href="/posts/{{ post.id }}/approve">{{ say.approve_post }}</a>{% endblock %}
{% block work %}<article class="card">…</article>{% endblock %}
```

Their CSS is `/_kit/layouts.css` (base.html loads it after `app.css`);
like every page they use the width the frame gives them and never change it
(S7).

`nexpatch-app check` warns (UX rules S1–S10) until 2027-02-01, then refuses a
contract 3 app: no `[[pages]]`, a page route that is not declared, a declared
path without a route, words missing in `de` or `en`, a template that does not
extend its layout, a frame of its own (`<header>`, `<footer>`, `app_nav`), one
of our pages shown in an `<iframe>` (S6), CSS that changes the frame's
width (S7), a gallery without cards, or a workspace without its work or a panel (S8; the
agent window counts as the panel).
`check --live` adds S10: `[look] artwork` must be one of the installation's
artwork, as `/_brand/brand.json` lists it.
An app that still passes `app_nav` and `nav_current` gets its side bar drawn
the same way until it moves.

**The shell's code comes with the kit, its content from the installation**
(D310): markup and CSS from the kit version the app pins (tested together in
its CI and the canary); links, Apps menu, language, skin and brand at run
time (`NEXPATCH_*`, `/_brand/`). A change to the shell reaches the apps with
the kit bumps of the installation's repository (D314); `shell_version` in
`shell.html` (`design.SHELL_VERSION`) counts changes a page around it must
follow, and such a bump always goes through a person.

## Words, time, parts and errors

What every container page needs beyond the shell comes from the kit, so an
app uses it instead of writing its own (infra plan 042, D285, D286; the
rules: `contract/UX.md`):

```python
from nexpatch_app import design, pages, platform
from app.words import WORDS  # {"de": {...}, "en": {...}}, same keys, German says "Sie"

templates = design.templates(HERE / "templates", app_words=WORDS)
platform.setup(app, config=CONFIG, words=WORDS)


@app.get("/")
def home(request: Request):
    return pages.render(templates, request, "index.html", offers=offers.recent())
```

| In a page | What |
|---|---|
| `{{ say.start }}` | a word in the installation's language (`NEXPATCH_LANGUAGE`): the app's `WORDS`, then the kit's page words (`pages.UI_WORDS`), then the shell's |
| `{{ moment \| when }}`, `{{ moment \| day }}` | the company's time (`NEXPATCH_TIMEZONE`, default Europe/Berlin), the language's format |
| `{{ say_json("js_") }}` | the `js_*` words as JSON for `<script type="application/json">` (the page allows no inline script) |
| `{% from "nexpatch/ui.html" import state_badge, empty, field, error_summary, decision, section_head with context %}` | the parts: an agent's state in words and its token (working turns, "needs you" never moves), an empty list with its first action, a field that keeps its value and says its error, the error summary at the top, a decision that names its effect |
| `{{ section_head(say.scenes, say.scenes_intro) }}`, or `{% call section_head(title, text) %}…{% endcall %}` with an action | a section's header as the style guide draws it: the H2 on the left, one or two sentences on the right, stacked on phones |
| `<form data-np-busy>`, `<select data-np-only-with>`, `data-np-copy` | `/_kit/forms.js`, on every page: the button answers at once and takes no second click, an option only with another field's value, copy with a status line |

The rules these blocks serve are [contract/UX.md](../contract/UX.md);
`nexpatch-app check` reports what it can see of them as `warning: UX <rule>`
(firm ones become errors for contract 3 with the release planned for
2027-02-01).

A browser that opens a page and meets an HTTP error gets `nexpatch/error.html`
in its language, never JSON; `raise platform.PageError(404)` or
`PageError(403, "not_yours")` names the text. Routes under `/_app/`, `/api/`,
`/_kit/`, `/_brand/` and `/static/` keep JSON errors. In tests,
`testing.assert_words_complete(WORDS)` refuses differing keys, empty words and
"du"; `testing.contrast_ratio(fg, bg)` measures a token pair.
