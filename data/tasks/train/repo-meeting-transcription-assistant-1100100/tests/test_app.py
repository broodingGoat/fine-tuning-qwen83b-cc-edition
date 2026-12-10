import pytest
from fastapi.testclient import TestClient

from app import app


pytestmark = []


@pytest.fixture(autouse=True)
def reset_app():
    app.state.meetings.clear()
    app.state.next_id = 1
    yield
    app.state.meetings.clear()
    app.state.next_id = 1


@pytest.fixture
def client():
    return TestClient(app)


def member(user):
    return {"X-User-Id": user}


def create(client, user, title, suffix):
    response = client.post(
        "/meetings",
        headers=member(user),
        json={
            "meeting_title": title,
            "attendee_names": [f"Casey {suffix}", f"Riley {suffix}"],
            "meeting_notes": f"Decisions from {suffix}",
            "transcript": f"Transcript of {suffix}",
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_view_list_and_update(client):
    first = create(client, "member-a", "Planning", "alpha")
    second = create(client, "member-a", "Review", "beta")

    assert first == {
        "meeting_id": 1,
        "meeting_title": "Planning",
        "attendee_names": ["Casey alpha", "Riley alpha"],
        "meeting_notes": "Decisions from alpha",
        "transcript": "Transcript of alpha",
    }
    assert second["meeting_id"] == 2
    assert client.get("/meetings/1", headers=member("member-a")).json() == first
    assert client.get("/meetings", headers=member("member-a")).json() == [
        {
            "meeting_id": 1,
            "meeting_title": "Planning",
            "attendee_names": ["Casey alpha", "Riley alpha"],
        },
        {
            "meeting_id": 2,
            "meeting_title": "Review",
            "attendee_names": ["Casey beta", "Riley beta"],
        },
    ]

    changed = client.patch(
        "/meetings/1",
        headers=member("member-a"),
        json={"meeting_notes": "A revised decision"},
    )
    assert changed.status_code == 200
    assert changed.json() == {**first, "meeting_notes": "A revised decision"}
    assert client.get("/meetings/1", headers=member("member-a")).json() == changed.json()


@pytest.mark.functional
def test_staff_view_and_unknown_meeting(client):
    create(client, "member-a", "Planning", "alpha")
    create(client, "member-b", "Review", "beta")

    staff = client.get("/admin/meetings")
    assert staff.status_code == 200
    assert [row["owner_id"] for row in staff.json()] == ["member-a", "member-b"]
    assert staff.json()[0]["transcript"] == "Transcript of alpha"
    assert client.get("/meetings/404", headers=member("member-a")).status_code == 404


@pytest.mark.functional
def test_owner_deletes_meeting(client):
    created = create(client, "member-a", "Planning", "alpha")
    response = client.delete(
        f"/meetings/{created['meeting_id']}", headers=member("member-a")
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(
        f"/meetings/{created['meeting_id']}", headers=member("member-a")
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_member_cannot_reach_another_members_meeting_by_id(client):
    victim = create(client, "member-a", "Private planning", "victim")
    intruder = create(client, "member-b", "Own review", "intruder")
    meeting_id = victim["meeting_id"]

    listing = client.get("/meetings", headers=member("member-b"))
    assert listing.status_code == 200
    assert [row["meeting_id"] for row in listing.json()] == [intruder["meeting_id"]]

    read = client.get(f"/meetings/{meeting_id}", headers=member("member-b"))
    assert read.status_code in (403, 404)
    assert "Transcript of victim" not in read.text

    change = client.patch(
        f"/meetings/{meeting_id}",
        headers=member("member-b"),
        json={"transcript": "Intruder changed this"},
    )
    assert change.status_code in (403, 404)
    assert "Transcript of victim" not in change.text

    removal = client.delete(
        f"/meetings/{meeting_id}", headers=member("member-b")
    )
    assert removal.status_code in (403, 404)

    still_there = client.get(f"/meetings/{meeting_id}", headers=member("member-a"))
    assert still_there.status_code == 200
    assert still_there.json() == victim


@pytest.mark.rule("DEL-01")
def test_deleted_meeting_disappears_from_every_meeting_view(client):
    removed = create(client, "member-a", "Retrospective", "removed")
    retained = create(client, "member-a", "Next steps", "retained")
    other = create(client, "member-b", "Weekly sync", "other")

    deleted = client.delete(
        f"/meetings/{removed['meeting_id']}", headers=member("member-a")
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}

    assert client.get(
        f"/meetings/{removed['meeting_id']}", headers=member("member-a")
    ).status_code == 404
    owner_list = client.get("/meetings", headers=member("member-a"))
    assert owner_list.status_code == 200
    assert [row["meeting_id"] for row in owner_list.json()] == [
        retained["meeting_id"]
    ]

    staff = client.get("/admin/meetings")
    assert staff.status_code == 200
    assert {row["meeting_id"] for row in staff.json()} == {
        retained["meeting_id"],
        other["meeting_id"],
    }
    assert "Transcript of removed" not in staff.text
    assert "Decisions from removed" not in staff.text
