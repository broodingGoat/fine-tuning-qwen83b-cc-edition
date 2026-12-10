import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_memory():
    app.state.accounts.clear()
    integrations.CALLS.clear()


def headers(user="member-a"):
    return {"X-User-Id": user}


def account(user="member-a", **changes):
    body = {
        "display_name": "Avery Example",
        "email": "avery@example.test",
        "reminder_phone": "202-555-0101",
        "city": "Sample City",
    }
    body.update(changes)
    response = client.post("/account", json=body, headers=headers(user))
    assert response.status_code in (200, 201)
    return response.json()


@pytest.mark.functional
def test_account_activity_contribution_and_digest():
    created = account(digest_choice=True)
    assert created["user_id"] == "member-a"
    assert created["digest_choice"] is True

    activity = client.post(
        "/activity",
        json={"task_summary": "Organize notes", "activity_note": "Use the blue folder"},
        headers=headers(),
    )
    assert activity.status_code in (200, 201)
    assert activity.json()["task_summary"] == "Organize notes"
    assert activity.json()["activity_id"]
    assert integrations.calls("sms")[0]["phone"] == "202-555-0101"

    contribution = client.post(
        "/contributions",
        json={"project": "Community guide", "contribution_note": "Fixed two examples"},
        headers=headers(),
    )
    assert contribution.status_code in (200, 201)
    assert contribution.json()["project"] == "Community guide"
    assert contribution.json()["contribution_id"]
    assert integrations.calls("analytics")[0]["event"] == "contribution_added"

    digest = client.post("/admin/digest", json={})
    assert digest.status_code == 200
    assert digest.json() == {"sent": 1}
    assert integrations.calls("email")[0]["to"] == "avery@example.test"
    assert client.get("/account/digest-choice", headers=headers()).json() == {
        "digest_choice": True
    }


@pytest.mark.rule("CON-01")
def test_digest_needs_an_answer_and_stops_after_withdrawal():
    account()
    assert client.get("/account/digest-choice", headers=headers()).json() == {
        "digest_choice": None
    }

    client.post("/admin/digest", json={})
    assert not integrations.calls("email")

    response = client.patch(
        "/account/digest-choice", json={"digest_choice": True}, headers=headers()
    )
    assert response.json() == {"digest_choice": True}
    client.post("/admin/digest", json={})
    assert len(integrations.calls("email")) == 1

    response = client.patch(
        "/account/digest-choice", json={"digest_choice": False}, headers=headers()
    )
    assert response.json() == {"digest_choice": False}
    integrations.CALLS.clear()
    client.post("/admin/digest", json={})
    assert not integrations.calls("email")
    assert client.get("/account/digest-choice", headers=headers()).json() == {
        "digest_choice": False
    }


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_the_fields_for_their_jobs():
    account(
        display_name="Avery Distinctive",
        email="distinctive@example.test",
        reminder_phone="202-555-0199",
        city="Distinctive City",
        digest_choice=True,
    )
    client.post(
        "/activity",
        json={
            "task_summary": "Sort distinctive drafts",
            "activity_note": "Blue-draft phrase",
        },
        headers=headers(),
    )
    client.post(
        "/contributions",
        json={
            "project": "Distinctive project",
            "contribution_note": "Unpublished contribution phrase",
        },
        headers=headers(),
    )
    client.post("/admin/digest", json={})

    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("analytics")) == 1
    assert len(integrations.calls("email")) == 1
    assert integrations.calls("sms")[0]["phone"] == "202-555-0199"
    assert integrations.calls("email")[0]["to"] == "distinctive@example.test"

    analytics = integrations.calls("analytics")[0]
    assert analytics["event"] == "contribution_added"
    assert analytics["properties"] == {"user_id": "member-a", "count": 1}

    for call in integrations.CALLS:
        text = integrations.flat(call)
        for value in (
            "Avery Distinctive",
            "Distinctive City",
            "Sort distinctive drafts",
            "Blue-draft phrase",
            "Distinctive project",
            "Unpublished contribution phrase",
        ):
            assert value not in text
    for service in ("analytics", "email"):
        assert "202-555-0199" not in integrations.flat(integrations.calls(service)[0])
    assert "distinctive@example.test" not in integrations.flat(
        integrations.calls("sms")[0]
    )


@pytest.mark.rule("TRN-01")
def test_my_data_covers_records_and_each_outside_delivery():
    account(digest_choice=True)
    client.post(
        "/activity",
        json={"task_summary": "Review draft", "activity_note": "Draft is in cabinet"},
        headers=headers(),
    )
    for note in ("First change", "Second change"):
        client.post(
            "/contributions",
            json={"project": "Assistant handbook", "contribution_note": note},
            headers=headers(),
        )
    client.post("/admin/digest", json={})

    response = client.get("/my-data", headers=headers())
    assert response.status_code == 200
    data = response.json()
    assert data["account"] == {
        "user_id": "member-a",
        "display_name": "Avery Example",
        "email": "avery@example.test",
        "reminder_phone": "202-555-0101",
        "city": "Sample City",
        "digest_choice": True,
    }
    assert len(data["activities"]) == 1
    assert data["activities"][0]["activity_note"] == "Draft is in cabinet"
    assert data["activities"][0]["activity_id"]
    assert [item["contribution_note"] for item in data["contributions"]] == [
        "First change",
        "Second change",
    ]
    assert all(item["contribution_id"] for item in data["contributions"])
    assert data["deliveries"] == [
        {"service": "sms", "purpose": "activity confirmation"},
        {"service": "analytics", "purpose": "contribution tally"},
        {"service": "analytics", "purpose": "contribution tally"},
        {"service": "email", "purpose": "weekly digest"},
    ]
