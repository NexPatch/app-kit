"""Start the app: ``python -m app`` (the image's command).

Listens on all addresses at ``$PORT``, which apphost sets from the image's
label; without it, on the port in app.toml.
"""

import logging
import os
from pathlib import Path

import uvicorn
from nexpatch_app import config as appconfig


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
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
    )


if __name__ == "__main__":
    main()
