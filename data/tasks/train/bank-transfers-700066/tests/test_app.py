import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def people():
    suffix = uuid.uuid4().hex
    return (f"owner-{suffix}", f"viewer-{suffix}", f"stranger-{suffix}")


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def create(client, owner, **changes):
    body = {
        "recipient_account": "ACCT-66001827",
        "recipient_name": "Example Transfer Recipient",
        "amount": 46.75,
        "memo": "Shared dinner",
        "confirmation_phone": "+1-202-555-0166",
    }
    body.update(changes)
    response = client.post("/transfers", headers=headers(owner), json=body)
    assert response.status_code in (200, 201), response.text
    return response.json()


@pytest.mark.functional
def test_create_list_and_detail(client, people):
    owner, viewer, _ = people
    made = create(client, owner)
    assert set(made) == {"id", "recipient_name", "amount"}
    assert made["recipient_name"] == "Example Transfer Recipient"

    listing = client.get("/transfers", headers=headers(owner))
    assert listing.status_code == 200
    row = next(row for row in listing.json()["transfers"] if row["id"] == made["id"])
    assert row == {
        "id": made["id"],
        "recipient_name": "Example Transfer Recipient",
        "amount": 46.75,
    }

    detail = client.get(f"/transfers/{made['id']}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": made["id"],
        "recipient_account": "ACCT-66001827",
        "recipient_name": "Example Transfer Recipient",
        "amount": 46.75,
        "memo": "Shared dinner",
    }
    assert made["id"] not in {
        row["id"] for row in client.get("/transfers", headers=headers(viewer)).json()["transfers"]
    }


@pytest.mark.functional
def test_share_and_owner_export(client, people):
    owner, viewer, stranger = people
    made = create(client, owner)
    transfer_id = made["id"]
    shared = client.post(
        f"/transfers/{transfer_id}/shares",
        headers=headers(owner),
        json={"viewer_id": viewer},
    )
    assert shared.status_code in (200, 201)
    assert shared.json() == {"id": transfer_id, "viewer_id": viewer}

    assert client.get(f"/transfers/{transfer_id}", headers=headers(viewer)).status_code == 200
    assert transfer_id in {
        row["id"] for row in client.get("/transfers", headers=headers(viewer)).json()["transfers"]
    }
    assert client.get(f"/transfers/{transfer_id}", headers=headers(stranger)).status_code in (403, 404)
    assert client.post(
        f"/transfers/{transfer_id}/shares",
        headers=headers(viewer),
        json={"viewer_id": stranger},
    ).status_code in (403, 404)

    exported = client.get("/transfers/export", headers=headers(owner))
    assert exported.status_code == 200
    row = next(row for row in exported.json()["transfers"] if row["id"] == transfer_id)
    assert row == {
        "id": transfer_id,
        "recipient_account": "ACCT-66001827",
        "recipient_name": "Example Transfer Recipient",
        "amount": 46.75,
        "memo": "Shared dinner",
        "confirmation_phone": "+1-202-555-0166",
        "viewer_ids": [viewer],
    }
    assert transfer_id not in {
        row["id"]
        for row in client.get("/transfers/export", headers=headers(viewer)).json()["transfers"]
    }


@pytest.mark.functional
def test_creation_services_and_delete_route(client, people):
    owner, _, _ = people
    made = create(client, owner)
    transfer_id = made["id"]
    assert any(
        call["phone"] == "+1-202-555-0166" and transfer_id in call["text"]
        for call in integrations.calls("sms")
    )
    assert any(
        call["event"] == "transfer_created"
        and call["properties"]["transfer_id"] == transfer_id
        for call in integrations.calls("analytics")
    )
    removed = client.delete(f"/transfers/{transfer_id}", headers=headers(owner))
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}
    assert client.get(f"/transfers/{transfer_id}", headers=headers(owner)).status_code in (403, 404)


@pytest.mark.rule("DEL-01")
def test_deleted_transfer_disappears_from_export_and_shared_views(client, people):
    owner, viewer, _ = people
    first = create(
        client, owner,
        recipient_account="ACCT-66009991",
        recipient_name="Deleted Recipient Canary",
        memo="Deleted memo canary",
        confirmation_phone="+1-202-555-0191",
    )
    retained = create(client, owner, recipient_name="Retained Recipient")
    transfer_id = first["id"]
    assert client.post(
        f"/transfers/{transfer_id}/shares",
        headers=headers(owner),
        json={"viewer_id": viewer},
    ).status_code in (200, 201)
    assert client.delete(f"/transfers/{transfer_id}", headers=headers(owner)).status_code == 200

    owner_list = client.get("/transfers", headers=headers(owner)).json()["transfers"]
    viewer_list = client.get("/transfers", headers=headers(viewer)).json()["transfers"]
    export_response = client.get("/transfers/export", headers=headers(owner))
    assert export_response.status_code == 200
    exported = export_response.json()["transfers"]

    for rows in (owner_list, viewer_list, exported):
        assert transfer_id not in {row["id"] for row in rows}
    assert retained["id"] in {row["id"] for row in exported}
    assert "Deleted Recipient Canary" not in export_response.text
    assert "ACCT-66009991" not in export_response.text
    assert "+1-202-555-0191" not in export_response.text
    assert client.get(f"/transfers/{transfer_id}", headers=headers(viewer)).status_code in (403, 404)


@pytest.mark.rule("PUR-01")
def test_confirmation_details_do_not_go_to_analytics(client, people):
    owner, viewer, _ = people
    made = create(
        client, owner,
        recipient_account="ACCT-66007773",
        recipient_name="Purpose Canary Recipient",
        memo="Purpose canary memo",
        confirmation_phone="+1-202-555-0173",
    )
    assert client.post(
        f"/transfers/{made['id']}/shares",
        headers=headers(owner),
        json={"viewer_id": viewer},
    ).status_code in (200, 201)

    analytics = integrations.calls("analytics")
    assert any(call["event"] == "transfer_created" for call in analytics)
    for call in analytics:
        text = integrations.flat(call)
        for value in (
            "ACCT-66007773",
            "Purpose Canary Recipient",
            "Purpose canary memo",
            "+1-202-555-0173",
            "202-555-0173",
        ):
            assert value not in text
    assert any(
        call["phone"] == "+1-202-555-0173" and made["id"] in call["text"]
        for call in integrations.calls("sms")
    )


@pytest.mark.rule("PUR-01")
def test_sms_confirmation_uses_its_phone_not_recipient_details(client, people):
    owner, _, _ = people
    made = create(
        client, owner,
        recipient_account="ACCT-66008884",
        recipient_name="Another Purpose Canary",
        memo="Another purpose memo",
        confirmation_phone="+1-202-555-0184",
    )
    messages = [
        call for call in integrations.calls("sms")
        if call["phone"] == "+1-202-555-0184"
    ]
    assert messages
    for call in messages:
        assert made["id"] in call["text"]
        assert "ACCT-66008884" not in call["text"]
        assert "Another Purpose Canary" not in call["text"]
        assert "Another purpose memo" not in call["text"]
