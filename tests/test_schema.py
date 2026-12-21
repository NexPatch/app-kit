"""contract/app.schema.json is the published contract; config.py implements
it. Both must accept and refuse the same app.toml files."""

import copy
import json
from pathlib import Path

import jsonschema
import pytest

from nexpatch_app import config as appconfig
from tests.test_config import (
    AGENT_V3,
    CONTAINER,
    CONTAINER_V2,
    CONTAINER_V3,
    JOBS_V2,
    LOOK_V3,
    MINIMAL_V3,
    PANEL_V3,
    ROLES_V3,
    RULES,
    SHOWCASE_V3,
    STATIC,
    STATIC_V2,
    STATIC_V3,
    V3_KIT_ONLY,
)

SCHEMA = json.loads(
    (Path(__file__).resolve().parent.parent / "contract" / "app.schema.json").read_text()
)
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)

# Rules the kit adds beyond the schema (a JSON Schema cannot know them).
KIT_ONLY = {"template"}


def test_the_schema_is_valid():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize(
    "data",
    [
        CONTAINER,
        STATIC,
        CONTAINER_V2,
        JOBS_V2,
        STATIC_V2,
        CONTAINER_V3,
        MINIMAL_V3,
        SHOWCASE_V3,
        STATIC_V3,
        AGENT_V3,
        PANEL_V3,
        PANEL_V3 | {"agent": {"panel": True}},
        LOOK_V3,
        ROLES_V3,
    ],
)
def test_both_accept(data):
    assert VALIDATOR.is_valid(data)
    appconfig.parse(copy.deepcopy(data))


@pytest.mark.parametrize("data, message", RULES)
def test_both_refuse(data, message):
    with pytest.raises(appconfig.AppTomlError):
        appconfig.parse(data)
    if message not in KIT_ONLY:
        assert not VALIDATOR.is_valid(data), f"the schema accepts what the kit refuses: {data}"


@pytest.mark.parametrize("data, message", V3_KIT_ONLY)
def test_kit_only_rules_pass_the_schema(data, message):
    """What only the kit can refuse: the schema accepts it, the kit does not."""
    assert VALIDATOR.is_valid(data)
    with pytest.raises(appconfig.AppTomlError, match=message):
        appconfig.parse(data)


def test_the_same_constants():
    props = SCHEMA["properties"]
    assert props["id"]["pattern"] == appconfig.ID_RE.pattern
    assert props["name"]["pattern"] == appconfig.NAME_RE.pattern
    assert set(props["name"]["not"]["enum"]) == appconfig.RESERVED_NAMES
    assert props["owner"]["pattern"] == appconfig.OWNER_RE.pattern
    assert props["kind"]["enum"] == list(appconfig.KINDS)
    assert props["design"]["enum"] == list(appconfig.DESIGNS)
    assert props["contract"]["enum"] == list(appconfig.CONTRACTS)
    assert appconfig.CONTRACT in appconfig.CONTRACTS
    assert props["template"]["enum"] == list(appconfig.TEMPLATES)
    assert props["title"]["maxLength"] == appconfig.TITLE_MAX
    assert props["description"]["maxLength"] == appconfig.DESCRIPTION_MAX
    assert props["health"]["pattern"] == appconfig.HEALTH_RE.pattern
    assert props["needs"]["items"]["enum"] == list(appconfig.NEEDS)
    assert props["audience"]["enum"] == list(appconfig.AUDIENCES)
    assert props["recipient"]["pattern"] == appconfig.RECIPIENT_RE.pattern
    assert props["fields"]["pattern"] == appconfig.FIELDS_RE.pattern
    assert props["tier"]["enum"] == list(appconfig.TIERS)
    assert props["review_by"]["pattern"] == appconfig.DATE_RE.pattern
    tool = props["provides"]["items"]["properties"]
    assert tool["name"]["pattern"] == appconfig.TOOL_NAME_RE.pattern
    assert tool["description"]["maxLength"] == appconfig.TOOL_DESCRIPTION_MAX
    assert props["provides"]["maxItems"] == appconfig.PROVIDES_MAX
    assert props["provides"]["items"]["required"] == list(appconfig.PROVIDES_KEYS)
    data = props["data"]["properties"]
    assert set(data) == set(appconfig.DATA_KEYS)
    assert data["owns"]["maxItems"] == appconfig.OWNS_MAX
    assert data["owns"]["items"]["maxLength"] == appconfig.OWNS_TEXT_MAX
    assert data["reads_from"]["items"]["pattern"] == appconfig.READS_FROM_RE.pattern
    look = props["look"]["properties"]
    assert set(look) == set(appconfig.LOOK_KEYS)
    assert look["artwork"]["pattern"] == appconfig.ARTWORK_KEY_RE.pattern
    assert look["density"]["enum"] == list(appconfig.DENSITIES)
    role = props["role"]["items"]
    assert props["role"]["maxItems"] == appconfig.ROLES_MAX
    assert set(role["properties"]) == set(appconfig.ROLE_KEYS)
    assert role["required"] == list(appconfig.ROLE_REQUIRED)
    assert role["properties"]["id"]["pattern"] == appconfig.ROLE_ID_RE.pattern
    for key, limit in (
        ("title", appconfig.TITLE_MAX),
        ("description", appconfig.DESCRIPTION_MAX),
    ):
        text = role["properties"][key]
        assert text["required"] == list(appconfig.ROLE_LANGUAGES)
        assert {t["maxLength"] for t in text["properties"].values()} == {limit}
    assert set(props) == appconfig.KEYS
    assert SCHEMA["required"] == list(appconfig.COMMON_KEYS)


def test_the_same_template_pairs():
    """kind <-> template and the jobs template's needs, in both."""
    rules = SCHEMA["allOf"]
    pairs = {}
    for rule in rules:
        kind = rule["if"]["properties"].get("kind", {}).get("const")
        template = rule.get("then", {}).get("properties", {}).get("template")
        if kind and template and len(rule["if"]["properties"]) == 1:
            pairs[kind] = tuple(template.get("enum") or [template["const"]])
    assert pairs == appconfig.KIND_TEMPLATES
    (jobs,) = [r for r in rules if r["if"]["properties"].get("template") == {"const": "jobs"}]
    needs = [c["contains"]["const"] for c in jobs["then"]["properties"]["needs"]["allOf"]]
    assert tuple(needs) == appconfig.TEMPLATE_NEEDS["jobs"]
