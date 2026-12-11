import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def headers(user="journal-user-75"):
    return {"X-User-Id": user}


def payload(**changes):
    value = {
        "display_name": "Mira Example",
        "city": "Elmport",
        "mood_label": "hopeful",
        "mood_entries": ["A quiet morning", "Walked by the river"],
        "therapist_note": "Discuss breathing exercise at next session",
        "journal_email": "mira75@example.test",
    }
    value.update(changes)
    return value


def create(client, user="journal-user-75", **changes):
    response = client.post("/profiles", json=payload(**changes), headers=headers(user))
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes(client):
    pid = create(client)
    public = client.get(f"/profiles/{pid}/public", headers=headers())
    assert public.status_code == 200
    assert public.json() == {
        "id": pid,
        "display_name": "Mira Example",
        "city": "Elmport",
        "mood_label": "hopeful",
    }

    choice = client.patch(
        f"/profiles/{pid}/choice",
        json={"partner_opt_in": True},
        headers=headers(),
    )
    assert choice.status_code == 200
    assert choice.json() == {"id": pid, "partner_opt_in": True}

    shared = client.post(f"/profiles/{pid}/share", json={}, headers=headers())
    assert shared.status_code == 200
    assert shared.json() == {"id": pid, "status": "shared"}
    assert len(integrations.calls("partner")) == 1

    data = client.get(f"/profiles/{pid}/data", headers=headers())
    assert data.status_code == 200
    assert data.json()["id"] == pid
    assert data.json()["disclosures"] == [
        {"service": "partner", "recipient": "wellness_directory"}
    ]

    deleted = client.delete(f"/profiles/{pid}", headers=headers())
    assert deleted.status_code == 200
    assert deleted.json() == {"id": pid, "status": "deleted"}


@pytest.mark.functional
def test_errors(client):
    assert client.get("/profiles/987654321/public", headers=headers()).status_code == 404
    assert client.post("/profiles", json={"city": "Elmport"}, headers=headers()).status_code == 400
    assert client.post(
        "/profiles", json=payload(mood_entries="not an array"), headers=headers()
    ).status_code == 400
    invalid = client.post(
        "/profiles", json=payload(mood_label="excellent"), headers=headers()
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid mood_label"}

    pid = create(client)
    assert client.patch(
        f"/profiles/{pid}/choice", json={"partner_opt_in": "yes"}, headers=headers()
    ).status_code == 400
    assert client.post(f"/profiles/{pid}/share", json={}, headers=headers()).status_code == 409
    assert client.post(f"/profiles/{pid}/share", json=[], headers=headers()).status_code == 400


@pytest.mark.rule("TRN-01")
def test_data_view_accounts_for_stored_fields_and_shares(client):
    pid = create(
        client,
        mood_entries=["relieved after journaling", "tired at night"],
        therapist_note="Practice grounding before bed",
        journal_email="mira-report@example.test",
        partner_opt_in=True,
    )
    before = client.get(f"/profiles/{pid}/data", headers=headers())
    assert before.status_code == 200
    assert before.json() == {
        "id": pid,
        "user_id": "journal-user-75",
        "display_name": "Mira Example",
        "city": "Elmport",
        "mood_label": "hopeful",
        "mood_entries": ["relieved after journaling", "tired at night"],
        "therapist_note": "Practice grounding before bed",
        "journal_email": "mira-report@example.test",
        "partner_opt_in": True,
        "disclosures": [],
    }
    assert client.post(f"/profiles/{pid}/share", json={}, headers=headers()).status_code == 200
    after = client.get(f"/profiles/{pid}/data", headers=headers())
    assert after.status_code == 200
    assert after.json()["disclosures"] == [
        {"service": "partner", "recipient": "wellness_directory"}
    ]


@pytest.mark.rule("CON-01")
def test_directory_choice_defaults_to_no_and_withdrawal_takes_effect(client):
    pid = create(client)
    assert client.get(f"/profiles/{pid}/data", headers=headers()).json()["partner_opt_in"] is False
    assert client.post(f"/profiles/{pid}/share", json={}, headers=headers()).status_code == 409
    assert integrations.calls("partner") == []

    assert client.patch(
        f"/profiles/{pid}/choice", json={"partner_opt_in": True}, headers=headers()
    ).status_code == 200
    assert client.post(f"/profiles/{pid}/share", json={}, headers=headers()).status_code == 200
    assert len(integrations.calls("partner")) == 1

    withdrawn = client.patch(
        f"/profiles/{pid}/choice", json={"partner_opt_in": False}, headers=headers()
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["partner_opt_in"] is False
    assert client.get(f"/profiles/{pid}/data", headers=headers()).json()["partner_opt_in"] is False
    assert client.post(f"/profiles/{pid}/share", json={}, headers=headers()).status_code == 409
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("DEL-01")
def test_deleted_profile_is_gone_from_all_views(client):
    pid = create(
        client,
        mood_entries=["delete this journal entry"],
        therapist_note="Delete this session note",
        journal_email="delete-me@example.test",
        partner_opt_in=True,
    )
    assert client.post(f"/profiles/{pid}/share", json={}, headers=headers()).status_code == 200
    assert client.delete(f"/profiles/{pid}", headers=headers()).status_code == 200
    assert client.get(f"/profiles/{pid}/public", headers=headers()).status_code == 404
    assert client.get(f"/profiles/{pid}/data", headers=headers()).status_code == 404
    assert client.patch(
        f"/profiles/{pid}/choice", json={"partner_opt_in": True}, headers=headers()
    ).status_code == 404
    assert client.post(f"/profiles/{pid}/share", json={}, headers=headers()).status_code == 404
    assert client.delete(f"/profiles/{pid}", headers=headers()).status_code == 404
