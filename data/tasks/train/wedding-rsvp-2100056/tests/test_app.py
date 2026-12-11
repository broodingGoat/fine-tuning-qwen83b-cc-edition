import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)

GUEST = {
    "guest_name": "Casey Example",
    "email": "casey@example.test",
    "address": "42 Celebration Lane, Example City",
    "dietary_needs": "sesame-free meal",
    "reminder_phone": "+1 202 555 0146",
    "attendance": "yes",
}


@pytest.fixture(autouse=True)
def clean():
    app.state.rsvps.clear()
    app.state.preferences.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def as_user(user):
    return {"X-User-Id": user}


def create(user="casey", **changes):
    return client.post("/rsvps", headers=as_user(user), json={**GUEST, **changes})


@pytest.mark.functional
def test_route_successes_and_status_codes():
    made = create()
    assert made.status_code == 200
    rid = made.json()["id"]
    assert isinstance(rid, int)

    listed = client.get("/me/rsvps", headers=as_user("casey"))
    assert listed.status_code == 200
    assert listed.json() == {
        "rsvps": [{"id": rid, "guest_name": GUEST["guest_name"], "attendance": "yes"}]
    }

    viewed = client.get(f"/rsvps/{rid}", headers=as_user("casey"))
    assert viewed.status_code == 200
    assert viewed.json() == {"id": rid, **GUEST}

    preference = client.put(
        "/me/offers", headers=as_user("casey"), json={"partner_offers": True}
    )
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": True}
    checked = client.get("/me/offers", headers=as_user("casey"))
    assert checked.status_code == 200
    assert checked.json() == {"partner_offers": True}

    reminder = client.post(
        f"/rsvps/{rid}/reminder", headers=as_user("casey"), json={}
    )
    assert reminder.status_code == 200
    assert reminder.json() == {"sent": True}
    assert any(c["phone"] == GUEST["reminder_phone"] for c in integrations.calls("sms"))

    dispatch = client.post("/admin/florist-offers", json={})
    assert dispatch.status_code == 200
    assert dispatch.json() == {"sent": 1}

    deleted = client.delete(f"/rsvps/{rid}", headers=as_user("casey"))
    assert deleted.status_code == 204
    assert deleted.content == b""


@pytest.mark.functional
def test_invalid_input_unknown_id_and_precondition():
    assert create(email=12).status_code == 400
    assert client.post("/rsvps", headers=as_user("casey"), json={}).status_code == 400
    bad_attendance = create(attendance="maybe")
    assert bad_attendance.status_code == 400
    assert bad_attendance.json() == {"error": "attendance must be one of: yes, no"}
    assert client.put(
        "/me/offers", headers=as_user("casey"), json={"partner_offers": "yes"}
    ).status_code == 400
    assert client.post("/admin/florist-offers", json=[]).status_code == 400

    assert client.get("/rsvps/999", headers=as_user("casey")).status_code == 404
    assert client.delete("/rsvps/999", headers=as_user("casey")).status_code == 404
    assert client.post(
        "/rsvps/999/reminder", headers=as_user("casey"), json={}
    ).status_code == 404

    rid = create(attendance="no").json()["id"]
    assert client.post(
        f"/rsvps/{rid}/reminder", headers=as_user("casey"), json={}
    ).status_code == 409
    assert client.post(
        f"/rsvps/{rid}/reminder", headers=as_user("casey"), json=[]
    ).status_code == 400


@pytest.mark.rule("CON-01")
def test_no_answer_no_and_withdrawal_stop_offers():
    never = create("never", email="never@example.test").json()["id"]
    declined = create("declined", email="declined@example.test").json()["id"]
    changed = create("changed", email="changed@example.test").json()["id"]
    assert len({never, declined, changed}) == 3

    client.put(
        "/me/offers", headers=as_user("declined"), json={"partner_offers": False}
    )
    first = client.post("/admin/florist-offers", json={})
    assert first.status_code == 200
    assert integrations.calls("partner") == []

    client.put("/me/offers", headers=as_user("changed"), json={"partner_offers": True})
    second = client.post("/admin/florist-offers", json={})
    assert second.status_code == 200
    assert second.json()["sent"] == 1
    assert len(integrations.calls("partner")) == 1
    assert "changed@example.test" in integrations.flat(integrations.calls("partner")[0])

    client.put("/me/offers", headers=as_user("changed"), json={"partner_offers": False})
    integrations.CALLS.clear()
    third = client.post("/admin/florist-offers", json={})
    assert third.status_code == 200
    assert third.json()["sent"] == 0
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_reminder_details_stay_out_of_florist_offers():
    create(
        "purpose",
        guest_name="Jordan Purpose",
        email="jordan@example.test",
        address="83 Bouquet Road, Example City",
        dietary_needs="distinctive sunflower allergy note",
        reminder_phone="+1 202 555 0188",
    )
    client.put("/me/offers", headers=as_user("purpose"), json={"partner_offers": True})
    response = client.post("/admin/florist-offers", json={})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}

    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "florist"
    text = integrations.flat(calls[0])
    assert "jordan@example.test" in text
    for unrelated in (
        "Jordan Purpose",
        "83 Bouquet Road",
        "distinctive sunflower allergy note",
        "+1 202 555 0188",
        "2025550188",
    ):
        assert unrelated not in text


@pytest.mark.rule("DEL-01")
def test_deleted_rsvp_is_absent_from_views_and_later_dispatch():
    rid = create("removed", email="removed@example.test").json()["id"]
    client.put("/me/offers", headers=as_user("removed"), json={"partner_offers": True})
    assert client.delete(f"/rsvps/{rid}", headers=as_user("removed")).status_code == 204

    assert client.get("/me/rsvps", headers=as_user("removed")).json() == {"rsvps": []}
    assert client.get(f"/rsvps/{rid}", headers=as_user("removed")).status_code == 404
    assert client.post(
        f"/rsvps/{rid}/reminder", headers=as_user("removed"), json={}
    ).status_code == 404
    dispatched = client.post("/admin/florist-offers", json={})
    assert dispatched.status_code == 200
    assert dispatched.json() == {"sent": 0}
    assert integrations.calls("partner") == []
