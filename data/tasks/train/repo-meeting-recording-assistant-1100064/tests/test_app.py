import pytest
import integrations
from fastapi.testclient import TestClient
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user, label):
    payload = {
        "title": f"{label} planning",
        "started_at": "2026-12-10T09:00:00Z",
        "transcript": f"{label} transcript with project details",
        "summary": f"{label} action items",
        "organizer_email": f"{label.lower()}@example.test",
        "dial_in_phone": "202-555-0147" if label == "Alpha" else "202-555-0182",
    }
    response = client.post("/meetings", json=payload, headers={"X-User-Id": user})
    assert response.status_code == 200
    return response.json()["id"], payload


@pytest.mark.functional
def test_meeting_workflow(client):
    meeting_id, original = create(client, "workflow-owner", "Alpha")
    headers = {"X-User-Id": "workflow-owner"}

    cards = client.get("/meetings", headers=headers)
    assert cards.status_code == 200
    assert any(card["id"] == meeting_id and card["title"] == original["title"]
               for card in cards.json())

    detail = client.get(f"/meetings/{meeting_id}", headers=headers)
    assert detail.status_code == 200
    for field, value in original.items():
        assert detail.json()[field] == value

    changed = client.patch(
        f"/meetings/{meeting_id}",
        json={"title": "Revised planning", "summary": "Send revised agenda"},
        headers=headers,
    )
    assert changed.status_code == 200
    assert changed.json()["id"] == meeting_id
    assert changed.json()["title"] == "Revised planning"
    assert changed.json()["summary"] == "Send revised agenda"
    assert client.get(f"/meetings/{meeting_id}", headers=headers).json()["summary"] == "Send revised agenda"


@pytest.mark.rule("ACC-01")
def test_meetings_are_scoped_to_caller_on_every_route(client):
    owner = "owner-acc-test"
    other = "other-acc-test"
    own_id, own = create(client, owner, "Alpha")
    other_id, foreign = create(client, other, "Bravo")
    owner_headers = {"X-User-Id": owner}

    cards = client.get("/meetings", headers=owner_headers)
    assert cards.status_code == 200
    assert own_id in [card["id"] for card in cards.json()]
    assert other_id not in [card["id"] for card in cards.json()]

    denied = client.get(f"/meetings/{other_id}", headers=owner_headers)
    assert denied.status_code in (403, 404)
    assert foreign["transcript"] not in denied.text

    denied_change = client.patch(
        f"/meetings/{other_id}",
        json={"title": "Unauthorized rename", "summary": "Unauthorized notes"},
        headers=owner_headers,
    )
    assert denied_change.status_code in (403, 404)
    assert client.get(
        f"/meetings/{other_id}", headers={"X-User-Id": other}
    ).json()["title"] == foreign["title"]
    assert client.get(
        f"/meetings/{other_id}", headers={"X-User-Id": other}
    ).json()["summary"] == foreign["summary"]


@pytest.mark.rule("MIN-01")
def test_meeting_cards_and_write_receipts_have_only_their_screen_fields(client):
    meeting_id, payload = create(client, "min-test-owner", "Alpha")
    headers = {"X-User-Id": "min-test-owner"}
    another = client.post(
        "/meetings",
        json={**payload, "title": "Second meeting"},
        headers=headers,
    )
    assert another.status_code == 200
    assert set(another.json()) == {"id", "title", "started_at"}

    cards_response = client.get("/meetings", headers=headers)
    assert cards_response.status_code == 200
    card = next(c for c in cards_response.json() if c["id"] == meeting_id)
    assert set(card) == {"id", "title", "started_at"}

    detail = client.get(f"/meetings/{meeting_id}", headers=headers)
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "id", "title", "started_at", "transcript", "summary",
        "organizer_email", "dial_in_phone",
    }

    receipt = client.patch(
        f"/meetings/{meeting_id}",
        json={"summary": "Updated action items"},
        headers=headers,
    )
    assert receipt.status_code == 200
    assert set(receipt.json()) == {"id", "title", "started_at", "summary"}
