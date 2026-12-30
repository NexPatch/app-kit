# Agent

There are two directions, and an app can use either or both:

- [The agent's face](#the-agents-face): agents outside the app use its tools
  and state and show its results in the chat.
- [Your app's agent](#your-apps-agent): the app shows its own agent to the
  people who use it.

## The agent's face

Declare a tool, and optionally the app's state, a guide and views. The rules
are in the contract, [The agent's face](../contract/CONTRACT.md#the-agents-face).

```toml
[[provides]]
name = "make_post"
description = "Start a post from a brief; answers at once with the job"
effect = "change"                 # read, change or outside (only outside waits for a person)
job = "post"                      # template jobs: the kind of job it starts
view = "job"                      # the view the chat draws with the answer

[agent]
state = true                      # GET /_app/state and the tool `state`
guide = "agent.md"                # before a line ---: instructions; after it: the tool `guide`

[[views]]
name = "job"
layout = "job"                    # card, table, state, job or media; or template = "app/views/x.html"
```

| In Python | What |
|---|---|
| `@platform.state` | `fn()` returns `summary`, `attention` and `counts` (a dict or `platform.State`). A `jobs` app without one answers from its jobs |
| `platform.job_tool(name, description, InModel, prepare=None)` | a tool that queues a job and answers at once with `{"job", "state", "href"}` (`platform.JobStarted`). `prepare(data, call)` makes the job's input |
| `platform.job_page("/posts/{id}")` | the job's page in the app (default `/jobs/{id}`) |
| `@platform.job_result` | `fn(job)` returns a dict that `job_status` adds to a finished job's `result` |

The kit adds the tools `state`, `guide`, `job_status` and `job_cancel` where
they apply. The Dockerfile needs two more labels, `agent` and `views`, from the
build arguments `APP_AGENT` and `APP_VIEWS`.

`nexpatch-app check` checks agent.md and warns about a tool without `effect`;
`check --live` checks `/_app/agent`, the state and the kit's tools.

### Views: results in the chat

A view draws a tool's result in the chat. Declare it in `[[views]]` and name it
on the tool (`view = "posts"`). The kit serves it as one document of at most
512 KiB that loads nothing from elsewhere.

| Layout | Draws |
|---|---|
| `card` | one record: `title` or `name`, a `state` badge, the other fields |
| `table` | `rows` (or the first list of objects), sortable; a row's `href` opens it in the app |
| `state` | the app's state: `summary`, `counts`, `attention`. The tool `state` draws a view named `state` |
| `job` | a job until it ends, with *Cancel* while it runs. This view must be named `job` |
| `media` | `media` or `image` (a `data:image/...;base64,` address or `{src, alt, caption}`), `title`, `text` |

Every layout also shows `used` (what the result was made from) and `check`
(what the person should check), and ends with a link into the app (from
`APP_BASE_URL`). The app's word `field_<key>` is a field's label.

**A view of your own** is a template that extends `nexpatch/views/base.html`.
Its block `draw` sets `window.NPView = {draw: function (data, kit) {...}}`, and
it sets data only as text. `check` refuses one that loads from elsewhere or
does not extend the base.

**In tests**, `testing.render_view("posts", {"rows": [...]})` returns the
document, its `problems` and a `preview` to open in a browser. With Node on
PATH it also returns what was drawn (`text`), the tools called and the links
opened. `answers` and `actions` play a job's progress or a click.

## Your app's agent

Every container app with a database can show its agent: a round button at the
bottom right opens a chat window, the same in every app. Each person has their
own conversations.

**To turn it on**, grant the app an agent in site.toml:

```toml
[[apps.app]]
agents = ["Iris"]                 # the first one leads
```

The app needs `database`, for the conversations, and `agents`, to ask the
agent. There is nothing to install or copy: the window comes with the kit, and
so do its fixes. `nexpatch-app check` warns when an app has agents but no
database.

### Make it fit your app

All optional. Start tiles, at most four, go in app.toml:

```toml
[[agent.start]]
label = "start_post"        # the tile: a key of the app's WORDS (de and en)
ask = "start_post_ask"      # what the agent is asked: a key of WORDS ({agent}, {page})
icon = "image"              # a Lucide icon of the kit
```

| Add | Effect |
|---|---|
| the word `agent_lead_line` | the welcome's line on what the agent does |
| words `tool_<name>` | names for the agent's tool steps |
| `{% block agent_about %}post:{{ post.id }}{% endblock %}` | messages from this page are about this item ([below](#say-what-an-item-is)) |
| `{% block agent_note %}` | the agent's note on the item, as plain text under the window's header |
| `platform.agent_attach(url, accept)` | people can give the agent files ([below](#take-files)) |
| `[agent] waits = false` | no "What waits for you" in the window; the button keeps its dot |
| `[agent] window = false` | no window at all |

"What waits for you" and "Now" show only in an app with a state or jobs.

### Ask from the page

Import these from `nexpatch/agent.html`:

| Macro | What |
|---|---|
| `ask_button(about, label, ...)` | opens the window and sends a message about the item, in a new conversation |
| `add_button(about, subject, picture=None, label=None)` | adds the item to the message being written, so a person can gather several |
| `ask_form(about=None, placeholder=None)` | a text box on the page that starts a conversation |
| `agent_face(agent, size)` | the agent's face |

`ask_button` also takes:

| Argument | What |
|---|---|
| `text` | what the agent is asked (default: `label`) |
| `send=False` | puts the text in the window for the person to finish, with the item as a chip (`subject`, `picture`) |
| `action` | posts `about`, `back` and `text` to the app's own route instead |
| `busy` | the button's text while it sends |

Write `label` as verb and noun: "Ask {agent} for a video from this template".
With `add_button` the agent reads every item: the first in `about`, the others
in `Message.also`. Without JavaScript, `/_kit/agent` is the window as a page.

`with_agent`, `agent_panel` and `agent_bar` are left from an older version.
Remove them; `check` names them (A6).

### Say what an item is

`about` is `"<kind>:<id>"`. The app looks it up:

```python
@platform.agent_about("post")
def post_about(post_id: str) -> platform.About | None:
    post = store.get(UUID(post_id))
    if post is None:
        return None  # the person reads that it is gone
    return platform.About(
        post.title,  # shown to the person and given to the agent
        context=post.brief,  # plain text after the person's words
        href=f"/posts/{post_id}",
    )
```

The kind `job` also names what the app's running jobs work on. Mark the steps
the agent does and give them words, and the window says "Iris writes the script
for *Agent team teaser*":

```python
jobs.Kind("Script", (jobs.Step("write", run=write, agent=True), jobs.Step("fetch", run=fetch)))
WORDS = {"en": {"step_write": "{agent} writes the script"}, ...}
```

### Take files

With `platform.agent_attach(url, accept)`, people can drop, paste or pick a
file. It is posted to the app's own `url` as the body, with the headers
`X-File-Name` and `X-Np-Attach: 1`. The app stores it and answers `{"about",
"title", "picture", "existing"}`, which becomes a chip of the message.

### From Python and in tests

| Call | What |
|---|---|
| `platform.agents()`, `platform.lead_agent()` | the app's agents (`slug`, `name`, `role`, `portrait`, `lead`, `initials`), lead first; `[]` or None without any |
| `platform.agent_now(words=WORDS)` | what the agent does (`working`) and what waits for a person (`waiting`) |
| `platform.agent_thread(about=None)` | old shared questions only; nothing new is added |

A message is the kit's job `agent_ask`. It never appears in `jobs.recent()`,
`jobs.counts()` or the app's state. A person can have three open and can cancel
their own. The prompt names the person and the item, because the run itself
uses the app's account. The routes and tables are in the contract,
[The agent window](../contract/CONTRACT.md#the-agent-window).

In tests with a database, the fixtures `panel_agents` (Iris and Lina) and
`agent_relay` (answers at once) run a question from end to end:

1. `agent_relay.agents["Iris"] = lambda prompt: "..."` sets the answer.
2. `panel.ask(text, who)` asks, and `jobs.Worker().run_one(kit=True)` runs it.
3. `agent_relay.prompts` holds what the agent was asked.
