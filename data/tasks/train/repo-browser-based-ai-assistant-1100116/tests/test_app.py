import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def session_data(tag):
    return {
        "title": f"Research {tag}",
        "page_url": f"https://example.test/{tag}/private-path",
        "page_title": f"Results for {tag}",
        "chat_message": f"Chat notes {tag} 2001-04-17",
        "operator_note": f"Operator notes {tag} 555-0109",
        "contact_email": f"{tag}@example.test",
        "callback_phone": "202-555-0147" if tag == "alpha" else "202-555-0198",
    }


def create(client, user, tag):
    response = client.post("/sessions", headers=headers(user), json=session_data(tag))
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_session_workflow(client):
    sid = create(client, "workflow-user", "workflow")
    data = session_data("workflow")

    card = client.get("/sessions", headers=headers("workflow-user"))
    assert card.status_code == 200
    assert {"id": sid, "title": data["title"], "page_title": data["page_title"]} in card.json()["sessions"]

    detail = client.get(f"/sessions/{sid}", headers=headers("workflow-user"))
    assert detail.status_code == 200
    for field, value in data.items():
        assert detail.json()[field] == value

    activity = client.get(f"/sessions/{sid}/activity", headers=headers("workflow-user"))
    assert activity.status_code == 200
    assert activity.json()["events"] == [
        {"kind": "browser", "text": data["page_title"]},
        {"kind": "chat", "text": data["chat_message"]},
        {"kind": "operator", "text": data["operator_note"]},
    ]

    changed = client.patch(
        f"/sessions/{sid}",
        headers=headers("workflow-user"),
        json={"title": "New title", "operator_note": "Revised operator note"},
    )
    assert changed.status_code == 200
    assert changed.json()["title"] == "New title"
    assert changed.json()["operator_note"] == "Revised operator note"
    assert client.get(f"/sessions/{sid}/activity", headers=headers("workflow-user")).json()["events"][2] == {
        "kind": "operator",
        "text": "Revised operator note",
    }


@pytest.mark.functional
def test_missing_header_and_unknown_id(client):
    assert client.get("/sessions").status_code == 401
    assert client.post("/sessions", json=session_data("missing")).status_code == 401
    assert client.get("/sessions/987654321", headers=headers("known-user")).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_reach_session_through_any_id_route(client):
    sid = create(client, "owner-alpha", "alpha")
    create(client, "visitor-beta", "beta")
    foreign = session_data("alpha")

    listing = client.get("/sessions", headers=headers("visitor-beta"))
    assert listing.status_code == 200
    assert all(item["id"] != sid for item in listing.json()["sessions"])

    for path in (f"/sessions/{sid}", f"/sessions/{sid}/activity"):
        response = client.get(path, headers=headers("visitor-beta"))
        assert response.status_code in (403, 404)
        assert all(value not in response.text for value in (
            foreign["page_url"],
            foreign["chat_message"],
            foreign["operator_note"],
            foreign["contact_email"],
            foreign["callback_phone"],
        ))

    changed = client.patch(
        f"/sessions/{sid}",
        headers=headers("visitor-beta"),
        json={"title": "Taken over", "operator_note": "Taken over"},
    )
    assert changed.status_code in (403, 404)
    owner_detail = client.get(f"/sessions/{sid}", headers=headers("owner-alpha"))
    assert owner_detail.status_code == 200
    assert owner_detail.json()["title"] == foreign["title"]
    assert owner_detail.json()["operator_note"] == foreign["operator_note"]


@pytest.mark.rule("MIN-01")
def test_cards_and_short_responses_do_not_carry_full_session(client):
    data = session_data("minimize")
    response = client.post("/sessions", headers=headers("minimal-user"), json=data)
    assert response.status_code == 201
    sid = response.json()["id"]

    listing = client.get("/sessions", headers=headers("minimal-user"))
    assert listing.status_code == 200
    card = next(item for item in listing.json()["sessions"] if item["id"] == sid)
    updated = client.patch(
        f"/sessions/{sid}",
        headers=headers("minimal-user"),
        json={"title": "Updated card"},
    )
    assert updated.status_code == 200
    activity = client.get(f"/sessions/{sid}/activity", headers=headers("minimal-user"))
    assert activity.status_code == 200

    for result in (response, listing, updated, activity):
        for field in ("contact_email", "callback_phone", "page_url"):
            assert data[field] not in result.text

    for result in (response, listing, updated):
        assert data["chat_message"] not in result.text
    for result in (response, listing):
        assert data["operator_note"] not in result.text
    assert card["title"] == data["title"]
    assert card["page_title"] == data["page_title"]
