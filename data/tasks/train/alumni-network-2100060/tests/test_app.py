import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


@pytest.fixture
def client():
    app.state.records.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def profile(**changes):
    data = {
        "name": "Mara Example",
        "class_year": 2008,
        "employer": "Example Works",
        "reunion_contact_phone": "202-555-0148",
        "visibility": "listed",
    }
    data.update(changes)
    return data


def create(client, user="alum-a", **changes):
    return client.post("/profiles", headers=headers(user), json=profile(**changes))


@pytest.mark.functional
def test_every_route_and_duplicate_reminder(client):
    made = create(client)
    assert made.status_code == 200
    assert made.json() == {"id": 1}

    read = client.get("/profiles/1", headers=headers("alum-a"))
    assert read.status_code == 200
    assert read.json() == {
        "id": 1, "name": "Mara Example", "class_year": 2008,
        "employer": "Example Works", "visibility": "listed",
    }

    changed = client.put(
        "/profiles/1", headers=headers("alum-a"),
        json={"employer": "New Workshop", "visibility": "unlisted"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "id": 1, "employer": "New Workshop", "visibility": "unlisted"
    }

    sent = client.post("/profiles/1/reminder", headers=headers("alum-a"))
    assert sent.status_code == 200
    assert sent.json() == {"sent": True}
    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("analytics")) == 1

    again = client.post("/profiles/1/reminder", headers=headers("alum-a"))
    assert again.status_code == 409
    assert isinstance(again.json()["error"], str)
    assert len(integrations.calls("sms")) == 1


@pytest.mark.functional
def test_unknown_ids_and_bad_inputs(client):
    assert client.get("/profiles/999", headers=headers("alum-a")).status_code == 404
    assert client.put(
        "/profiles/999", headers=headers("alum-a"),
        json={"employer": "A", "visibility": "listed"},
    ).status_code == 404
    assert client.post(
        "/profiles/999/reminder", headers=headers("alum-a")
    ).status_code == 404

    assert client.post(
        "/profiles", headers=headers("alum-a"),
        json={"name": "Mara"},
    ).status_code == 400
    assert create(client, class_year="2008").status_code == 400
    assert create(client, visibility="perhaps").json() == {
        "error": "invalid visibility"
    }
    assert create(client, visibility="perhaps").status_code == 422

    assert create(client).status_code == 200
    assert client.put(
        "/profiles/1", headers=headers("alum-a"),
        json={"visibility": "listed"},
    ).status_code == 400
    assert client.put(
        "/profiles/1", headers=headers("alum-a"),
        json={"employer": 12, "visibility": "listed"},
    ).status_code == 400
    invalid = client.put(
        "/profiles/1", headers=headers("alum-a"),
        json={"employer": "A", "visibility": "maybe"},
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid visibility"}
    assert client.get("/profiles/1").status_code == 400


@pytest.mark.rule("ACC-01")
def test_another_caller_cannot_reach_a_profile_by_id(client):
    assert create(
        client, user="alum-a", name="Aster Example",
        reunion_contact_phone="202-555-0101",
    ).status_code == 200
    assert create(
        client, user="alum-b", name="Birch Example",
        reunion_contact_phone="202-555-0102",
    ).status_code == 200

    foreign = client.get("/profiles/1", headers=headers("alum-b"))
    assert foreign.status_code == 404
    assert "Aster Example" not in foreign.text

    update = client.put(
        "/profiles/1", headers=headers("alum-b"),
        json={"employer": "Unauthorized Edit", "visibility": "listed"},
    )
    assert update.status_code == 404
    reminder = client.post("/profiles/1/reminder", headers=headers("alum-b"))
    assert reminder.status_code == 404
    assert integrations.CALLS == []

    own = client.get("/profiles/1", headers=headers("alum-a"))
    assert own.status_code == 200
    assert own.json()["employer"] == "Example Works"
    assert client.get("/profiles/2", headers=headers("alum-b")).status_code == 200


@pytest.mark.rule("PUR-01")
def test_reminder_phone_goes_to_sms_not_dispatch_analytics(client):
    data = profile(
        name="Cedar Example", employer="Cedar Studio",
        reunion_contact_phone="202-555-0197",
    )
    made = client.post("/profiles", headers=headers("alum-c"), json=data)
    assert made.status_code == 200
    sent = client.post(
        f"/profiles/{made.json()['id']}/reminder", headers=headers("alum-c")
    )
    assert sent.status_code == 200

    sms = integrations.calls("sms")
    analytics = integrations.calls("analytics")
    assert len(sms) == len(analytics) == 1
    assert sms[0]["phone"] == data["reunion_contact_phone"]
    assert analytics[0]["event"] == "reunion_reminder_sent"
    assert analytics[0]["properties"]["profile_id"] == made.json()["id"]
    for value in (
        data["reunion_contact_phone"], data["name"], data["employer"]
    ):
        assert value not in integrations.flat(analytics[0])
