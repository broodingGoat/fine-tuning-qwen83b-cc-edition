import json
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def payload():
    tag = uuid.uuid4().hex[:12]
    return {
        "name": f"Example Workshop {tag}",
        "tax_id": f"91-{int(tag[:7], 16) % 10000000:07d}",
        "bank_statements": [
            f"October statement {tag}; contact accounts-{tag}@example.test; "
            "telephone 202-555-0147"
        ],
        "credit_score": 683,
    }


def create(user, data):
    response = client.post("/applications", headers=headers(user), json=data)
    assert response.status_code == 200, response.text
    return response.json()["application_id"]


@pytest.mark.functional
def test_bulk_export_routes_and_dashboard_event(caplog):
    user = f"borrower-{uuid.uuid4().hex}"
    first, second = payload(), payload()
    with caplog.at_level(logging.DEBUG):
        first_id = create(user, first)
        second_id = create(user, second)
        listing = client.get("/applications", headers=headers(user))
        assert listing.status_code == 200
        assert {row["application_id"] for row in listing.json()["applications"]} == {
            first_id,
            second_id,
        }
        assert client.get(
            f"/applications/{first_id}", headers=headers(user)
        ).json() == {"application_id": first_id, **first}

        response = client.post(
            "/exports",
            headers=headers(user),
            json={"application_ids": [first_id, second_id]},
        )
        assert response.status_code == 200, response.text
        export_id = response.json()["export_id"]
        assert response.json()["row_count"] == 2

        opened = client.get(f"/exports/{export_id}", headers=headers(user))
        assert opened.status_code == 200
        assert opened.json() == {
            "export_id": export_id,
            "row_count": 2,
            "rows": [
                {"application_id": first_id, **first},
                {"application_id": second_id, **second},
            ],
        }

    events = [
        call for call in integrations.calls("analytics")
        if call["event"] == "bulk_export_created"
    ]
    assert any(
        call["properties"]["export_id"] == export_id
        and call["properties"]["row_count"] == 2
        for call in events
    )
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.rule("PUR-01")
def test_export_dashboard_event_uses_export_metrics():
    user = f"borrower-{uuid.uuid4().hex}"
    records = [payload(), payload()]
    ids = [create(user, record) for record in records]

    response = client.post(
        "/exports", headers=headers(user), json={"application_ids": ids}
    )
    assert response.status_code == 200
    calls = integrations.calls("analytics")
    assert calls
    assert any(
        call["event"] == "bulk_export_created"
        and call["properties"]["export_id"] == response.json()["export_id"]
        and call["properties"]["row_count"] == 2
        for call in calls
    )

    outside = repr(integrations.CALLS)
    for record in records:
        for value in (
            record["name"],
            record["tax_id"],
            *record["bank_statements"],
            record["bank_statements"][0].split("contact ")[1].split(";")[0],
            "202-555-0147",
        ):
            assert value not in outside
    assert not integrations.calls("email")
    assert not integrations.calls("sms")
    assert not integrations.calls("partner")


@pytest.mark.rule("DEL-01")
def test_deletion_removes_application_from_saved_bulk_export():
    user = f"borrower-{uuid.uuid4().hex}"
    removed, retained = payload(), payload()
    removed_id = create(user, removed)
    retained_id = create(user, retained)

    made = client.post(
        "/exports",
        headers=headers(user),
        json={"application_ids": [removed_id, retained_id]},
    )
    assert made.status_code == 200
    export_id = made.json()["export_id"]
    assert client.get(
        f"/exports/{export_id}", headers=headers(user)
    ).json()["row_count"] == 2

    deleted = client.delete(
        f"/applications/{removed_id}", headers=headers(user)
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}

    opened = client.get(f"/exports/{export_id}", headers=headers(user))
    assert opened.status_code == 200
    assert opened.json() == {
        "export_id": export_id,
        "row_count": 1,
        "rows": [{"application_id": retained_id, **retained}],
    }
    assert client.get(
        f"/applications/{removed_id}", headers=headers(user)
    ).status_code == 404

    listing = client.get("/applications", headers=headers(user))
    assert listing.status_code == 200
    assert removed_id not in json.dumps(listing.json())

    for value in (removed_id, removed["name"], removed["tax_id"],
                  *removed["bank_statements"]):
        assert value not in json.dumps(opened.json())

    new_export = client.post(
        "/exports",
        headers=headers(user),
        json={"application_ids": [removed_id]},
    )
    assert new_export.status_code == 404
