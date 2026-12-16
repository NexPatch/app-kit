"""Start the app: ``python -m app`` (the image's command).

Listens on all addresses at ``$PORT``, which apphost sets from the image's
label; without it, on the port in app.toml.
"""

import os
from pathlib import Path

import uvicorn
from nexpatch_app import config as appconfig


def main() -> None:
    app_toml = Path(__file__).resolve().parent.parent / "app.toml"
    port = int(os.environ.get("PORT") or appconfig.load(app_toml).port)
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",  # noqa: S104 - the container's own network only
        port=port,
        # Only Traefik reaches the app (its network is internal), so the
        # scheme and client address it forwards are trusted.
        proxy_headers=True,
        forwarded_allow_ips="*",
        # platform.setup logs JSON lines (with the request id); uvicorn keeps them.
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
