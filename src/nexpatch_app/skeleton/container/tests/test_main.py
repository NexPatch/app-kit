from pathlib import Path

from fastapi.testclient import TestClient
from nexpatch_app import config as appconfig

from app.main import CONFIG, app

ROOT = Path(__file__).resolve().parent.parent


def test_app_toml_follows_the_contract():
    assert appconfig.load(ROOT / "app.toml") == CONFIG
    assert CONFIG.kind == "container"


def test_healthz(client):
    response = client.get(CONFIG.health)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_well_known(client):
    about = client.get("/.well-known/nexpatch-app").json()
    assert about["id"] == CONFIG.id
    assert about["owner"] == CONFIG.owner
    assert about["contract"] == 1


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


def test_start_up_without_needs():
    with TestClient(app) as started:
        assert started.get(CONFIG.health).status_code == 200
