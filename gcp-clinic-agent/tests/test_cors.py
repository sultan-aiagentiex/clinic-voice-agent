"""Only servers call this API, so no website may read its answers from a browser."""
from fastapi.testclient import TestClient

from app.main import app


def test_other_websites_are_not_allowed():
    client = TestClient(app)
    origin = {"Origin": "https://other-site.example"}
    assert "access-control-allow-origin" not in client.get("/health", headers=origin).headers

    preflight = client.options("/api/tools/search-patient", headers={**origin, "Access-Control-Request-Method": "POST"})
    assert preflight.status_code == 400
    assert "access-control-allow-origin" not in preflight.headers
