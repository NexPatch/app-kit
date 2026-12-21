"""The kit's own route for jobs, in every container app with a database
(``platform.setup`` adds it): ``POST /_kit/jobs/<id>/dismiss``, the button
*Dismiss* on a failed job's page (``nexpatch/job.html``).

A dismissed job stays ``failed`` but no longer waits for anyone: it leaves
the agent's "Waits for you" and the app's state (``queue.dismiss``). Errors
are pages for people (``platform.PERSON_PATHS``). Needs the ``web`` extra;
``platform.setup`` imports it only for an app with ``database``.
"""

from uuid import UUID

from fastapi import Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

DISMISS_PATH = "/_kit/jobs/{job_id}/dismiss"


def mount(app) -> None:  # app: fastapi.FastAPI
    """Add ``POST /_kit/jobs/<id>/dismiss``: a signed-in person dismisses a
    failed job; 303 to the job's page. A second click, or one on a job that
    did not fail, changes nothing and goes to the same page (N5). In an app
    with roles the person needs one that names job_cancel (plan 059)."""
    from nexpatch_app import agent, platform, roles
    from nexpatch_app.jobs import queue

    async def dismiss_route(request: Request, job_id: UUID) -> RedirectResponse:
        user = platform.current_user(request)
        if user is None:
            raise platform.PageError(401)
        if roles.refuse_person(user, roles.JOB_ACTIONS, DISMISS_PATH):
            raise platform.PageError(403)
        await platform.read_form(request)  # refuses a post from another site
        if await run_in_threadpool(queue.get, job_id) is None:
            raise platform.PageError(404)
        await run_in_threadpool(queue.dismiss, job_id, user.display)
        return RedirectResponse(agent.job_href(job_id), status_code=303)

    app.add_api_route(DISMISS_PATH, dismiss_route, methods=["POST"], include_in_schema=False)
