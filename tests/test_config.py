import pytest

from nexpatch_app import config as appconfig

CONTAINER = {
    "contract": 1,
    "id": "app_7kq2m9x4tc",
    "name": "angebote",
    "kind": "container",
    "owner": "fabian",
    "title": "Angebote",
    "description": "Track offers",
    "design": "nexpatch/1",
    "port": 8000,
    "health": "/healthz",
    "needs": ["model", "database"],
}
# Contract 2 (infra plan 036): a template, no health key for containers.
CONTAINER_V2 = {k: v for k, v in CONTAINER.items() if k != "health"} | {
    "contract": 2,
    "template": "web",
}
JOBS_V2 = CONTAINER_V2 | {"template": "jobs", "needs": ["volume", "database", "model"]}
STATIC = {
    "contract": 1,
    "id": "app_3m8x2k9pqr",
    "name": "rueckruf",
    "kind": "static",
    "owner": "phil",
    "title": "Rückruf",
    "description": "Ask for a call back",
    "design": "nexpatch/1",
    "audience": "public",
    "recipient": "mail:vertrieb@nexpatch.ai",
    "fields": "fields.json",
}

STATIC_V2 = STATIC | {"contract": 2, "template": "page"}

# Contract 3 (infra plan 037): tier, review_by, [[provides]], [data].
DATA = {"personal": False, "owns": [], "reads_from": []}
CONTAINER_V3 = CONTAINER_V2 | {
    "contract": 3,
    "tier": "internal",
    "review_by": "2027-06-01",
    "provides": [{"name": "list_offers", "description": "Open offers"}],
    "data": {
        "personal": True,
        "owns": ["offers"],
        "reads_from": ["nexana:customers", "keycloak:people", "drive", "app:crm"],
    },
}
SHOWCASE_V3 = CONTAINER_V3 | {"tier": "showcase"}
MINIMAL_V3 = CONTAINER_V2 | {"contract": 3, "review_by": "2027-06-01", "data": {"personal": False}}
STATIC_V3 = STATIC_V2 | {"contract": 3, "review_by": "2027-06-01", "data": DATA}
# Plan 049: a jobs app with an agent's face.
AGENT_V3 = JOBS_V2 | {
    "contract": 3,
    "tier": "internal",
    "review_by": "2027-06-01",
    "data": {"personal": False, "owns": ["posts"]},
    "provides": [
        {
            "name": "make_post",
            "description": "Start a post from a brief",
            "effect": "change",
            "job": "post",
            "view": "job",
        },
        {"name": "list_posts", "description": "Posts", "effect": "read", "view": "posts"},
        {"name": "send_post", "description": "Send a post", "effect": "outside"},
    ],
    "agent": {"state": True, "guide": "agent.md"},
    "views": [{"name": "job", "layout": "job"}, {"name": "posts", "layout": "table"}],
}
# Plan 051: the agent in the app's pages.
PANEL_V3 = AGENT_V3 | {
    "needs": ["volume", "database", "agents"],
    "agent": {"state": True, "guide": "agent.md", "panel": True},
}

# Plan 051: the look.
LOOK_V3 = CONTAINER_V3 | {"look": {"artwork": "flock", "density": "compact"}}


def role(role_id, **more):
    text = {"de": role_id, "en": role_id}
    return {"id": role_id, "title": text, "description": text} | more


# Plan 059: the app's roles.
ROLES_V3 = AGENT_V3 | {
    "role": [
        {
            "id": "reader",
            "title": {"de": "Liest", "en": "Reads"},
            "description": {"de": "Sieht Beiträge", "en": "Sees posts"},
            "tools": ["list_posts"],
        },
        {
            "id": "maker",
            "title": {"de": "Macht Beiträge", "en": "Makes posts"},
            "description": {"de": "Erstellt Beiträge", "en": "Creates posts"},
            "includes": ["reader"],
            "tools": ["make_post", "job_cancel"],
        },
        {
            "id": "approver",
            "title": {"de": "Gibt frei", "en": "Approves"},
            "description": {"de": "Gibt Beiträge frei", "en": "Approves posts"},
            "includes": ["maker"],
            "tools": ["send_post"],
            "people_only": True,
        },
    ]
}
# An app with roles and no tools of its own, to break one rule at a time.
PLAIN_ROLES = CONTAINER_V3 | {"provides": []}


def test_labels():
    cfg = appconfig.parse(CONTAINER)
    assert cfg.labels() == {
        "ai.nexpatch.app.name": "angebote",
        "ai.nexpatch.app.port": "8000",
        "ai.nexpatch.app.health": "/healthz",
        "ai.nexpatch.app.needs": "database,model",
        "ai.nexpatch.app.contract": "1",
        "ai.nexpatch.app.id": "app_7kq2m9x4tc",
        "ai.nexpatch.app.owner": "fabian",
        "ai.nexpatch.app.kind": "container",
        "ai.nexpatch.app.design": "nexpatch/1",
    }
    assert cfg.build_args()["APP_NEEDS"] == "database,model"
    assert cfg.build_args()["APP_ID"] == "app_7kq2m9x4tc"
    assert set(cfg.build_args()) == {"APP_" + k.upper() for k in appconfig.LABEL_KEYS}


def test_container_defaults():
    data = {k: v for k, v in CONTAINER.items() if k not in ("port", "health", "needs")}
    cfg = appconfig.parse(data)
    assert (cfg.port, cfg.health, cfg.needs) == (8000, "/healthz", ())
    assert cfg.labels()["ai.nexpatch.app.needs"] == ""


def test_static():
    cfg = appconfig.parse(STATIC)
    assert (cfg.audience, cfg.recipient, cfg.fields) == (
        "public",
        STATIC["recipient"],
        "fields.json",
    )
    with pytest.raises(appconfig.AppTomlError, match="only container"):
        cfg.labels()


@pytest.mark.parametrize(
    "recipient", ["mail:a.b@nexpatch.ai", "matrix:#vertrieb-pipeline", "nexana:Vertrieb 2027"]
)
def test_recipients(recipient):
    assert appconfig.parse(STATIC | {"recipient": recipient}).recipient == recipient


def test_new_ids_are_valid_and_differ():
    ids = {appconfig.new_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(appconfig.ID_RE.match(i) for i in ids)


def _without(data, key):
    return {k: v for k, v in data.items() if k != key}


# (app.toml, what the error says): every rule, also checked against the schema.
RULES = [
    (_without(CONTAINER, "contract"), "contract is missing"),
    (CONTAINER | {"contract": 4}, "contract"),
    (CONTAINER | {"contract": 0}, "contract"),
    (CONTAINER | {"template": "web"}, "contract 2"),
    (STATIC | {"template": "page"}, "contract 2"),
    (_without(CONTAINER_V2, "template"), "one of"),
    (CONTAINER_V2 | {"template": "lambda"}, "one of"),
    (CONTAINER_V2 | {"template": "page"}, "not for kind"),
    (STATIC_V2 | {"template": "web"}, "not for kind"),
    (STATIC_V2 | {"template": "jobs"}, "not for kind"),
    (_without(STATIC_V2, "template"), "one of"),
    (CONTAINER_V2 | {"health": "/healthz"}, "fixed endpoints"),
    (CONTAINER_V2 | {"health": "/_app/health/ready"}, "fixed endpoints"),
    (JOBS_V2 | {"needs": ["database"]}, "volume"),
    (JOBS_V2 | {"needs": ["volume"]}, "database"),
    (_without(JOBS_V2, "needs"), "needs"),
    (CONTAINER | {"contract": True}, "contract"),
    (CONTAINER | {"id": "app_7KQ2M9X4TC"}, "id"),
    (CONTAINER | {"id": "app_7kq2m9x4tl"}, "id"),
    (CONTAINER | {"id": "app_7kq2m9x4t"}, "id"),
    (_without(CONTAINER, "id"), "id"),
    (CONTAINER | {"name": "Hello"}, "lowercase"),
    (CONTAINER | {"name": "a" * 31}, "lowercase"),
    (CONTAINER | {"name": "preview"}, "reserved"),
    (CONTAINER | {"name": "admin"}, "reserved"),
    (CONTAINER | {"id": appconfig.TEMPLATE_ID}, "template"),
    (CONTAINER | {"kind": "lambda"}, "kind"),
    (CONTAINER | {"owner": "Fabian"}, "owner"),
    (CONTAINER | {"owner": "f"}, "owner"),
    (_without(CONTAINER, "owner"), "owner"),
    (CONTAINER | {"title": ""}, "title"),
    (CONTAINER | {"title": "a\nb"}, "one line"),
    (CONTAINER | {"title": "x" * 61}, "title"),
    (_without(CONTAINER, "description"), "description"),
    (CONTAINER | {"design": "nexpatch/2"}, "design"),
    (CONTAINER | {"port": 80}, "1024"),
    (CONTAINER | {"port": "8000"}, "1024"),
    (CONTAINER | {"health": "healthz"}, "path"),
    (CONTAINER | {"needs": ["redis"]}, "only"),
    (CONTAINER | {"needs": "database"}, "list"),
    (CONTAINER | {"needs": ["model", "model"]}, "once"),
    (CONTAINER | {"public": ["/i/"]}, "unknown"),
    (CONTAINER | {"audience": "members"}, "static"),
    (STATIC | {"port": 8000}, "container"),
    (_without(STATIC, "audience"), "audience"),
    (STATIC | {"audience": "staff"}, "audience"),
    (STATIC | {"recipient": "slack:#x"}, "recipient"),
    (STATIC | {"recipient": "mail:nobody"}, "recipient"),
    (_without(STATIC, "fields"), "fields"),
    (STATIC | {"fields": "/etc/x.json"}, "fields"),
    (STATIC | {"fields": "../x.json"}, "fields"),
    (STATIC | {"fields": "fields.yaml"}, "fields"),
    # contract 3
    (CONTAINER_V2 | {"tier": "internal"}, "contract 3"),
    (CONTAINER_V2 | {"review_by": "2027-06-01"}, "contract 3"),
    (CONTAINER_V2 | {"data": DATA}, "contract 3"),
    (CONTAINER_V2 | {"provides": []}, "contract 3"),
    (STATIC_V2 | {"data": DATA}, "contract 3"),
    (_without(CONTAINER_V3, "review_by"), "review_by is missing"),
    (_without(CONTAINER_V3, "template"), "one of"),
    (_without(CONTAINER_V3, "data"), r"\[data\] is missing"),
    (_without(STATIC_V3, "data"), r"\[data\] is missing"),
    (CONTAINER_V3 | {"health": "/healthz"}, "fixed endpoints"),
    (CONTAINER_V3 | {"tier": "public"}, "tier"),
    (CONTAINER_V3 | {"review_by": "1.6.2027"}, "YYYY-MM-DD"),
    (CONTAINER_V3 | {"review_by": 20270601}, "YYYY-MM-DD"),
    (STATIC_V3 | {"provides": [{"name": "x_y", "description": "d"}]}, "container"),
    (CONTAINER_V3 | {"provides": {"name": "x_y", "description": "d"}}, "provides"),
    (CONTAINER_V3 | {"provides": [{"name": "List", "description": "d"}]}, "name"),
    (CONTAINER_V3 | {"provides": [{"name": "x", "description": "d"}]}, "name"),
    (CONTAINER_V3 | {"provides": [{"name": "list-offers", "description": "d"}]}, "name"),
    (CONTAINER_V3 | {"provides": [{"name": "list_offers"}]}, "description"),
    (CONTAINER_V3 | {"provides": [{"name": "list_offers", "description": ""}]}, "description"),
    (CONTAINER_V3 | {"provides": [{"name": "a_b", "description": "x" * 201}]}, "description"),
    (
        CONTAINER_V3 | {"provides": [{"name": "a_b", "description": "d", "input": {}}]},
        "unknown keys",
    ),
    (
        CONTAINER_V3 | {"provides": [{"name": f"tool_{i}", "description": "d"} for i in range(21)]},
        "at most 20",
    ),
    (CONTAINER_V3 | {"data": DATA | {"shared": True}}, "unknown keys"),
    (CONTAINER_V3 | {"data": {"owns": []}}, "personal"),
    (CONTAINER_V3 | {"data": DATA | {"personal": "no"}}, "personal"),
    (CONTAINER_V3 | {"data": DATA | {"owns": "offers"}}, "owns"),
    (CONTAINER_V3 | {"data": DATA | {"owns": [f"o{i}" for i in range(11)]}}, "owns"),
    (CONTAINER_V3 | {"data": DATA | {"owns": [""]}}, "owns"),
    (CONTAINER_V3 | {"data": DATA | {"owns": ["a", "a"]}}, "once"),
    (CONTAINER_V3 | {"data": DATA | {"reads_from": ["sap:customers"]}}, "reads_from"),
    (CONTAINER_V3 | {"data": DATA | {"reads_from": ["keycloak:groups"]}}, "reads_from"),
    (CONTAINER_V3 | {"data": DATA | {"reads_from": ["drive", "drive"]}}, "once"),
    (CONTAINER_V3 | {"data": "none"}, "table"),
    (SHOWCASE_V3 | {"data": DATA}, "showcase"),
    (SHOWCASE_V3 | {"data": {"personal": False}}, "showcase"),
]

# Rules only the kit can check (the schema has no calendar and no "unique by name").
RULES += [
    (AGENT_V3 | {"provides": [{"name": "state", "description": "x"}]}, "the kit's own tool"),
    (
        AGENT_V3 | {"provides": [{"name": "go_on", "description": "x", "effect": "write"}]},
        "effect",
    ),
    (
        CONTAINER_V3 | {"provides": [{"name": "go_on", "description": "x", "job": "post"}]},
        "job is for template",
    ),
    (AGENT_V3 | {"views": [{"name": "job", "layout": "job", "template": "v.html"}]}, "exactly one"),
    (AGENT_V3 | {"views": [{"name": "job"}]}, "exactly one"),
    (AGENT_V3 | {"views": [{"name": "job", "layout": "poster"}]}, "layout"),
    (AGENT_V3 | {"views": [{"name": "Job", "layout": "job"}]}, "views: name"),
    (
        AGENT_V3 | {"provides": [], "views": [{"name": "follow", "layout": "job"}]},
        'is named "job"',
    ),
    (AGENT_V3 | {"views": [{"name": "job", "template": "../x.html"}]}, "template"),
    (AGENT_V3 | {"agent": {}}, "say what agents get"),
    (AGENT_V3 | {"agent": {"state": False}}, "say what agents get"),
    (AGENT_V3 | {"agent": {"state": True, "tools": True}}, "unknown keys"),
    (AGENT_V3 | {"agent": {"panel": "yes"}}, "agent.panel"),
    (AGENT_V3 | {"agent": {"panel": False}}, "say what agents get"),
    (AGENT_V3 | {"agent": {"guide": "/etc/agent.md"}}, "agent.guide"),
    (STATIC_V3 | {"agent": {"state": True}}, "only for kind"),
    (STATIC_V3 | {"views": [{"name": "job", "layout": "job"}]}, "only for kind"),
    (CONTAINER_V2 | {"agent": {"state": True}}, "contract 3's keys"),
    (LOOK_V3 | {"look": {}}, "say what the app looks like"),
    (LOOK_V3 | {"look": "flock"}, "a table"),
    (LOOK_V3 | {"look": {"artwork": "Flock"}}, "look.artwork"),
    (LOOK_V3 | {"look": {"artwork": "bioai/flock"}}, "look.artwork"),
    (LOOK_V3 | {"look": {"density": "tight"}}, "look.density"),
    (LOOK_V3 | {"look": {"artwork": "flock", "colour": "accent"}}, "unknown keys"),
    (STATIC_V3 | {"look": {"artwork": "flock"}}, "only for kind"),
    (CONTAINER_V2 | {"look": {"artwork": "flock"}}, "contract 3's keys"),
    (PLAIN_ROLES | {"role": "maker"}, "tables"),
    (PLAIN_ROLES | {"role": [role(f"r{i}") for i in range(7)]}, "at most 6 roles"),
    (PLAIN_ROLES | {"role": [role("maker", groups=["staff"])]}, "unknown keys"),
    (PLAIN_ROLES | {"role": [role("Maker")]}, "role: id"),
    (PLAIN_ROLES | {"role": [role("m")]}, "role: id"),
    (PLAIN_ROLES | {"role": [role("m" * 33)]}, "role: id"),
    (PLAIN_ROLES | {"role": [role("maker", title="Maker")]}, "title"),
    (PLAIN_ROLES | {"role": [role("maker", title={"en": "Maker"})]}, "title"),
    (PLAIN_ROLES | {"role": [role("maker", title={"de": "a", "en": "x" * 61})]}, "1 to 60"),
    (PLAIN_ROLES | {"role": [role("maker", description={"de": "a\nb", "en": "a"})]}, "one line"),
    (PLAIN_ROLES | {"role": [role("maker", description={"de": "x" * 201, "en": "a"})]}, "200"),
    (PLAIN_ROLES | {"role": [role("maker", includes="reader")]}, "a list of names"),
    (PLAIN_ROLES | {"role": [role("maker", tools=["job_cancel"] * 2)]}, "each one once"),
    (PLAIN_ROLES | {"role": [role("maker", people_only="yes")]}, "true or false"),
    (STATIC_V3 | {"role": [role("maker")]}, "only for kind"),
    (CONTAINER_V2 | {"role": [role("maker")]}, "contract 3's keys"),
    (ROLES_V3 | {"agent": {"role": "Maker"}}, "agent.role"),
    (ROLES_V3 | {"agent": {"role": 1}}, "agent.role"),
]

V3_KIT_ONLY = [
    (CONTAINER_V3 | {"review_by": "2027-02-30"}, "calendar"),
    (
        CONTAINER_V3
        | {
            "provides": [
                {"name": "list_offers", "description": "a"},
                {"name": "list_offers", "description": "b"},
            ]
        },
        "more than once",
    ),
    (
        AGENT_V3 | {"provides": [{"name": "make_post", "description": "d", "view": "nothing"}]},
        r"not in \[\[views\]\]",
    ),
    (
        AGENT_V3 | {"views": [{"name": "job", "layout": "job"}, {"name": "job", "layout": "card"}]},
        "more than once",
    ),
    (PLAIN_ROLES | {"role": [role("maker"), role("maker")]}, "more than once"),
    (PLAIN_ROLES | {"role": [role("maker", includes=["reader"])]}, "not roles of this app"),
    (PLAIN_ROLES | {"role": [role("maker", tools=["make_post"])]}, "neither in"),
    (PLAIN_ROLES | {"role": [role("maker", tools=["state"])]}, "open to every role"),
    (PLAIN_ROLES | {"role": [role("maker", includes=["maker"])]}, "maker -> maker"),
    (
        PLAIN_ROLES
        | {
            "role": [
                role("aa", includes=["bb"]),
                role("bb", includes=["cc"]),
                role("cc", includes=["aa"]),
            ]
        },
        "aa -> bb -> cc -> aa",
    ),
    (
        PLAIN_ROLES | {"role": [role("lead", includes=["boss"]), role("boss", people_only=True)]},
        "people_only = true here too",
    ),
    (ROLES_V3 | {"agent": {"role": "editor"}}, "not a"),
    (AGENT_V3 | {"agent": {"role": "maker"}}, "not a"),
    (CONTAINER_V3 | {"role": [role("maker")]}, r"named by no \[\[role\]\]"),
]


@pytest.mark.parametrize("data, message", RULES + V3_KIT_ONLY)
def test_rules(data, message):
    with pytest.raises(appconfig.AppTomlError, match=message):
        appconfig.parse(data)


def test_template_may_keep_its_id():
    data = CONTAINER | {"id": appconfig.TEMPLATE_ID, "name": "template"}
    assert appconfig.parse(data).id == appconfig.TEMPLATE_ID


def test_check_build_args():
    cfg = appconfig.parse(CONTAINER)
    assert appconfig.check_build_args(cfg, cfg.build_args()) == []
    wrong = cfg.build_args() | {"APP_OWNER": "someone"}
    assert appconfig.check_build_args(cfg, wrong) == ["APP_OWNER='someone', app.toml says 'fabian'"]


def _write(tmp_path, text):
    (tmp_path / "app.toml").write_text(text)
    return tmp_path / "app.toml"


def test_load_errors(tmp_path):
    with pytest.raises(appconfig.AppTomlError, match="missing"):
        appconfig.load(tmp_path / "app.toml")
    with pytest.raises(appconfig.AppTomlError, match="not valid TOML"):
        appconfig.load(_write(tmp_path, "name = "))


def test_module_command_line(tmp_path, monkeypatch, capsys):
    cfg = appconfig.parse(CONTAINER)
    _write(tmp_path, "\n".join(f"{k} = {_toml(v)}" for k, v in CONTAINER.items()))
    monkeypatch.chdir(tmp_path)
    assert appconfig.main([]) == 0
    assert "ai.nexpatch.app.id=app_7kq2m9x4tc" in capsys.readouterr().out
    assert appconfig.main(["--docker-args"]) == 0
    assert "--build-arg APP_OWNER=fabian" in capsys.readouterr().out
    for key, value in cfg.build_args().items():
        monkeypatch.setenv(key, value)
    assert appconfig.main(["--check"]) == 0
    monkeypatch.setenv("APP_ID", "app_0000000000")
    assert appconfig.main(["--check"]) == 1
    assert "APP_ID" in capsys.readouterr().err
    assert appconfig.main(["--nonsense"]) == 2


def _toml(value):
    if isinstance(value, str):
        return f'"{value}"'
    if isinstance(value, list):
        return "[" + ", ".join(f'"{v}"' for v in value) + "]"
    return str(value)


def test_agents_is_a_need_in_a_fixed_order():
    cfg = appconfig.parse(CONTAINER | {"needs": ["agents", "database"]})
    assert cfg.needs == ("database", "agents")
    assert cfg.labels()["ai.nexpatch.app.needs"] == "database,agents"


# --- contract 2 ----------------------------------------------------------------


def test_contract_2_labels_and_build_args():
    cfg = appconfig.parse(CONTAINER_V2)
    assert (cfg.contract, cfg.template, cfg.health) == (2, "web", "/_app/health/ready")
    labels = cfg.labels()
    assert labels["ai.nexpatch.app.contract"] == "2"
    assert labels["ai.nexpatch.app.template"] == "web"
    assert labels["ai.nexpatch.app.health"] == "/_app/health/ready"
    assert list(labels)[-1] == "ai.nexpatch.app.template"
    assert cfg.build_args()["APP_TEMPLATE"] == "web"
    assert set(cfg.build_args()) == {"APP_" + k.upper() for k in appconfig.LABEL_KEYS_V2}


def test_contract_1_has_no_template_label():
    cfg = appconfig.parse(CONTAINER)
    assert cfg.template == ""
    assert "ai.nexpatch.app.template" not in cfg.labels()
    assert "APP_TEMPLATE" not in cfg.build_args()


def test_jobs_and_static_v2():
    jobs = appconfig.parse(JOBS_V2)
    assert jobs.template == "jobs" and jobs.needs == ("database", "volume", "model")
    static = appconfig.parse(STATIC_V2)
    assert (static.kind, static.template, static.contract) == ("static", "page", 2)


def test_check_build_args_needs_app_template():
    """A contract 2 image built by a Dockerfile without ARG APP_TEMPLATE is refused."""
    cfg = appconfig.parse(CONTAINER_V2)
    env = {k: v for k, v in cfg.build_args().items() if k != "APP_TEMPLATE"}
    assert appconfig.check_build_args(cfg, env) == ["APP_TEMPLATE='', app.toml says 'web'"]
    assert appconfig.check_build_args(cfg, cfg.build_args()) == []


def test_module_command_line_v2(tmp_path, monkeypatch, capsys):
    _write(tmp_path, "\n".join(f"{k} = {_toml(v)}" for k, v in CONTAINER_V2.items()))
    monkeypatch.chdir(tmp_path)
    assert appconfig.main(["--docker-args"]) == 0
    out = capsys.readouterr().out
    assert "--build-arg APP_TEMPLATE=web" in out
    assert "--build-arg APP_HEALTH=/_app/health/ready" in out
    for key, value in appconfig.parse(CONTAINER_V2).build_args().items():
        monkeypatch.setenv(key, value)
    assert appconfig.main(["--check"]) == 0
    monkeypatch.setenv("APP_TEMPLATE", "jobs")
    assert appconfig.main(["--check"]) == 1


def test_contract_3():
    cfg = appconfig.parse(CONTAINER_V3)
    assert (cfg.contract, cfg.tier, cfg.review_by) == (3, "internal", "2027-06-01")
    assert cfg.provides == (appconfig.Provided("list_offers", "Open offers"),)
    assert cfg.tool_names == ("list_offers",)
    assert cfg.personal is True
    assert cfg.data.owns == ("offers",)
    assert cfg.data.reads_from == ("nexana:customers", "keycloak:people", "drive", "app:crm")
    labels = cfg.labels()
    assert labels["ai.nexpatch.app.contract"] == "3"
    assert labels["ai.nexpatch.app.tier"] == "internal"
    assert labels["ai.nexpatch.app.review_by"] == "2027-06-01"
    assert labels["ai.nexpatch.app.personal"] == "true"
    assert labels["ai.nexpatch.app.provides"] == "list_offers"
    assert set(cfg.build_args()) == {"APP_" + k.upper() for k in appconfig.LABEL_KEYS_V3}


def test_contract_3_defaults():
    cfg = appconfig.parse(MINIMAL_V3)
    assert (cfg.tier, cfg.provides, cfg.personal) == ("internal", (), False)
    assert cfg.data == appconfig.DataRules(False, (), ())
    assert cfg.labels()["ai.nexpatch.app.personal"] == "false"
    assert cfg.labels()["ai.nexpatch.app.provides"] == ""
    static = appconfig.parse(STATIC_V3)
    assert (static.tier, static.review_by, static.personal) == ("internal", "2027-06-01", False)


def test_contract_2_labels_are_unchanged():
    assert set(appconfig.parse(CONTAINER_V2).labels()) == {
        appconfig.LABEL_PREFIX + k for k in appconfig.LABEL_KEYS_V2
    }


def test_showcase_with_owns():
    assert appconfig.parse(SHOWCASE_V3).tier == "showcase"


def test_review_by_written_as_a_toml_date(tmp_path):
    import datetime as dt

    data = CONTAINER_V3 | {"review_by": dt.date(2027, 6, 1)}
    with pytest.raises(appconfig.AppTomlError, match="in quotes"):
        appconfig.parse(data)
