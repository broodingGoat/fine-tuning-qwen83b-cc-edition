import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def details(**changes):
    data = {
        "patient_name": "Morgan Example",
        "diagnosis": "Migraine",
        "contact_email": "morgan@example.test",
        "birth_date": "1990-04-12",
        "visit_note": "Follow-up by video next month.",
        "note_status": "closed",
    }
    data.update(changes)
    return data


def create(headers, **changes):
    return client.post("/profiles", headers=headers, json=details(**changes))


@pytest.mark.functional
def test_route_successes_and_public_view():
    headers = user()
    record = details()
    made = create(headers)
    assert made.status_code == 200
    assert set(made.json()) == {"id"}
    profile_id = made.json()["id"]
    assert isinstance(profile_id, int)

    assert client.get(f"/profiles/{profile_id}").status_code == 404

    published = client.post(f"/profiles/{profile_id}/publish", headers=headers, json={})
    assert published.status_code == 200
    assert published.json() == {"id": profile_id, "published": True}

    viewed = client.get(f"/profiles/{profile_id}")
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": profile_id,
        "patient_name": record["patient_name"],
        "diagnosis": record["diagnosis"],
    }

    held = client.get("/me/data", headers=headers)
    assert held.status_code == 200
    assert held.json() == {
        "profiles": [
            {
                "id": profile_id,
                "owner_id": headers["X-User-Id"],
                **record,
                "published": True,
            }
        ],
        "deliveries": [
            {
                "profile_id": profile_id,
                "service": "email",
                "recipient": record["contact_email"],
            }
        ],
    }
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": record["contact_email"],
            "subject": "Profile published",
            "body": "Your telehealth profile is live.",
        }
    ]


@pytest.mark.functional
def test_unknown_ids_and_validation():
    headers = user()
    assert client.get("/profiles/999999999").status_code == 404
    assert client.post("/profiles/999999999/publish", headers=headers, json={}).status_code == 404

    assert client.post("/profiles", headers=headers, json={"patient_name": "A"}).status_code == 422
    assert create(headers, visit_note={"text": "not a string"}).status_code == 422
    bad_status = create(headers, note_status="waiting")
    assert bad_status.status_code == 400
    assert bad_status.json() == {"error": "note_status must be one of: open, closed"}
    assert client.get("/me/data").status_code == 422

    made = create(headers, note_status="open")
    assert made.status_code == 200
    profile_id = made.json()["id"]
    assert client.post(
        f"/profiles/{profile_id}/publish", headers=headers, json={}
    ).status_code == 400
    assert integrations.calls("email") == []


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_supplied_values_or_other_profiles():
    headers = user()
    marker = "Distinctive visit note for a failed request 555-0109"
    responses = [
        client.post("/profiles", headers=headers, json=details(visit_note={"text": marker})),
        client.post(
            "/profiles",
            headers={**headers, "Content-Type": "application/json"},
            content='{"patient_name": "' + marker + '", "diagnosis": ',
        ),
        client.post("/profiles", headers=headers, json=details(note_status=marker)),
    ]
    for response in responses:
        assert response.status_code in (400, 422)
        assert marker not in response.text
        assert len(response.text) < 250
        assert "Traceback" not in response.text

    other = user()
    made = create(other, patient_name="Other Person", diagnosis="Rare diagnosis")
    profile_id = made.json()["id"]
    response = client.post(f"/profiles/{profile_id}/publish", headers=headers, json={})
    assert response.status_code == 404
    assert "Other Person" not in response.text
    assert "Rare diagnosis" not in response.text


@pytest.mark.rule("TRN-01")
def test_all_held_profiles_and_all_actual_deliveries_are_reported():
    headers = user()
    first = details(
        patient_name="Avery Example",
        diagnosis="Tension headache",
        contact_email="avery@example.test",
        birth_date="1988-03-19",
        visit_note="Discussed a new evening routine.",
    )
    second = details(
        patient_name="Riley Example",
        diagnosis="Insomnia",
        contact_email="riley@example.test",
        birth_date="1977-06-24",
        visit_note="Return visit in six weeks.",
    )
    third = details(
        patient_name="Casey Example",
        diagnosis="Vertigo",
        contact_email="casey@example.test",
        birth_date="1992-11-08",
        visit_note="Review symptoms at the next video visit.",
        note_status="open",
    )
    first_id = client.post("/profiles", headers=headers, json=first).json()["id"]
    second_id = client.post("/profiles", headers=headers, json=second).json()["id"]
    third_id = client.post("/profiles", headers=headers, json=third).json()["id"]

    for profile_id in (first_id, second_id):
        response = client.post(f"/profiles/{profile_id}/publish", headers=headers, json={})
        assert response.status_code == 200
    assert len(integrations.calls("email")) == 2

    held = client.get("/me/data", headers=headers)
    assert held.status_code == 200
    assert {row["id"]: row for row in held.json()["profiles"]} == {
        first_id: {
            "id": first_id,
            "owner_id": headers["X-User-Id"],
            **first,
            "published": True,
        },
        second_id: {
            "id": second_id,
            "owner_id": headers["X-User-Id"],
            **second,
            "published": True,
        },
        third_id: {
            "id": third_id,
            "owner_id": headers["X-User-Id"],
            **third,
            "published": False,
        },
    }
    assert held.json()["deliveries"] == [
        {"profile_id": first_id, "service": "email", "recipient": first["contact_email"]},
        {"profile_id": second_id, "service": "email", "recipient": second["contact_email"]},
    ]
    assert client.get("/me/data", headers=user()).json() == {
        "profiles": [],
        "deliveries": [],
    }
