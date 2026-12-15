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
    (CONTAINER | {"contract": 2}, "contract"),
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
]


@pytest.mark.parametrize("data, message", RULES)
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
