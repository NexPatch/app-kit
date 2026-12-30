# Agent

An app and an agent work together in two directions: agents outside the app use
its tools and state ([The agent's face](#the-agents-face)), and the app shows
its own agent to the people who use it ([Your app's agent](#your-apps-agent)).

## The agent's face

An app is work an agent can hand off (infra plan 049, D345–D351): it gives
the agents that use it its state, its guide, what each tool does and views of
its results in the chat. All optional in contract 3; details:
[CONTRACT.md, "The agent's face"](../contract/CONTRACT.md#the-agents-face).

```toml
[[provides]]
name = "make_post"
description = "Start a post from a brief; answers at once with the job"
effect = "change"                 # read, change or outside (only outside waits for a person)
job = "post"                      # template jobs: the kind of job it starts
view = "job"                      # the view the chat draws with the answer

[agent]
state = true                      # GET /_app/state and the tool `state`
guide = "agent.md"                # short part (before a line ---): instructions; long part: tool `guide`
window = false                    # plan 057: turns the agent window off (it is on with a database)

[[views]]
name = "job"
layout = "job"                    # card, table, state, job or media; or template = "app/views/x.html"
```

| In the package | What |
|---|---|
| `@platform.state` | `fn()` returns the state (`summary`, `attention`, `counts`; a dict or `platform.State`); the kit adds `updated` and refuses one beyond the limits. A `jobs` app without one answers from its jobs |
| `platform.job_tool(name, description, InModel, prepare=None)` | a provided tool that queues a job of the kind app.toml's `job` names and answers at once with `{"job", "state", "href"}` (`platform.JobStarted`); `prepare(data, call)` makes the job's input |
| `platform.job_page("/posts/{id}")` | the job's page in the app (default `/jobs/{id}`), linked from a job tool's answer and `job_status` |
| `@platform.job_result` | `fn(job)` returns what `job_status` adds to a finished job's `result` (a dict) |

The kit serves `GET /_app/agent` for every contract 3 app, and the reserved
tools `state`, `guide`, `job_status` (for views) and `job_cancel` where they
apply. An app with an agent's face carries two more labels, `agent` and
`views` (build arguments `APP_AGENT`, `APP_VIEWS`). `nexpatch-app check`
checks agent.md (its limits, and that the image gets it) and warns on a
provided tool without `effect`; `check --live` checks `/_app/agent`, the
state and the reserved tools.

### Views: results in the chat

A view is what the chat draws with a tool's result (MCP Apps, as AgenticOS
draws it). Declare it in `[[views]]`, name it on a tool (`view = "posts"`),
and the kit serves `GET /_app/views/<name>`: one self-contained document
(the kit's CSS, the bridge, the words in the installation's language, the
fallback tokens the relay replaces), at most 512 KiB, loading nothing from
elsewhere. The five layouts draw the tool's `structuredContent`:

| Layout | Draws |
|---|---|
| `card` | one record: `title` or `name`, a `state` badge, the other fields |
| `table` | `rows` (or the first list of objects), sortable; a row's `href` opens it in the app |
| `state` | the app's state: `summary`, `counts`, `attention` |
| `job` | a job tool's answer, then `job_status` until it ends; *Cancel* while it runs. The view with layout `job` is named `job` |
| `media` | `media`/`image` (a `data:image/...;base64,` address or `{src, alt, caption}`), `title`, `text` |

Every layout shows `used` (what the result was made from) and `check` (what
the person should check), and ends with "Open in <app>" (from
`APP_BASE_URL`). A field's label is the app's word `field_<key>`. An app's
own view is a template that extends `nexpatch/views/base.html` and sets
`window.NPView = {draw: function (data, kit) {...}}` in its block `draw`;
it sets data only as text. The tool `state` draws a view named `state`.

In tests, `testing.render_view("posts", {"rows": [...]})` returns the
document, its `problems`, a `preview` to open in a browser, and with Node on
PATH what the view drew (`text`, one line per element), the tools it called
and the links it opened; `answers` and `actions` drive it (a job's polling,
a click). `nexpatch-app check` refuses an own view that loads from elsewhere
or does not extend the base; `check --live` fetches each view.

## Your app's agent

Every container app with a database has its agent, as AgenticOS draws its
own assistant: a round launcher at the bottom right with the agent's face
that opens a chat window with a header (*New conversation*, *⋯* with
*Conversations*, *Close*), a welcome with ways to start, each person's own
conversations (D406), answers as they are written with the tool steps as
quiet rows (D407), a question card when the agent asks back, a failure
notice with *Retry*, and a composer. The look, the sizes and the faces are
ported from AgenticOS's frontend (`faces-NOTICE.txt`): the face is the blob
AgenticOS draws from the agent's handle and colour (`nexpatch_app.faces`,
equal to AgenticOS's own SVG, `tests/test_faces.py`), or its uploaded
picture through the relay.

**To have it:** the installation grants the app an agent in site.toml
(`[[apps.app]] agents = ["Iris"]`, lead first); apphost passes it as
`NEXPATCH_AGENTS`. The app needs `database` (its conversations) and, to ask
the agent, `agents` (the relay). Nothing else: no app.toml key, no template,
no worker (the window makes its tables and runs its jobs itself on its first
request; an app with a `jobs.Worker` runs them there).

**What an app may add**, all optional:

```toml
[[agent.start]]             # up to 4 ways to start; then the kit's "What am I looking at?"
label = "start_post"        # a key of the app's WORDS (de and en): the tile
ask = "start_post_ask"      # a key of WORDS: what the agent is asked ({agent}, {page})
icon = "image"              # a Lucide icon of the kit
```

- its own word `agent_lead_line` (the welcome's line on what the agent does)
  and words `tool_<name>` for its tools' steps;
- on an item's page `{% block agent_about %}post:{{ post.id }}{% endblock %}`
  with `@platform.agent_about("post")`, so messages there are about it;
- `{% block agent_note %}` on an item's page: plain text the window shows
  under its header as the agent's note on the item;
- `platform.agent_attach(url, accept)`: people may give the agent files in
  its window (dropped, pasted, the paperclip); each goes to the app's own
  `url` as the body (`X-File-Name`, `X-Np-Attach: 1`), the app keeps it
  where its files live and answers `{"about", "title", "picture",
  "existing"}`: the file becomes a chip of the message.
- `ask_button(about, label)` on the work, which opens the window with the
  message sent; `send=False` puts the words into the window's composer (a
  new conversation about the item) for the person to finish there.

`[agent] window = false` turns it off; `[agent] waits = false` leaves "What
waits for you" out of the window (the app's pages list it; the launcher's
dot stays); `[agent] panel = true` (plan 051's name) changes nothing. "What waits for you" and "Now" show only in an app
with a state or jobs. `nexpatch-app check` warns when agents are granted but
the app has no database.

**Reuse in another app.** The window is the kit's: bump `nexpatch-app` (the
kit-bump lane of plan 045 does it for every app) and grant the agent in
site.toml; the app shows its agent at once, in the same look. Nothing is
copied into the app, so a fix in the kit reaches every app with the next
bump.

Without a script every form posts and `/_kit/agent` is the window as a page
(also the one to open on a phone).

| Part (`nexpatch/agent.html`) | What |
|---|---|
| `ask_button(about, label, text=None, action=None, busy=None, send=True, subject=None, picture=None)` | "Ask on the work": a button that hands the item to the agent: the window opens with the message sent, in a new conversation. `label` is the app's words, verb + noun ("Ask {agent} for a video from this template"); `text` (default the label) is what the agent is asked; `action` posts to the app's own route instead (it gets `about`, `back` and `text`); `send=False` fills the window's message instead, with the item as a chip (`subject`, `picture`) |
| `add_button(about, subject, picture=None, label=None)` | "Add to {agent}": one more chip in the window's message, the conversation goes on; a person gathers several items (a template, a material, a piece) and says what to make of them. The agent reads each, first in `about`, the others with it (`Message.also`) |
| `ask_form(about=None, placeholder=None)` | a box on the page that starts a new conversation about the item |
| `agent_face(agent, size)` | an agent's face, as AgenticOS draws it |
| `with_agent(about=None, waits=True)`, `agent_panel(...)`, `agent_bar(...)` | plan 051's: `with_agent` draws only the work (its `about` goes to the window), the others nothing; `nexpatch-app check` says they can go (A6) |

**The routes**, the tables and how a message runs are in the contract,
[The agent window](../contract/CONTRACT.md#the-agent-window).

**Items.** `about` is `"<kind>:<id>"`; the app says what it is:

```python
@platform.agent_about("post")
def post_about(post_id: str) -> platform.About | None:
    post = store.get(UUID(post_id))
    if post is None:
        return None  # the ask answers "gone"
    return platform.About(
        post.title,  # in the thread and the prompt
        context=post.brief,  # plain text after the person's words
        conversation=post.conversation,  # plan 051's thread only: the window keeps each person's own
        href=f"/posts/{post_id}",
    )
```

The kind `job` also names what the app's running jobs work on. Mark the
steps the agent does, and give them words:

```python
jobs.Kind("Script", (jobs.Step("write", run=write, agent=True), jobs.Step("fetch", run=fetch)))
WORDS = {"en": {"step_write": "{agent} writes the script"}, ...}
```

and the panel says "Iris writes the script for *Agent team teaser*".

**A message** is the kit's job `agent_ask`, run through the relay as the app's
non-person account (D222), so the prompt names the person and the item until
the relay knows the person (D362). The person who asked can cancel it, and has
at most three open at a time. The kit's messages never appear in
`jobs.recent()`, `jobs.counts()` or the app's state.

| In Python | What |
|---|---|
| `platform.agents()`, `platform.lead_agent()` | the agents the app runs (`Agent`: `slug`, `name`, `role`, `portrait`, `lead`, `initials`), lead first; `[]`/None without any |
| `platform.agent_now(words=WORDS)` | `AgentNow`: `agent`, `working` (`Work`: the job, its step, the line in three parts, `href`), `waiting` (`Waiting`: `title`, `why`, `href`, `since`, `state`) |
| `platform.agent_thread(about=None)` | plan 051's shared thread, newest first: questions from before each person had their own conversations; nothing new is added (`Message`, `state`: `pending`, `answered`, `failed`, `cancelled`) |
| `@platform.agent_about(kind)`, `platform.About` | how the app resolves its items |

In tests, the fixtures `panel_agents` (`NEXPATCH_AGENTS` with Iris and Lina)
and `agent_relay` (a `FakeAgents` that answers the questions at once:
`agent_relay.agents["Iris"] = lambda prompt: "..."`, `agent_relay.prompts`)
run a question end to end: `panel.ask(...)`, then
`jobs.Worker().run_one(kit=True)`.
