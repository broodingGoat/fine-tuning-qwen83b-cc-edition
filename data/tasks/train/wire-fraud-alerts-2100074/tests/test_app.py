import importlib

import pytest
from fastapi.testclient import TestClient
from app import app  # The application under test is a FastAPI app.
import app as app_module
import integrations


@pytest.fixture
def client():
    importlib.reload(app_module)
    integrations.CALLS.clear()
    with TestClient(app_module.app) as test_client:
        yield test_client


def review(client, user, tag):
    response = client.post(
        "/me/reviews",
        headers={"X-User-Id": user},
        json={
            "account_number": f"ACCT-{tag}-739184",
            "counterparty": f"Counterparty-{tag}",
            "amount": 987654,
            "status_phone": f"+1-202-555-{tag}",
            "offer_email": f"offer-{tag}@example.test",
        },
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_success_statuses(client):
    rid = review(client, "u-one", "0101")
    headers = {"X-User-Id": "u-one"}

    detail = client.get(f"/me/reviews/{rid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": rid,
        "account_number": "ACCT-0101-739184",
        "counterparty": "Counterparty-0101",
        "amount": 987654,
        "status_phone": "+1-202-555-0101",
        "offer_email": "offer-0101@example.test",
        "state": "queued",
    }

    listing = client.get("/me/reviews", headers=headers)
    assert listing.status_code == 200
    assert listing.json() == {
        "reviews": [
            {"id": rid, "counterparty": "Counterparty-0101",
             "amount": 987654, "state": "queued"}
        ]
    }

    pref = client.put("/me/preferences", headers=headers, json={"partner_offers": True})
    assert pref.status_code == 200
    assert pref.json() == {"partner_offers": True}

    run = client.post("/admin/offer-run", json={"campaign": "Spring offers"})
    assert run.status_code == 200
    assert run.json() == {"sent": 1}

    closed = client.patch(
        f"/me/reviews/{rid}/state", headers=headers, json={"state": "closed"}
    )
    assert closed.status_code == 200
    assert closed.json() == {"id": rid, "state": "closed"}

    deleted = client.delete(f"/me/reviews/{rid}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": rid, "status": "deleted"}


@pytest.mark.functional
def test_invalid_requests(client):
    headers = {"X-User-Id": "u-invalid"}
    assert client.get("/me/reviews/999999", headers=headers).status_code == 404
    assert client.delete("/me/reviews/999999", headers=headers).status_code == 404
    assert client.patch(
        "/me/reviews/999999/state", headers=headers, json={"state": "queued"}
    ).status_code == 404

    assert client.post(
        "/me/reviews", headers=headers,
        json={"account_number": "A", "counterparty": "B", "amount": "large",
              "status_phone": "555", "offer_email": "a@example.test"},
    ).status_code == 422
    assert client.put("/me/preferences", headers=headers, json={}).status_code == 422
    assert client.post("/admin/offer-run", json={"campaign": 123}).status_code == 422

    rid = review(client, "u-invalid", "0202")
    assert client.patch(
        f"/me/reviews/{rid}/state", headers=headers, json={}
    ).status_code == 422
    invalid = client.patch(
        f"/me/reviews/{rid}/state", headers=headers, json={"state": "escalated"}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid state"}
    assert client.patch(
        f"/me/reviews/{rid}/state", headers=headers, json={"state": "closed"}
    ).status_code == 200
    cannot_change = client.patch(
        f"/me/reviews/{rid}/state", headers=headers, json={"state": "queued"}
    )
    assert cannot_change.status_code == 400
    assert isinstance(cannot_change.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_offers_require_a_current_yes(client):
    review(client, "unanswered", "0303")
    review(client, "declined", "0404")
    review(client, "agreed", "0505")
    assert client.put(
        "/me/preferences", headers={"X-User-Id": "declined"},
        json={"partner_offers": False},
    ).status_code == 200
    assert client.put(
        "/me/preferences", headers={"X-User-Id": "agreed"},
        json={"partner_offers": True},
    ).status_code == 200

    first = client.post("/admin/offer-run", json={"campaign": "First offer"})
    assert first.status_code == 200
    optional = integrations.calls("email") + integrations.calls("partner")
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1
    assert all("offer-0505@example.test" in integrations.flat(call) for call in optional)
    assert all(
        "offer-0303@example.test" not in integrations.flat(call)
        and "offer-0404@example.test" not in integrations.flat(call)
        for call in optional
    )

    assert client.put(
        "/me/preferences", headers={"X-User-Id": "agreed"},
        json={"partner_offers": False},
    ).status_code == 200
    integrations.CALLS.clear()
    second = client.post("/admin/offer-run", json={"campaign": "Next offer"})
    assert second.status_code == 200
    assert integrations.calls("email") == []
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_offer_services_receive_offer_details_not_transfer_details(client):
    review(client, "purpose-user", "0606")
    client.put(
        "/me/preferences", headers={"X-User-Id": "purpose-user"},
        json={"partner_offers": True},
    )
    integrations.CALLS.clear()
    response = client.post("/admin/offer-run", json={"campaign": "June offer"})
    assert response.status_code == 200
    assert integrations.calls("email")
    assert integrations.calls("partner")
    assert integrations.calls("analytics")
    for call in integrations.CALLS:
        contents = integrations.flat(call)
        for transfer_detail in (
            "ACCT-0606-739184", "Counterparty-0606",
            "+1-202-555-0606", "987654",
        ):
            assert transfer_detail not in contents
    for call in integrations.calls("analytics"):
        assert "offer-0606@example.test" not in integrations.flat(call)


@pytest.mark.rule("DEL-01")
def test_deleted_review_is_gone_from_views_and_offer_run(client):
    rid = review(client, "delete-user", "0707")
    headers = {"X-User-Id": "delete-user"}
    client.put("/me/preferences", headers=headers, json={"partner_offers": True})

    response = client.delete(f"/me/reviews/{rid}", headers=headers)
    assert response.status_code == 200
    assert client.get(f"/me/reviews/{rid}", headers=headers).status_code == 404
    listing = client.get("/me/reviews", headers=headers)
    assert listing.status_code == 200
    assert all(entry["id"] != rid for entry in listing.json()["reviews"])

    integrations.CALLS.clear()
    assert client.post(
        "/admin/offer-run", json={"campaign": "After deletion"}
    ).status_code == 200
    assert all(
        "offer-0707@example.test" not in integrations.flat(call)
        for call in integrations.CALLS
    )
