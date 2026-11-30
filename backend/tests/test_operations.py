from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

from app.core import operations
from app.conversation import query_worker
from app.ingestion.extraction import ExtractionSettings
from test_business import business


def test_owner_settings_version_auth_audit_and_dispatch_fence(business):
    request, client, engine = business
    initial = request("GET", "/settings").json()
    assert "api_key" not in initial["configuration"]
    assert initial["storage"]["total_bytes"] > 0
    assert client.patch("/api/settings", json={"monthly_budget": "0"}).status_code == 403
    version = initial["version"]
    request("PATCH", "/settings", {"api_key": "secret"}, version=version, status=422)
    request("PATCH", "/settings", {"mode": "vision_only", "privacy": "text_only"}, version=version, status=422)
    request("PATCH", "/settings", {"monthly_budget": "2.50"}, version=version)
    request("PATCH", "/settings", {"monthly_budget": "1"}, version=version, status=412)
    config = request("GET", "/settings").json()
    assert config["configuration"]["monthly_budget"] == "2.50"
    with engine.connect() as connection:
        updated = operations.current(connection)
        settings, _ = operations.effective(ExtractionSettings(), updated["configuration"], updated["version"])
        assert settings.monthly_budget == Decimal("2.50")
        assert connection.exec_driver_sql("""
            SELECT count(*) FROM audit_events WHERE entity_type='app_settings' AND after_data->>'version'=%s
        """, (str(config["version"]),)).scalar_one() == 1
    stale = replace(settings, input_price=Decimal(1), output_price=Decimal(1), configuration_version=version)
    assert query_worker.reservation(engine, stale, {"id": uuid4()}, "fixture") is None
    original = initial["configuration"]["monthly_budget"]
    request("PATCH", "/settings", {"monthly_budget": original}, version=config["version"])
