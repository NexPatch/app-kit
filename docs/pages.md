# Pages

```bash
nexpatch-app page add /posts --layout list --words posts --group make
```

This adds everything a page needs: the entry in `app.toml`, the route in
`app/main.py`, the template, the words in `app/words.py` and a test. The kit
then builds the side bar, marks the current page and writes the title.

The rules are in the contract,
[Pages and navigation](../contract/CONTRACT.md#pages-and-navigation), and in
[UX.md](../contract/UX.md).

## Pages in app.toml

```toml
[nav]
groups = ["make"]                 # the side bar's groups: keys of WORDS

[[pages]]
path = "/"
words = "overview"                # the link's label and the page's title
layout = "page"

[[pages]]
path = "/posts"
words = "posts"
group = "make"
layout = "list"
icon = "file-text"                # optional: a Lucide icon for the side bar

[[pages]]
path = "/posts/{id}"
words = "post"
layout = "detail"
nav = false                       # reached from the list
```

Links known only at run time come from a function:

```python
@platform.nav_children("/projects")
def projects(request):
    return [(p.title, f"/projects/{p.id}") for p in recent_projects()]
```

## Layouts

Each page extends the layout it names, `nexpatch/layouts/<layout>.html`:

| Layout | For | Blocks |
|---|---|---|
| `page` | anything else | `heading`, `action`, `body` |
| `list` | records | `heading`, `action`, `filters`, `list`, `empty` |
| `gallery` | pictures, videos, templates | `heading`, `action`, `filters`, `cards`, `empty` |
| `form` | input | `heading`, `intro`, `fields`, `submit` |
| `detail` | one record | `heading`, `state`, `facts` (`<dt>`/`<dd>`), `actions`, `history` |
| `workspace` | a person and an agent working on one thing | `heading`, `state`, `actions`, `work`, `panel`, `panel_bar` |
| `job` | a job's progress | see [Jobs](jobs.md) |

`action` is the page's one primary action. Some layouts read values from the
page's context:

| Layout | Context |
|---|---|
| `list`, `gallery` | `items` (without any, the page shows the empty state), `empty_text`, `empty_href`, `empty_label` |
| `form` | `errors`, `form_action`, `submit_label`, `submit_busy`, `cancel_url` |
| `detail` | `state` |
| `workspace` | `state`, `about` (the item the [agent window](agent.md#your-apps-agent) is about), `panel_label` |

### Gallery

Write one `<li>` per card. The kit puts the first picture or video on top
(16:9), then the title, the text and `.np-actions`. A link in the title makes
the whole card clickable.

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

### Workspace

The work fills the page. If you fill `panel`, it stays beside the work while
that scrolls; on narrow screens it becomes a bar at the bottom (`panel_bar`)
that opens it.

```html
{% extends "nexpatch/layouts/workspace.html" %}
{% block state %}{{ state_badge(post.state) }}{% endblock %}
{% block actions %}<a class="button" href="/posts/{{ post.id }}/approve">{{ say.approve_post }}</a>{% endblock %}
{% block work %}<article class="card">…</article>{% endblock %}
```

### Width

The kit sets the frame's width; an app never changes it. Pages use the whole
window up to 1920 px, while text and forms keep a readable width. To use a wide
screen, put parts side by side in `<div class="np-grid">`.

An installation can change `--np-frame` and `--np-gutter` in its `tokens.css`
or skin.

## Front ends

```python
platform.front_end(app, "/ui", HERE / "ui")
```

This serves a built front end (React, or Next.js `out/`) inside the same frame,
including its routes below `/ui/`. Never build the frame in JavaScript.

## Words, time, parts and errors

```python
from nexpatch_app import design, pages, platform
from app.words import WORDS  # {"de": {...}, "en": {...}}, same keys, German says "Sie"

templates = design.templates(HERE / "templates", app_words=WORDS)
platform.setup(app, config=CONFIG, words=WORDS)


@app.get("/")
def home(request: Request):
    return pages.render(templates, request, "index.html", offers=offers.recent())
```

| In a template | What |
|---|---|
| `{{ say.start }}` | a word in the installation's language: the app's `WORDS`, else the kit's |
| `{{ moment \| when }}`, `{{ moment \| day }}` | a time or date in the company's time zone (`NEXPATCH_TIMEZONE`, default Europe/Berlin) |
| `{{ say_json("js_") }}` | the `js_*` words as JSON, for `<script type="application/json">` (inline scripts are not allowed) |
| `<form data-np-busy>` | the button answers at once and takes no second click |
| `<select data-np-only-with>` | an option that shows only with another field's value |
| `data-np-copy` | copies a text and says so |

Import parts from `nexpatch/ui.html`, `with context`:

| Part | What |
|---|---|
| `state_badge` | an agent's state in words and colour |
| `empty` | an empty list with its first action |
| `field` | a form field that keeps its value and shows its error |
| `error_summary` | all errors at the top of a form |
| `decision` | a decision that names its effect |
| `section_head(title, text)` | a section's heading with a sentence beside it; use `{% call %}` to add an action |

**Errors.** A person who meets an error sees a page in their language, never
JSON. Raise `platform.PageError(404)`, or `PageError(403, "not_yours")` to name
the text. Routes under `/_app/`, `/api/`, `/_kit/`, `/_brand/` and `/static/`
keep JSON errors.

**In tests**, `testing.assert_words_complete(WORDS)` finds missing or empty words
and a German "du". `testing.contrast_ratio(fg, bg)` measures two colours.

## What check says

`nexpatch-app check` reports a broken rule as `warning: UX <rule>`. From
2027-02-01 the firm rules, S1–S8 among them, are errors for a contract 3 app.
Each is explained in [UX.md](../contract/UX.md). `check --live` adds S10: the
installation has the artwork `[look]` names.

An older app that still passes `app_nav` and `nav_current` gets the same side
bar until it moves to `[[pages]]`.
