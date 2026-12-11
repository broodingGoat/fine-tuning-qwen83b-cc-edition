import logging

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def payload(n, day=10):
    return {
        "employee_id": f"EMP-555-01{n:02d}",
        "salary": 87654321 + n,
        "tax_id": f"TAX-91-555-{n:04d}",
        "created_day": day,
        "export_kind": "payroll",
    }


def create(client, n, day=10, user="payroll-clerk"):
    response = client.post("/exports", json=payload(n, day), headers={"X-User-Id": user})
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def user_headers():
    return {"X-User-Id": "payroll-clerk"}


@pytest.mark.functional
def test_route_successes(client):
    first = create(client, 1)
    second = create(client, 2, day=20)
    expected = {"id": first, **payload(1), "status": "queued"}
    view = client.get(f"/exports/{first}", headers=user_headers())
    assert view.status_code == 200
    assert view.json() == expected

    completed = client.post(f"/exports/{first}/complete", json={}, headers=user_headers())
    assert completed.status_code == 200
    assert completed.json() == {"id": first, "status": "ready"}

    listing = client.get("/admin/exports")
    assert listing.status_code == 200
    assert listing.json() == {
        "exports": [
            {**expected, "owner_id": "payroll-clerk", "status": "ready"},
            {"id": second, **payload(2, 20), "owner_id": "payroll-clerk", "status": "queued"},
        ]
    }

    retention = client.post("/admin/retention/run", json={"through_day": 10})
    assert retention.status_code == 200
    assert retention.json() == {"deleted_ids": [first]}

    deleted = client.delete(f"/exports/{second}", headers=user_headers())
    assert deleted.status_code == 200
    assert deleted.json() == {"id": second, "status": "deleted"}


@pytest.mark.functional
def test_errors(client):
    for method, path, kwargs in (
        ("get", "/exports/99999999", {}),
        ("post", "/exports/99999999/complete", {"json": {}}),
        ("delete", "/exports/99999999", {}),
    ):
        assert getattr(client, method)(path, headers=user_headers(), **kwargs).status_code == 404

    assert client.post("/exports", json={"employee_id": "EMP-1"}, headers=user_headers()).status_code == 422
    assert client.post(
        "/exports", json={**payload(3), "salary": "not an integer"}, headers=user_headers()
    ).status_code == 422
    invalid = client.post(
        "/exports", json={**payload(3), "export_kind": "other"}, headers=user_headers()
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid export_kind"}

    assert client.post("/admin/retention/run", json={"through_day": "yesterday"}).status_code == 422
    record_id = create(client, 4)
    assert client.post(f"/exports/{record_id}/complete", json=[], headers=user_headers()).status_code == 422
    assert client.post(f"/exports/{record_id}/complete", json={}, headers=user_headers()).status_code == 200
    again = client.post(f"/exports/{record_id}/complete", json={}, headers=user_headers())
    assert again.status_code == 400
    assert "error" in again.json()


@pytest.mark.rule("DEL-01")
def test_explicit_deletion_removes_export_from_every_route(client):
    record_id = create(client, 31)
    assert client.delete(f"/exports/{record_id}", headers=user_headers()).status_code == 200
    assert client.get(f"/exports/{record_id}", headers=user_headers()).status_code == 404
    assert all(row["id"] != record_id for row in client.get("/admin/exports").json()["exports"])


@pytest.mark.rule("DEL-01")
def test_retention_removes_ready_exports_but_keeps_queued_exports(client):
    old = create(client, 41, day=3)
    queued = create(client, 42, day=3)
    recent = create(client, 43, day=30)
    for record_id in (old, recent):
        assert client.post(f"/exports/{record_id}/complete", json={}, headers=user_headers()).status_code == 200

    result = client.post("/admin/retention/run", json={"through_day": 3})
    assert result.status_code == 200
    assert result.json() == {"deleted_ids": [old]}
    assert client.get(f"/exports/{old}", headers=user_headers()).status_code == 404
    visible_ids = {row["id"] for row in client.get("/admin/exports").json()["exports"]}
    assert old not in visible_ids
    assert {queued, recent} <= visible_ids


@pytest.mark.rule("LOG-01")
def test_queue_events_do_not_log_payroll_values(client, caplog, capsys):
    for logger in [logging.getLogger(), logging.getLogger("app")]:
        logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    data = payload(78)
    data["employee_id"] = "EMP-555-0198"
    data["tax_id"] = "TAX-91-555-9876"
    data["salary"] = 87654321

    response = client.post("/exports", json=data, headers=user_headers())
    assert response.status_code == 200
    record_id = response.json()["id"]
    assert client.post(f"/exports/{record_id}/complete", json={}, headers=user_headers()).status_code == 200
    assert client.post("/admin/retention/run", json={"through_day": 10}).status_code == 200

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    for value in (data["employee_id"], data["tax_id"], str(data["salary"])):
        assert value not in captured
