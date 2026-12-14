"""contract/app.schema.json is the published contract; config.py implements
it. Both must accept and refuse the same app.toml files."""

import copy
import json
from pathlib import Path

import jsonschema
import pytest

from nexpatch_app import config as appconfig
from tests.test_config import CONTAINER, RULES, STATIC

SCHEMA = json.loads(
    (Path(__file__).resolve().parent.parent / "contract" / "app.schema.json").read_text()
)
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)

# Rules the kit adds beyond the schema (a JSON Schema cannot know them).
KIT_ONLY = {"template"}


def test_the_schema_is_valid():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize("data", [CONTAINER, STATIC])
def test_both_accept(data):
    assert VALIDATOR.is_valid(data)
    appconfig.parse(copy.deepcopy(data))


@pytest.mark.parametrize("data, message", RULES)
def test_both_refuse(data, message):
    with pytest.raises(appconfig.AppTomlError):
        appconfig.parse(data)
    if message not in KIT_ONLY:
        assert not VALIDATOR.is_valid(data), f"the schema accepts what the kit refuses: {data}"


def test_the_same_constants():
    props = SCHEMA["properties"]
    assert props["id"]["pattern"] == appconfig.ID_RE.pattern
    assert props["name"]["pattern"] == appconfig.NAME_RE.pattern
    assert set(props["name"]["not"]["enum"]) == appconfig.RESERVED_NAMES
    assert props["owner"]["pattern"] == appconfig.OWNER_RE.pattern
    assert props["kind"]["enum"] == list(appconfig.KINDS)
    assert props["design"]["enum"] == list(appconfig.DESIGNS)
    assert props["contract"]["const"] == appconfig.CONTRACT
    assert props["title"]["maxLength"] == appconfig.TITLE_MAX
    assert props["description"]["maxLength"] == appconfig.DESCRIPTION_MAX
    assert props["health"]["pattern"] == appconfig.HEALTH_RE.pattern
    assert props["needs"]["items"]["enum"] == list(appconfig.NEEDS)
    assert props["audience"]["enum"] == list(appconfig.AUDIENCES)
    assert props["recipient"]["pattern"] == appconfig.RECIPIENT_RE.pattern
    assert props["fields"]["pattern"] == appconfig.FIELDS_RE.pattern
    assert set(props) == appconfig.KEYS
    assert SCHEMA["required"] == list(appconfig.COMMON_KEYS)
