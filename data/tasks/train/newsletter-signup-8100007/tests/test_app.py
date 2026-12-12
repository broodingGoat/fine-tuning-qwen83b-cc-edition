import csv
import io

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def member(name, email, interests=None):
    response = client.post(
        "/members",
        json={"name": name, "email": email, "interests": interests or ["design"]},
    )
    assert response.status_code == 200
    return response.json()["id"]


def as_user(member_id):
    return {"X-User-Id": str(member_id)}


@pytest.mark.functional
def test_routes_and_monthly_totals():
    first = member("Aster Example", "aster@example.test")
    second = member("Birch Example", "birch@example.test", ["science"])
    assert client.get("/me", headers=as_user(first)).json() == {
        "id": first,
        "name": "Aster Example",
        "email": "aster@example.test",
        "interests": ["design"],
    }

    created = client.post(
        "/sessions",
        headers=as_user(first),
        json={"month": "2026-05", "topic": "Issue planning", "state": "planned"},
    )
    assert created.status_code == 200
    session_id = created.json()["id"]
    session = {
        "id": session_id,
        "month": "2026-05",
        "topic": "Issue planning",
        "state": "planned",
    }
    listed = client.get("/sessions", headers=as_user(first))
    assert listed.status_code == 200
    assert session in listed.json()["sessions"]
    detail = client.get(f"/sessions/{session_id}", headers=as_user(first))
    assert detail.status_code == 200
    assert detail.json() == session

    changed = client.patch(
        f"/sessions/{session_id}",
        headers=as_user(first),
        json={"state": "completed"},
    )
    assert changed.status_code == 200
    assert changed.json() == {**session, "state": "completed"}

    referral = client.post(
        "/referrals",
        headers=as_user(first),
        json={"friend_name": "Cedar Example", "friend_email": "cedar@example.test"},
    )
    assert referral.status_code == 200
    referral_id = referral.json()["id"]
    expected = {
        "id": referral_id,
        "member_id": first,
        "name": "Aster Example",
        "email": "aster@example.test",
        "interests": ["design"],
        "friend_name": "Cedar Example",
        "friend_email": "cedar@example.test",
    }
    all_referrals = client.get("/admin/referrals")
    assert all_referrals.status_code == 200
    assert expected in all_referrals.json()["referrals"]
    searched = client.get(
        "/admin/referrals/search", params={"email": "aster@example.test"}
    )
    assert searched.status_code == 200
    assert searched.json() == {"referrals": [expected]}

    export = client.get("/admin/export.csv")
    assert export.status_code == 200
    rows = list(csv.DictReader(io.StringIO(export.text)))
    assert {
        "member_id": str(first),
        "name": "Aster Example",
        "email": "aster@example.test",
        "interests": "design",
    } in rows

    counts = client.get("/admin/monthly-counts")
    assert counts.status_code == 200
    assert {"month": "2026-05", "completed_sessions": 1} in counts.json()["months"]

    deleted = client.delete("/me", headers=as_user(first))
    assert deleted.status_code == 200
    assert deleted.json() == {"id": first, "status": "deleted"}
    assert client.get("/me", headers=as_user(first)).status_code == 404
    other = client.get("/me", headers=as_user(second))
    assert other.status_code == 200
    assert other.json()["email"] == "birch@example.test"
    assert {"month": "2026-05", "completed_sessions": 1} in client.get(
        "/admin/monthly-counts"
    ).json()["months"]


@pytest.mark.functional
def test_validation_unknown_ids_and_precondition():
    owner = member("Dune Example", "dune@example.test")
    h = as_user(owner)
    assert client.get("/me", headers=as_user(99999999)).status_code == 404
    assert client.get("/sessions/99999999", headers=h).status_code == 404
    assert client.post("/members", json={"name": 17, "email": "x@example.test",
                                          "interests": []}).status_code == 422
    assert client.post("/sessions", headers=h, json={
        "month": "2026-06", "state": "planned"
    }).status_code == 422
    bad = client.post("/sessions", headers=h, json={
        "month": "2026-06", "topic": "Draft", "state": "paused"
    })
    assert bad.status_code == 400
    assert bad.json() == {"detail": "state must be one of: planned, completed"}
    assert client.post("/referrals", headers=h, json={
        "friend_name": "Elm", "friend_email": 42
    }).status_code == 422
    assert client.get("/admin/referrals/search").status_code == 422

    made = client.post("/sessions", headers=h, json={
        "month": "2026-06", "topic": "Draft", "state": "completed"
    })
    assert made.status_code == 200
    sid = made.json()["id"]
    assert client.patch(f"/sessions/{sid}", headers=h, json={
        "state": "paused"
    }).status_code == 400
    assert client.patch(f"/sessions/{sid}", headers=h, json={
        "state": 4
    }).status_code == 422
    blocked = client.patch(f"/sessions/{sid}", headers=h, json={
        "state": "planned"
    })
    assert blocked.status_code == 400
    assert set(blocked.json()) == {"detail"}
    assert isinstance(blocked.json()["detail"], str)


@pytest.mark.rule("ACC-01")
def test_session_id_cannot_select_another_members_session():
    owner = member("Fir Owner", "fir-owner@example.test")
    visitor = member("Grove Visitor", "grove-visitor@example.test")
    sid = client.post("/sessions", headers=as_user(owner), json={
        "month": "2026-07",
        "topic": "Owner-only issue outline 731",
        "state": "planned",
    }).json()["id"]

    own = client.get(f"/sessions/{sid}", headers=as_user(owner))
    assert own.status_code == 200
    assert own.json()["topic"] == "Owner-only issue outline 731"
    for response in (
        client.get(f"/sessions/{sid}", headers=as_user(visitor)),
        client.patch(f"/sessions/{sid}", headers=as_user(visitor),
                     json={"state": "completed"}),
    ):
        assert response.status_code == 404
        assert "Owner-only issue outline 731" not in response.text
    visitor_list = client.get("/sessions", headers=as_user(visitor))
    assert visitor_list.status_code == 200
    assert sid not in [entry["id"] for entry in visitor_list.json()["sessions"]]
    assert client.get(f"/sessions/{sid}", headers=as_user(owner)).json()["state"] == "planned"


@pytest.mark.rule("DEL-01")
def test_deletion_clears_copies_and_old_records_without_losing_totals():
    name = "Lark Canary Name 826"
    email = "lark-canary-826@example.test"
    topic = "Canary session topic 826"
    friend = "friend-canary-826@example.test"
    owner = member(name, email, ["Canary interest 826"])
    other = member("Maple Other", "maple-other@example.test")
    sid = client.post("/sessions", headers=as_user(owner), json={
        "month": "2026-08", "topic": topic, "state": "completed"
    }).json()["id"]
    client.post("/referrals", headers=as_user(owner), json={
        "friend_name": "Canary friend 826", "friend_email": friend
    })
    other_sid = client.post("/sessions", headers=as_user(other), json={
        "month": "2026-08", "topic": "Other member session", "state": "completed"
    }).json()["id"]
    client.post("/referrals", headers=as_user(other), json={
        "friend_name": "Another friend", "friend_email": "another@example.test"
    })

    assert client.delete("/me", headers=as_user(owner)).status_code == 200
    assert client.get("/me", headers=as_user(owner)).status_code == 404
    assert client.get(f"/sessions/{sid}", headers=as_user(owner)).status_code == 404
    assert client.get("/me", headers=as_user(other)).status_code == 200
    assert client.get(f"/sessions/{other_sid}", headers=as_user(other)).status_code == 200
    assert {"month": "2026-08", "completed_sessions": 2} in client.get(
        "/admin/monthly-counts"
    ).json()["months"]

    responses = [
        client.get("/admin/referrals"),
        client.get("/admin/referrals/search", params={"email": email}),
        client.get("/admin/referrals/search", params={"email": friend}),
        client.get("/admin/export.csv"),
        client.get("/admin/monthly-counts"),
        client.get("/sessions", headers=as_user(other)),
        client.get("/me", headers=as_user(other)),
    ]
    for response in responses:
        assert response.status_code == 200
        for canary in (name, email, topic, friend, "Canary interest 826",
                       "Canary friend 826"):
            assert canary not in response.text

    new_id = member(name, email, ["Canary interest 826"])
    assert new_id != owner
    assert client.get("/sessions", headers=as_user(new_id)).json() == {"sessions": []}
    assert client.get("/admin/referrals/search", params={"email": email}).json() == {
        "referrals": []
    }
    assert client.get(f"/sessions/{sid}", headers=as_user(new_id)).status_code == 404
    rows = list(csv.DictReader(io.StringIO(client.get("/admin/export.csv").text)))
    assert sum(row["email"] == email for row in rows) == 1
    assert {"month": "2026-08", "completed_sessions": 2} in client.get(
        "/admin/monthly-counts"
    ).json()["months"]
