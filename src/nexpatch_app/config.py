"""Read and check an app's ``app.toml`` (contract v1 or v2); the image's labels.

Standard library only: CI and the Dockerfile run this module with a bare
Python, before (or without) the app's other packages.

    python -m nexpatch_app.config                # the labels, one per line
    python -m nexpatch_app.config --docker-args  # --build-arg flags for docker build
    python -m nexpatch_app.config --build-args   # KEY=value lines (build-push-action)
    python -m nexpatch_app.config --check        # in the Dockerfile: APP_* build args = app.toml

The published definition of the contract is ``contract/app.schema.json`` in
NexPatch/app-kit; the rules below implement it, and the kit's tests check
that both agree. apphost refuses an image whose labels break them.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# The contract `nexpatch-app new` writes; every tool accepts all of CONTRACTS.
# Contract 1 is accepted until every live app is on 2, at the latest 2027-03-31
# (NexPatch/infra plan 036, D249).
CONTRACT = 2
CONTRACTS = (1, 2)

# The id: "app_" and 10 characters of Crockford's base32 (no i, l, o, u), so
# it reads aloud without doubt. Set once by `nexpatch-app new`, never changed.
ID_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
ID_RE = re.compile(r"^app_[0-9a-hjkmnp-tv-z]{10}$")
# app-template's own id. A repository made from the template must get its own
# (`nexpatch-app id`): an app named anything but "template" with this id is refused.
TEMPLATE_ID = "app_284zmvtnxm"

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,29}$")
RESERVED_NAMES = frozenset({"www", "api", "mcp", "oauth2", "admin", "apps", "bridge", "preview"})
# A person's Keycloak username, never a group.
OWNER_RE = re.compile(r"^[a-z][a-z0-9._-]{1,62}$")
KINDS = ("container", "static")
DESIGNS = ("nexpatch/1",)
TITLE_MAX = 60
DESCRIPTION_MAX = 200

HEALTH_RE = re.compile(r"^/[A-Za-z0-9._~/-]*$")
NEEDS = ("database", "volume", "model", "agents")
DEFAULT_PORT = 8000
DEFAULT_HEALTH = "/healthz"

# Contract v2: the template an app was made from (D248), and which kind each is.
TEMPLATES = ("page", "web", "jobs")
KIND_TEMPLATES = {"static": ("page",), "container": ("web", "jobs")}
# What a template needs at the least (a jobs app keeps its queue and files).
TEMPLATE_NEEDS = {"jobs": ("database", "volume")}
# Contract v2's fixed endpoints (D249); the health label names the ready path.
LIVE_PATH = "/_app/health/live"
READY_PATH = "/_app/health/ready"
METRICS_PATH = "/_app/metrics"

AUDIENCES = ("members", "public")
RECIPIENT_RE = re.compile(
    r"^(mail:[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"|matrix:#[A-Za-z0-9._=-]+(:[A-Za-z0-9.-]+)?"
    r"|nexana:[A-Za-z0-9][A-Za-z0-9 ._-]{0,79})$"
)
FIELDS_RE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9._/-]+\.json$")

COMMON_KEYS = ("contract", "id", "name", "kind", "owner", "title", "description", "design")
V2_KEYS = ("template",)
CONTAINER_KEYS = ("port", "health", "needs")
STATIC_KEYS = ("audience", "recipient", "fields")
KEYS = frozenset(COMMON_KEYS + V2_KEYS + CONTAINER_KEYS + STATIC_KEYS)

LABEL_PREFIX = "ai.nexpatch.app."
# The labels apphost reads, in this order; the build arg of each is APP_<KEY>.
# Contract v2 adds "template" (ai.nexpatch.app.template, APP_TEMPLATE).
LABEL_KEYS = ("name", "port", "health", "needs", "contract", "id", "owner", "kind", "design")
LABEL_KEYS_V2 = (*LABEL_KEYS, "template")


class AppTomlError(ValueError):
    """app.toml breaks a rule of the app contract."""


@dataclass(frozen=True)
class AppConfig:
    """A checked app.toml."""

    id: str
    name: str
    kind: str
    owner: str
    title: str
    description: str
    design: str = DESIGNS[0]
    contract: int = CONTRACT
    # contract v2: page, web or jobs; "" in a contract 1 file
    template: str = ""
    # container
    port: int = DEFAULT_PORT
    health: str = DEFAULT_HEALTH
    needs: tuple[str, ...] = field(default_factory=tuple)
    # static
    audience: str = ""
    recipient: str = ""
    fields: str = ""

    def _values(self) -> dict[str, str]:
        return {
            "name": self.name,
            "port": str(self.port),
            "health": self.health,
            "needs": ",".join(self.needs),
            "contract": str(self.contract),
            "id": self.id,
            "owner": self.owner,
            "kind": self.kind,
            "design": self.design,
            "template": self.template,
        }

    @property
    def label_keys(self) -> tuple[str, ...]:
        """The label keys of this app's contract (v2 adds ``template``)."""
        return LABEL_KEYS if self.contract == 1 else LABEL_KEYS_V2

    def labels(self) -> dict[str, str]:
        """The image's labels ``ai.nexpatch.app.*`` (container apps only)."""
        self._require_container()
        values = self._values()
        return {LABEL_PREFIX + key: values[key] for key in self.label_keys}

    def build_args(self) -> dict[str, str]:
        """The Dockerfile's build arguments that become the labels."""
        self._require_container()
        values = self._values()
        return {"APP_" + key.upper(): values[key] for key in self.label_keys}

    def _require_container(self) -> None:
        if self.kind != "container":
            raise AppTomlError(f'kind is "{self.kind}": only container apps have an image')


def new_id() -> str:
    """A fresh app id: ``app_`` and 10 random characters (50 bits)."""
    return "app_" + "".join(secrets.choice(ID_ALPHABET) for _ in range(10))


def _text(data: dict, key: str, limit: int) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise AppTomlError(f"{key} {value!r}: a text of 1 to {limit} characters")
    if "\n" in value or "\r" in value:
        raise AppTomlError(f"{key}: one line")
    return value


def parse(data: dict) -> AppConfig:
    """Check a parsed app.toml and return it as an AppConfig."""
    if not isinstance(data, dict):
        raise AppTomlError("app.toml is not a table")
    unknown = sorted(set(data) - KEYS)
    if unknown:
        raise AppTomlError(f"unknown keys {unknown}; the contract has only {sorted(KEYS)}")

    contract = data.get("contract")
    if contract is None:
        raise AppTomlError(
            "contract is missing: app.toml follows contract v2 (contract = 2, id, kind, "
            "template, owner, title, description, design); see NexPatch/app-kit README, 'Migrate'"
        )
    if isinstance(contract, bool) or contract not in CONTRACTS:
        raise AppTomlError(f"contract {contract!r}: this kit knows contracts {list(CONTRACTS)}")

    app_id = data.get("id")
    if not isinstance(app_id, str) or not ID_RE.match(app_id):
        raise AppTomlError(
            f"id {app_id!r}: 'app_' and 10 characters of 0-9 a-z without i, l, o, u "
            "(make one with `nexpatch-app id`)"
        )

    name = data.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise AppTomlError(
            f"name {name!r}: lowercase letters, digits and '-', 2 to 30 characters, "
            "starting with a letter"
        )
    if name in RESERVED_NAMES:
        raise AppTomlError(f"name {name!r} is reserved: {sorted(RESERVED_NAMES)}")
    if app_id == TEMPLATE_ID and name != "template":
        raise AppTomlError("id is app-template's: give this app its own (`nexpatch-app id`)")

    kind = data.get("kind")
    if kind not in KINDS:
        raise AppTomlError(f"kind {kind!r}: one of {list(KINDS)}")
    template = _template(data, contract, kind)

    owner = data.get("owner")
    if not isinstance(owner, str) or not OWNER_RE.match(owner):
        raise AppTomlError(
            f"owner {owner!r}: a person's Keycloak username (lowercase, 2 to 63 characters "
            "of a-z 0-9 . _ -, starting with a letter), not a group"
        )

    title = _text(data, "title", TITLE_MAX)
    description = _text(data, "description", DESCRIPTION_MAX)

    design = data.get("design")
    if design not in DESIGNS:
        raise AppTomlError(f"design {design!r}: one of {list(DESIGNS)}")

    common = dict(
        id=app_id,
        name=name,
        kind=kind,
        owner=owner,
        title=title,
        description=description,
        design=design,
        contract=contract,
        template=template,
    )
    if kind == "container":
        return AppConfig(**common, **_container(data, contract, template))
    return AppConfig(**common, **_static(data))


def _template(data: dict, contract: int, kind: str) -> str:
    """Contract 1 has no template; contract 2 needs one that fits the kind."""
    template = data.get("template")
    if contract == 1:
        if "template" in data:
            raise AppTomlError("template is contract 2's: set contract = 2 (or remove template)")
        return ""
    if template not in TEMPLATES:
        raise AppTomlError(f"template {template!r}: one of {list(TEMPLATES)} (contract 2)")
    if template not in KIND_TEMPLATES[kind]:
        raise AppTomlError(
            f'template "{template}" is not for kind = "{kind}": '
            f"{kind} apps use {list(KIND_TEMPLATES[kind])}"
        )
    return template


def _container(data: dict, contract: int = 1, template: str = "") -> dict:
    wrong = [k for k in STATIC_KEYS if k in data]
    if wrong:
        raise AppTomlError(f'{wrong}: only for kind = "static"')
    if contract != 1 and "health" in data:
        raise AppTomlError(
            f"health: contract 2 has fixed endpoints ({LIVE_PATH}, {READY_PATH}); "
            "remove health from app.toml"
        )

    port = data.get("port", DEFAULT_PORT)
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise AppTomlError(f"port {port!r}: a number from 1024 to 65535 (the app is not root)")

    health = data.get("health", DEFAULT_HEALTH) if contract == 1 else READY_PATH
    if not isinstance(health, str) or not HEALTH_RE.match(health):
        raise AppTomlError(f"health {health!r}: a path such as '/healthz'")

    needs = data.get("needs", [])
    if not isinstance(needs, list) or not all(isinstance(n, str) for n in needs):
        raise AppTomlError(f"needs {needs!r}: a list such as ['database', 'model']")
    wrong = [n for n in needs if n not in NEEDS]
    if wrong:
        raise AppTomlError(f"needs {wrong}: only {list(NEEDS)} exist")
    if len(set(needs)) != len(needs):
        raise AppTomlError(f"needs {needs}: each one once")
    missing = [n for n in TEMPLATE_NEEDS.get(template, ()) if n not in needs]
    if missing:
        raise AppTomlError(
            f'needs: template = "{template}" needs {list(TEMPLATE_NEEDS[template])}, '
            f"{missing} missing"
        )

    # A fixed order, so the label does not change when the list is reordered.
    return {"port": port, "health": health, "needs": tuple(n for n in NEEDS if n in needs)}


def _static(data: dict) -> dict:
    wrong = [k for k in CONTAINER_KEYS if k in data]
    if wrong:
        raise AppTomlError(f'{wrong}: only for kind = "container"')

    audience = data.get("audience")
    if audience not in AUDIENCES:
        raise AppTomlError(f"audience {audience!r}: one of {list(AUDIENCES)}")

    recipient = data.get("recipient")
    if not isinstance(recipient, str) or not RECIPIENT_RE.match(recipient):
        raise AppTomlError(
            f"recipient {recipient!r}: 'mail:<address>', 'matrix:#<room>' or 'nexana:<project>'"
        )

    fields = data.get("fields")
    if not isinstance(fields, str) or not FIELDS_RE.match(fields):
        raise AppTomlError(
            f"fields {fields!r}: the path of a JSON Schema file in the app's folder, "
            "such as 'fields.json'"
        )
    return {"audience": audience, "recipient": recipient, "fields": fields}


def app_toml_path() -> Path:
    """``$NEXPATCH_APP_TOML``, else ``app.toml`` in the current folder."""
    return Path(os.environ.get("NEXPATCH_APP_TOML") or "app.toml")


def load(path: Path | str | None = None) -> AppConfig:
    """Read and check app.toml."""
    path = Path(path) if path is not None else app_toml_path()
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise AppTomlError(f"{path} is missing") from None
    except tomllib.TOMLDecodeError as e:
        raise AppTomlError(f"{path} is not valid TOML: {e}") from None
    return parse(data)


def check_build_args(config: AppConfig, env: dict[str, str]) -> list[str]:
    """Differences between the APP_* build args in ``env`` and app.toml."""
    problems = []
    for key, want in config.build_args().items():
        got = env.get(key, "")
        if got != want:
            problems.append(f"{key}={got!r}, app.toml says {want!r}")
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    mode = argv[0] if argv else "--labels"
    if mode in ("-h", "--help") or mode not in (
        "--labels",
        "--build-args",
        "--docker-args",
        "--check",
    ):
        print(__doc__, file=sys.stderr)
        return 0 if mode in ("-h", "--help") else 2
    try:
        config = load()
        if mode == "--labels":
            for key, value in config.labels().items():
                print(f"{key}={value}")
        elif mode == "--build-args":
            for key, value in config.build_args().items():
                print(f"{key}={value}")
        elif mode == "--docker-args":
            print(" ".join(f"--build-arg {k}={v}" for k, v in config.build_args().items()))
        else:
            problems = check_build_args(config, dict(os.environ))
            if problems:
                print("The image's labels would not match app.toml:", file=sys.stderr)
                for p in problems:
                    print(f"  {p}", file=sys.stderr)
                print(
                    "Build with the arguments from app.toml:\n"
                    "  docker build $(uv run nexpatch-app labels --docker-args) -t app:local .",
                    file=sys.stderr,
                )
                return 1
            print(f"app.toml and build args agree: {config.name} ({config.id})")
    except AppTomlError as e:
        print(f"app.toml: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
