# Apps people love: the UX standard of every NexPatch app

Every hosted app follows these rules, next to the contract
([CONTRACT.md](CONTRACT.md)) and the style kit (D213). They come from infra
plan 042 (D284–D292): an audit of every app and research in primary sources,
on top of the four UI skills in NexPatch/skills (`ux-heuristics`,
`microinteractions`, `design-everyday-things`, `refactoring-ui`). The goal:
every app **feels natural**, **gives feedback** and is **simple and lean**.

**How each rule is held.** *Kit*: the kit's building blocks do it when you use
them ([docs/pages.md](../docs/pages.md#words-time-parts-and-errors)). *Check*: `nexpatch-app check`
reports it as `warning: UX <rule>`. *Firm* checks become errors for a
contract-3 app with the kit release of plan 042 step 9, planned for
2027-02-01. *Review*: a person, from the pull request checklist (D292).

## Natural

| Rule | How | Source |
|---|---|---|
| **N1** One job per app: the README says it in one sentence; every page serves it. Cut scope, not quality | Review | [Shape Up](https://basecamp.com/shapeup/1.2-chapter-03) |
| **N2** One purpose per page: one `<h1>`; a `<title>` of its own that matches the link that led there | Kit (`<title>` and the layouts' `<h1>` from `[[pages]]`), review | [GOV.UK question pages](https://design-system.service.gov.uk/patterns/question-pages/) |
| **N3** Same parts and words everywhere: the shell, the side bar from `[[pages]]`, the kit's classes and parts; no colour name, shadow of its own (the kit's `var(--kit-sheet)` is the one depth, D400), inline style or script, or load from elsewhere; no top bar or document of its own, also in a React front end | Kit, check (firm) | [GOV.UK design principles](https://www.gov.uk/guidance/government-design-principles) |
| **N4** The person's language: every word from `say` (the app's `WORDS` in `de` and `en`, chosen by `NEXPATCH_LANGUAGE`); German says "Sie"; buttons say verb + noun ("Beitrag starten"), never OK, Ja, Nein, Absenden or Submit | Kit, check (firm: de and en keys; advice: words in the page, "du", `{% block lang %}`) | code guidelines; [GOV.UK button](https://design-system.service.gov.uk/components/button/) |
| **N5** Back and reload are safe: every POST answers 303; doing a finished action again shows a message and changes nothing | Review, tests | [NN/g user control](https://www.nngroup.com/articles/user-control-and-freedom/) |
| **N6** Never ask twice: what the platform or an earlier step knows is filled in; a choice of three or more has a default or a marked recommendation | Review | [WCAG 3.3.7](https://www.w3.org/WAI/WCAG22/Understanding/redundant-entry.html), [Hick](https://lawsofux.com/hicks-law/), [Tesler](https://lawsofux.com/teslers-law/) |
| **N7** Easy to hit and reach: targets at least 24 px, primary actions 44 px; every `<img>` has `alt`; nothing only on hover; everything by keyboard | Kit (CSS), check (firm: alt), review | [WCAG 2.5.8](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html), [Fitts](https://lawsofux.com/fittss-law/) |
| **N8** Times in the company's time and the language's format (`\|when`, `\|day`), never raw UTC | Kit, check (firm: `strftime` in a page) | |

## Feedback

| Rule | How | Source |
|---|---|---|
| **F1** Every click answers within 0.1 s: a POST form has `data-np-busy`, its button shows the busy word and takes no second click; pages answer within 400 ms | Kit (`/_kit/forms.js`), check (firm) | [NN/g response times](https://www.nngroup.com/articles/response-times-3-important-limits/), [Doherty](https://lawsofux.com/doherty-threshold/) |
| **F2** Waiting feedback by length: under 1 s nothing; 1–10 s a busy word; over 10 s its own page with named steps ("Schritt 2 von 4"), an honest time range and *Abbrechen* where the work can stop; never a spinner without words | Kit (job page), review | [NN/g progress indicators](https://www.nngroup.com/articles/progress-indicators/) |
| **F3** Agent and job states always in words with their tokens (guide rule 6): working moves, **needs you never moves** and is listed first; a page reloads only while work runs, not more often than every 5 s | Kit (`state_badge`), check (firm: a printed state code; advice: reload) | Saffer, *Microinteractions* |
| **F4** Errors: a summary at the top and the message at the field, saying what, why and how to fix; the input stays; never JSON, a stack text or a vanishing toast for a person; `role="alert"` | Kit (`error_summary`, `field`, error pages, `PageError`), review | [GOV.UK error summary](https://design-system.service.gov.uk/components/error-summary/), [WCAG 4.1.3](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html) |
| **F5** Every finished action ends on a page that says what happened and what happens next | Review | [GOV.UK confirmation pages](https://design-system.service.gov.uk/patterns/confirmation-pages/) |
| **F6** Every list has an empty state that says why and offers the first action | Kit (`empty`), review | [NN/g empty states](https://www.nngroup.com/articles/empty-state-interface-design/) |
| **F7** A session outlasts the longest job plus its review | Review (installation) | [WCAG 2.2.1](https://www.w3.org/WAI/WCAG22/Understanding/timing-adjustable.html) |

## Lean

| Rule | How | Source |
|---|---|---|
| **L1** One accent action per view (guide rule 5); the rest `.secondary` or links | Check (advice) | [GOV.UK button](https://design-system.service.gov.uk/components/button/) |
| **L2** Half the words: no welcome text, no instruction that repeats a label; hints only where a label cannot say it | Review | Krug, *Don't Make Me Think* |
| **L3** Rare things behind `<details>` with a clear summary, at most two levels, never nested | Review | [NN/g progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/) |
| **L4** No dialog for routine work; confirm only what leaves our systems or deletes, with buttons that name the outcome; undo inside the app | Review | [NN/g confirmation dialogs](https://www.nngroup.com/articles/confirmation-dialog/) |
| **L5** One navigation: the shell and the side bar from `[[pages]]`; no breadcrumbs or home cards that repeat it | Kit, check (firm: a top bar of its own in a front end; S1–S7), review | |
| **L6** Calm: interrupt only for needs-you, done and failed; no decorative motion; every animation has a `prefers-reduced-motion` rule | Check (firm) | [Calm Technology](https://calmtech.com/) |
| **L7** A form step has at most five fields (our own limit); optional fields are marked, not required ones | Check (advice) | |

## Structure

From infra plan 045 (D311, D312, D316): every app has the same frame and
anatomy, held by the kit rather than by review. All are firm: warnings
now, errors for a contract-3 app from 2027-02-01, with the rules above.

| Rule | How |
|---|---|
| **S1** The app declares its pages in app.toml `[[pages]]` (path, words, layout) | Check |
| **S2** Every route that draws a page is declared, and every declared path has a route | Check (reads the app's routes without running it) |
| **S3** A page's words and the side bar's groups are in `WORDS`, `de` and `en` | Check |
| **S4** A page's template extends the layout it declares (`nexpatch/layouts/<layout>.html`, directly or through another page) | Check |
| **S5** No frame of its own: no `<header>` or `<footer>` in a page or front end, no side bar of its own, no `app_nav` in code | Check, kit (`front_end`) |
| **S6** No page inside a page: no `<iframe>`, `<frame>`, `<object>` or `<embed>` of one of our pages (a relative path, `/_brand/…`); link to it, it opens as its own page. A picture, PDF or video file is fine | Check (a literal `src`/`data`; remote sources are N3's) |
| **S7** The frame keeps its width: an app's CSS never sizes the shell's containers (`main`, `.np-with-side`, `.np-layout`, `.np-wrap`, `.np-bar`, `.np-foot`, `.np-side`: `width`, `max-width`, `min-width`, `grid-template-columns`), nor adds a class to `<main>` (`main_more`, `main_class`) to do so; it sizes what is inside `.np-page`. The frame's width is the kit's (`--np-frame`, plan 051) or the installation's, the same in every app. Print styles are fine | Check |

From infra plan 051 (D366, D368, D370), with the same strictness: the
layouts `gallery` and `workspace`, and the agent in the app.

| Rule | How |
|---|---|
| **S8** A page on a layout fills what the layout is for: a `gallery` page its block `cards` (one `<li>` per card), a `workspace` page its block `work` (a job's page extends the kit's `nexpatch/job.html`, itself a workspace whose work is the job); a `workspace` has a panel: the agent window (an app with a database, plan 057) or its own block `panel`. Without one it is a `detail` | Check (the page and the pages it extends) |
| **S9** Retired by plan 057: the agent window needs no state ("waits for you" shows only where there is one) | – |
| **S10** `[look] artwork` is one of the installation's `[[brand.artwork]]` (its `key`, else its file's name without folder and extension, as `/_brand/brand.json` lists it); else the picture band shows the glow | Check (`check --live`; a note when no brand is served, as in a local run) |

The page pictures of a pull request (app.yml, check run `pages`, report only) name a page that uses less than half the frame's width on a 1920 px screen (D370): a wide screen should not look empty. A `form` keeps its width; an empty state is not measured.

## The look

From infra plan 051 (D365): the style guide's parts are the kit's, so every
app has them at once and no app styles itself (D213). The calm rules above
stay: colour and pictures only where they carry meaning (L6).

| Part | How |
|---|---|
| Glass over the glow at the guide's strength; the guide's hairline on cards | Kit (`app.css`, `look.css`) |
| The section header: the H2 on the left, its sentence on the right, stacked on phones | Kit (`section_head`) |
| A picture band on the overview: the installation's artwork, dimmed, with its credit line (D242); the glow without one | Kit (`picture_band`, `[look] artwork`), review (one band, on the overview) |
| Lucide line icons in the guide's square tile; no other icon set, no emoji as icons | Kit (`icon_tile`, `icon`), review |
| The hex motif behind empty states and the band, never behind text | Kit (`look.css`) |
| Agent states in their colours wherever an agent or a job shows (F3) | Kit (`state_badge`, `data-np-state`) |
| Media first: a gallery's cards are posters; a video previews without sound only while hovered or focused, never with reduced motion (L6, N7) | Kit (`poster`, `/_kit/look.js`) |
| Tables of many rows in `compact` density | Kit (`[look] density`), review |

## Agents in the app

From Microsoft's Guidelines for Human-AI Interaction (Amershi et al. 2019,
[HAX](https://www.microsoft.com/en-us/haxtoolkit/library/)) and Google PAIR's
[People + AI Guidebook](https://pair.withgoogle.com/).

| Rule | How |
|---|---|
| **A1** Before the start: one sentence on what the agent does and does not do, and how long it usually takes (G1, G2) | Review |
| **A2** Next to the result: what it used, and what the person should check (G11) | Review |
| **A3** Correction is cheap: ask for changes, start again, or do it by hand; a failure is never a dead end (G9) | Kit (job page retry), review |
| **A4** What leaves our systems waits for a person; the approval names the action, the target and the effect (D49, D162, D266; [WCAG 3.3.4](https://www.w3.org/WAI/WCAG22/Understanding/error-prevention-legal-financial-data.html)) | Kit (`decision`), review |
| **A5** Uncertainty in words with an action ("bitte prüfen"), never a percentage (G10) | Review |
| **A6** The agent is present where the work is (plan 051, D368; plan 057): AgenticOS's launcher and window on every page of an app with a database, with AgenticOS's faces; what waits for you first; talking to it never interrupts the page (the window stays open, closes with × or Escape); each person's conversation is their own and says so; a failure offers *Retry*; the start tiles are the app's words (de and en) | Kit (`nexpatch/agent.html`, by default), check (`with_agent` and its kin can go; the tiles' words exist; agents without a database) |

## Turned down

A hard five-field limit (it stays advice), "never disable a button" (we
disable only for the moment of sending, with the busy word), A/B tests and
analytics (D57: too few people per app, no tracker).
