import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def make_record(owner=None, **changes):
    token = uuid.uuid4().hex[:10]
    owner = owner or f"user-{token}"
    data = {
        "owner_id": owner,
        "display_name": f"Alex Example {token}",
        "city": "Westhaven",
        "birth_date": "1987-04-19",
        "emergency_contact_phone": "202-555-0147",
        "care_notes": f"Follow-up note {token}: bring walking aid",
        "medical_record_number": f"8462{token[:6]}",
        "login_email": f"alex-{token}@example.test",
        "password_hash": f"hash-for-{token}-not-a-password",
    }
    data.update(changes)
    response = client.post("/admin/records", json=data)
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"record_id"}
    return response.json()["record_id"], data


def as_user(owner):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_intake_list_and_care_screen():
    record_id, data = make_record()
    headers = as_user(data["owner_id"])

    summary = client.get(f"/records/{record_id}", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["record_id"] == record_id
    assert summary.json()["display_name"] == data["display_name"]
    assert summary.json()["city"] == data["city"]

    care = client.get(f"/records/{record_id}/care", headers=headers)
    assert care.status_code == 200
    assert care.json()["record_id"] == record_id
    assert care.json()["care_notes"] == data["care_notes"]

    changed = client.patch(
        f"/records/{record_id}/care",
        headers=headers,
        json={"care_notes": "Use the north entrance for follow-up"},
    )
    assert changed.status_code == 200
    assert changed.json()["record_id"] == record_id
    assert changed.json()["care_notes"] == "Use the north entrance for follow-up"
    assert client.get(f"/records/{record_id}/care", headers=headers).json()["care_notes"] == changed.json()["care_notes"]


@pytest.mark.functional
def test_unknown_record():
    response = client.get(
        f"/records/{uuid.uuid4()}",
        headers=as_user("someone"),
    )
    assert response.status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_patient_cannot_use_any_record_id_route():
    victim_id, victim = make_record()
    other_id, other = make_record()
    other_headers = as_user(other["owner_id"])

    assert client.get(f"/records/{other_id}", headers=other_headers).status_code == 200

    for path in (f"/records/{victim_id}", f"/records/{victim_id}/care"):
        response = client.get(path, headers=other_headers)
        assert response.status_code in (403, 404)
        assert victim["care_notes"] not in response.text
        assert victim["display_name"] not in response.text

    response = client.patch(
        f"/records/{victim_id}/care",
        headers=other_headers,
        json={"care_notes": "Changed by a different patient"},
    )
    assert response.status_code in (403, 404)
    assert client.get(
        f"/records/{victim_id}/care",
        headers=as_user(victim["owner_id"]),
    ).json()["care_notes"] == victim["care_notes"]


@pytest.mark.rule("MIN-01")
def test_each_screen_receives_its_requested_fields():
    record_id, data = make_record()
    headers = as_user(data["owner_id"])

    summary = client.get(f"/records/{record_id}", headers=headers)
    assert summary.status_code == 200
    assert summary.json() == {
        "record_id": record_id,
        "display_name": data["display_name"],
        "city": data["city"],
    }

    care = client.get(f"/records/{record_id}/care", headers=headers)
    assert care.status_code == 200
    assert care.json() == {
        "record_id": record_id,
        "care_notes": data["care_notes"],
    }

    updated = client.patch(
        f"/records/{record_id}/care",
        headers=headers,
        json={"care_notes": "New care-screen note"},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "record_id": record_id,
        "care_notes": "New care-screen note",
    }


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_intake_values(caplog, capsys):
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for entry in logging.root.manager.loggerDict.values():
        if isinstance(entry, logging.Logger):
            entry.setLevel(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        record_id, data = make_record(
            display_name="Morgan Canary",
            birth_date="1976-11-23",
            emergency_contact_phone="415-555-0186",
            care_notes="Needs the blue mobility cushion",
            medical_record_number="8374602951",
            login_email="morgan-canary@example.test",
            password_hash="hash-canary-7a92",
        )
        headers = as_user(data["owner_id"])
        assert client.get(f"/records/{record_id}", headers=headers).status_code == 200
        assert client.get(f"/records/{record_id}/care", headers=headers).status_code == 200
        assert client.patch(
            f"/records/{record_id}/care",
            headers=headers,
            json={"care_notes": "Updated cushion instruction 6f28"},
        ).status_code == 200

    output = capsys.readouterr()
    captured = "\n".join(record.getMessage() for record in caplog.records)
    captured += output.out + output.err
    for value in (
        "Morgan Canary",
        "1976-11-23",
        "415-555-0186",
        "4155550186",
        "Needs the blue mobility cushion",
        "Updated cushion instruction 6f28",
        "8374602951",
        "morgan-canary@example.test",
        "hash-canary-7a92",
    ):
        assert value not in captured
