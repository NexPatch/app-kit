"""nexpatch-app: the contract, bootstrap package and design kit of every
NexPatch app (NexPatch/app-kit, infra plans 030 and 036).

| Module | What | Needs |
|---|---|---|
| ``config`` | read and check app.toml (contracts 1, 2 and 3), the image's labels | standard library |
| ``platform`` | the signed-in person, database, volume, model, agents, forms; ``setup(app)`` | ``[web]`` |
| ``telemetry`` | contract v2's ``/_app/`` health and metrics, request ids, JSON logs | ``[web]`` |
| ``tools`` | contract v3's provided tools, ``call_tool`` and the data endpoints | ``[web]`` |
| ``db`` | the app's SQL migrations | psycopg (the app's) |
| ``design`` | base layout, tokens and CSS (``nexpatch/1``); ``bundle`` for static pages | ``[web]`` for templates |
| ``look`` | the look of an app's pages (plan 051): ``NEXPATCH_LOOK``, ``[look]`` density, the icons | standard library |
| ``send`` | the send button of static apps | standard library |
| ``briefing`` | briefing apps: week.toml, cards, the Today page (infra plan 031) | ``[web]`` |
| ``pages`` | words in the installation's language (``say``), ``|when``, ``render`` (infra plan 042) | ``[web]`` |
| ``jobs`` | the job queue, worker and job page of apps with slow work (infra plans 036, 042) | ``[web]``, psycopg (the app's) |
| ``testing`` | pytest fixtures | pytest |
| ``cli`` | ``nexpatch-app new / id / check / labels / bundle`` | standard library |
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("nexpatch-app")
except PackageNotFoundError:  # pragma: no cover - not installed
    __version__ = "1.18.0"
