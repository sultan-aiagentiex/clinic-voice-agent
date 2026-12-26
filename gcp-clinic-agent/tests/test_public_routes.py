"""What a stranger can open on the deployed service."""
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app

client = TestClient(app)


@pytest.mark.skipif(app.openapi_url is not None, reason="ENABLE_API_DOCS is on in this environment")
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_list_of_routes_is_not_published(path):
    assert client.get(path).status_code == 404


def test_api_docs_are_off_by_default():
    assert Settings.model_fields["ENABLE_API_DOCS"].default is False


def test_health_stays_open():
    assert client.get("/health").status_code == 200
