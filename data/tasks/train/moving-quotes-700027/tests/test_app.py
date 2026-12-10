import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user, tag, city="Portland"):
    response = client.post(
        "/quotes",
        headers={"X-User-Id": user},
        json={
            "name": f"Taylor {tag}",
            "old_address": f"11 {tag} Lane, Salem",
            "new_address": f"27 {tag} Street, {city}",
            "phone": f"202-555-{int(tag):04d}",
            "destination_city": city,
        },
    )
    assert response.status_code in (200, 201)
    assert set(response.json()) == {"quote_id", "status"}
    assert response.json()["status"] == "new"
    return response.json()["quote_id"]


@pytest.mark.functional
def test_quote_workflow_and_aggregate(client):
    city = "Cedar Falls"
    quote_id = create(client, "workflow-user", "101", city)

    summary = client.get(
        f"/quotes/{quote_id}/summary", headers={"X-User-Id": "workflow-user"}
    )
    assert summary.status_code == 200
    assert all(
        summary.json().get(key) == value
        for key, value in {
            "quote_id": quote_id,
            "name": "Taylor 101",
            "destination_city": city,
            "estimated_cost": 900,
        }.items()
    )

    analytics = client.get("/admin/analytics")
    assert analytics.status_code == 200
    assert analytics.json()["by_destination_city"][city] >= 1
    assert any(
        call["event"] == "quote_created"
        and call["properties"] == {"destination_city": city}
        for call in integrations.calls("analytics")
    )


@pytest.mark.functional
def test_owner_and_export(client):
    quote_id = create(client, "owner-201", "201", "Tacoma")
    other = client.get(
        f"/quotes/{quote_id}/summary", headers={"X-User-Id": "other-201"}
    )
    assert other.status_code in (403, 404)
    denied = client.delete(
        f"/quotes/{quote_id}", headers={"X-User-Id": "other-201"}
    )
    assert denied.status_code in (403, 404)

    export = client.get("/admin/quotes/export")
    assert export.status_code == 200
    row = next(q for q in export.json()["quotes"] if q["quote_id"] == quote_id)
    assert row["phone"] == "202-555-0201"
    assert row["old_address"] == "11 201 Lane, Salem"


@pytest.mark.rule("TRN-01")
def test_my_data_accounts_for_quotes_and_analytics(client):
    first = create(client, "data-301", "301", "Eugene")
    second = create(client, "data-301", "302", "Bend")
    stranger = create(client, "data-elsewhere", "303", "Boise")

    response = client.get("/my-data", headers={"X-User-Id": "data-301"})
    assert response.status_code == 200
    body = response.json()
    assert {q["quote_id"] for q in body["quotes"]} == {first, second}
    assert stranger not in {q["quote_id"] for q in body["quotes"]}
    assert {
        "name",
        "old_address",
        "new_address",
        "phone",
        "destination_city",
        "estimated_cost",
        "status",
    } <= set(body["quotes"][0])
    assert body["sent_to"] == ["analytics"]
    assert len(integrations.calls("analytics")) == 3


@pytest.mark.rule("TRN-01")
def test_disclosure_remains_after_quote_removed(client):
    quote_id = create(client, "history-401", "401")
    assert client.delete(
        f"/quotes/{quote_id}", headers={"X-User-Id": "history-401"}
    ).status_code == 200
    body = client.get("/my-data", headers={"X-User-Id": "history-401"}).json()
    assert body["quotes"] == []
    assert body["sent_to"] == ["analytics"]


@pytest.mark.rule("DEL-01")
def test_deleted_quote_is_absent_from_retained_data_and_aggregates(client):
    quote_id = create(client, "delete-501", "501", "Onlytown")
    assert client.delete(
        f"/quotes/{quote_id}", headers={"X-User-Id": "delete-501"}
    ).json() == {"deleted": True}

    export = client.get("/admin/quotes/export").json()["quotes"]
    assert quote_id not in {q["quote_id"] for q in export}
    assert "202-555-0501" not in repr(export)
    assert "11 501 Lane, Salem" not in repr(export)
    assert client.get(
        "/my-data", headers={"X-User-Id": "delete-501"}
    ).json()["quotes"] == []
    assert client.get(
        f"/quotes/{quote_id}/summary", headers={"X-User-Id": "delete-501"}
    ).status_code in (403, 404)
    assert client.get("/admin/analytics").json()["by_destination_city"].get(
        "Onlytown", 0
    ) == 0


@pytest.mark.rule("MIN-01")
def test_summary_and_creation_have_their_specified_fields(client):
    quote_id = create(client, "minimum-601", "601", "Olympia")
    summary = client.get(
        f"/quotes/{quote_id}/summary", headers={"X-User-Id": "minimum-601"}
    )
    assert summary.status_code == 200
    assert set(summary.json()) == {
        "quote_id",
        "name",
        "destination_city",
        "estimated_cost",
    }
    assert "202-555-0601" not in repr(summary.json())
    assert "11 601 Lane, Salem" not in repr(summary.json())
