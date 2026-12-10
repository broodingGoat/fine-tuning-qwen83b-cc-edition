import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def scenario():
    client = TestClient(app)
    suffix = uuid.uuid4().hex
    clinic = client.post("/admin/clinics", json={"clinic_name": "North Clinic " + suffix})
    other = client.post("/admin/clinics", json={"clinic_name": "South Clinic " + suffix})
    assert clinic.status_code == other.status_code == 200
    clinic_id = clinic.json()["clinic_id"]
    other_id = other.json()["clinic_id"]
    users = ["coordinator-a-" + suffix, "coordinator-b-" + suffix, "coordinator-c-" + suffix]
    for user, site in zip(users, [clinic_id, clinic_id, other_id]):
        response = client.post(
            "/admin/staff",
            json={"user_id": user, "clinic_id": site, "role": "coordinator"},
        )
        assert response.status_code == 200
    return client, clinic_id, other_id, users


def auth(user):
    return {"X-User-Id": user}


def invitation_payload(clinic_id, suffix=""):
    return {
        "clinic_id": clinic_id,
        "invitee_email": "invite" + suffix + "@example.test",
        "invitee_name": "Taylor " + suffix,
        "invitee_phone": "202-555-0148",
        "staff_role": "receptionist",
        "welcome_note": "Please join the front desk team.",
    }


@pytest.mark.functional
def test_create_list_edit_and_resend(scenario):
    client, clinic, _, users = scenario
    payload = invitation_payload(clinic)
    created = client.post("/invitations", json=payload, headers=auth(users[0]))
    assert created.status_code == 200
    entry = created.json()
    invitation_id = entry["invitation_id"]
    assert entry["status"] == "pending"
    assert entry["invitation_link"].startswith("https://")
    assert entry["invitation_link"] in integrations.calls("email")[0]["body"]
    assert integrations.calls("email")[0]["to"] == payload["invitee_email"]

    listed = client.get("/invitations", params={"clinic_id": clinic}, headers=auth(users[0]))
    assert listed.status_code == 200
    assert {
        "invitation_id": invitation_id,
        "invitee_email": payload["invitee_email"],
        "staff_role": "receptionist",
        "status": "pending",
    } in listed.json()["invitations"]

    detail = client.get(f"/invitations/{invitation_id}", headers=auth(users[0]))
    assert detail.status_code == 200
    assert detail.json()["invitation_link"] == entry["invitation_link"]

    changed = client.patch(
        f"/invitations/{invitation_id}",
        json={"staff_role": "nurse", "welcome_note": "Join the nursing team."},
        headers=auth(users[0]),
    )
    assert changed.status_code == 200
    assert changed.json()["staff_role"] == "nurse"
    resent = client.post(f"/invitations/{invitation_id}/resend", json={}, headers=auth(users[0]))
    assert resent.status_code == 200
    assert resent.json()["status"] == "pending"
    assert len(integrations.calls("email")) == 2
    assert "Join the nursing team." in integrations.calls("email")[1]["body"]


@pytest.mark.rule("ACC-01")
def test_invitations_are_scoped_to_their_creator_on_every_route(scenario):
    client, clinic, other_clinic, users = scenario
    created = client.post(
        "/invitations", json=invitation_payload(clinic, "owner"), headers=auth(users[0])
    )
    assert created.status_code == 200
    invitation_id = created.json()["invitation_id"]
    original_emails = len(integrations.calls("email"))

    for stranger in (users[1], users[2]):
        detail = client.get(f"/invitations/{invitation_id}", headers=auth(stranger))
        assert detail.status_code in (403, 404)
        assert "inviteowner@example.test" not in detail.text

        update = client.patch(
            f"/invitations/{invitation_id}",
            json={"staff_role": "physician", "welcome_note": "Changed by someone else"},
            headers=auth(stranger),
        )
        assert update.status_code in (403, 404)
        resend = client.post(
            f"/invitations/{invitation_id}/resend", json={}, headers=auth(stranger)
        )
        assert resend.status_code in (403, 404)

    same_clinic_list = client.get(
        "/invitations", params={"clinic_id": clinic}, headers=auth(users[1])
    )
    assert same_clinic_list.status_code == 200
    assert all(
        item["invitation_id"] != invitation_id
        for item in same_clinic_list.json()["invitations"]
    )
    assert len(integrations.calls("email")) == original_emails
    owner_detail = client.get(f"/invitations/{invitation_id}", headers=auth(users[0]))
    assert owner_detail.json()["staff_role"] == "receptionist"

    cross_clinic_list = client.get(
        "/invitations", params={"clinic_id": other_clinic}, headers=auth(users[2])
    )
    assert cross_clinic_list.status_code == 200
    assert cross_clinic_list.json()["invitations"] == []


@pytest.mark.rule("MIN-01")
def test_invitation_views_have_their_screen_fields(scenario):
    client, clinic, _, users = scenario
    payload = invitation_payload(clinic, "minimal")
    created = client.post("/invitations", json=payload, headers=auth(users[0]))
    assert created.status_code == 200
    invitation_id = created.json()["invitation_id"]
    assert set(created.json()) == {"invitation_id", "status", "invitation_link"}

    detail = client.get(f"/invitations/{invitation_id}", headers=auth(users[0]))
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "invitation_id", "clinic_id", "invitee_email",
        "staff_role", "status", "invitation_link",
    }

    listed = client.get("/invitations", params={"clinic_id": clinic}, headers=auth(users[0]))
    assert listed.status_code == 200
    item = next(
        x for x in listed.json()["invitations"] if x["invitation_id"] == invitation_id
    )
    assert set(item) == {"invitation_id", "invitee_email", "staff_role", "status"}

    changed = client.patch(
        f"/invitations/{invitation_id}",
        json={"staff_role": "nurse", "welcome_note": "A different internal note"},
        headers=auth(users[0]),
    )
    assert changed.status_code == 200
    assert set(changed.json()) == {"invitation_id", "staff_role", "status"}
    resent = client.post(f"/invitations/{invitation_id}/resend", json={}, headers=auth(users[0]))
    assert resent.status_code == 200
    assert set(resent.json()) == {"invitation_id", "status"}


@pytest.mark.rule("LOG-01")
def test_workflow_logs_do_not_contain_invitee_values(scenario, caplog, capsys):
    client, clinic, _, users = scenario
    markers = (
        "unique-invite-48@example.test",
        "202-555-0196",
        "Morgan UniqueMarker",
        "Born 1984-06-23; badge 84739261",
        "Another note marker 59372840",
    )
    payload = {
        "clinic_id": clinic,
        "invitee_email": markers[0],
        "invitee_phone": markers[1],
        "invitee_name": markers[2],
        "staff_role": "nurse",
        "welcome_note": markers[3],
    }
    with caplog.at_level(logging.DEBUG):
        created = client.post("/invitations", json=payload, headers=auth(users[0]))
        assert created.status_code == 200
        invitation_id = created.json()["invitation_id"]
        client.get("/invitations", params={"clinic_id": clinic}, headers=auth(users[0]))
        client.get(f"/invitations/{invitation_id}", headers=auth(users[0]))
        client.patch(
            f"/invitations/{invitation_id}",
            json={"staff_role": "physician", "welcome_note": markers[4]},
            headers=auth(users[0]),
        )
        client.post(f"/invitations/{invitation_id}/resend", json={}, headers=auth(users[0]))
    output = capsys.readouterr()
    logged = caplog.text + output.out + output.err
    for marker in markers:
        assert marker not in logged
    assert "5550196" not in logged
