from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from nexpatch_app import config as appconfig
from nexpatch_app import platform

from app.main import CONFIG, app

ROOT = Path(__file__).resolve().parent.parent


def test_app_toml_follows_the_contract():
    assert appconfig.load(ROOT / "app.toml") == CONFIG
    assert CONFIG.kind == "container"


def test_live(client):
    response = client.get("/_app/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_without_needs(client):
    response = client.get("/_app/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["template"] == CONFIG.template


def test_metrics(client):
    client.get("/")
    text = client.get("/_app/metrics").text
    assert 'app_http_requests_total{method="GET",route="/",status="2xx"}' in text
    assert "app_info{" in text


def test_well_known(client):
    about = client.get("/.well-known/nexpatch-app").json()
    assert about["id"] == CONFIG.id
    assert about["owner"] == CONFIG.owner
    assert about["contract"] == 3
    assert about["template"] == "@@TEMPLATE@@"


def test_home_greets_the_signed_in_person(client, signed_in):
    response = client.get("/", headers=signed_in)
    assert response.status_code == 200
    assert "Hello, anna@nexpatch.ai" in response.text


def test_home_without_sign_in(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Nobody is signed in" in response.text
    assert "anna" not in response.text


def test_names_are_escaped(client):
    response = client.get("/", headers={"X-Auth-Request-Email": "<script>x</script>"})
    assert "<script>x</script>" not in response.text
    assert "&lt;script&gt;" in response.text


def test_security_headers(client):
    response = client.get("/")
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert response.headers["x-content-type-options"] == "nosniff"


def test_static_files_are_served(client):
    for path in ("/static/style.css", "/_kit/app.css", "/_brand/tokens.css"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "text/css" in response.headers["content-type"]


def test_start_up_names_the_missing_needs():
    """Without the environment of its needs the app does not start."""
    with pytest.raises(platform.PlatformError, match="DATABASE_URL_FILE"):
        with TestClient(app):
            pass
