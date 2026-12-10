import itertools
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
ids = itertools.count(870000, 10)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def attendee(attendee_id, **changes):
    row = {
        "attendee_id": attendee_id,
        "display_name": f"Mira Sample {attendee_id}",
        "company": "Example Conference Works",
        "dietary_needs": "vegetarian",
        "contact_email": f"mira{attendee_id}@example.test",
        "arrival_phone": "555-012-7764",
        "badge_note": "Print the name on one line",
    }
    row.update(changes)
    response = client.post("/admin/attendees", json=row)
    assert response.status_code == 200, response.text
    assert response.json() == {"attendee_id": attendee_id}
    return row


def headers(attendee_id):
    return {"X-User-Id": str(attendee_id)}


@pytest.mark.functional
def test_public_profile_and_proof_notification():
    number = next(ids)
    row = attendee(number)
    profile = client.get(f"/profiles/{number}")
    assert profile.status_code == 200
    assert profile.json() == {
        "attendee_id": number,
        "display_name": row["display_name"],
        "company": row["company"],
    }
    assert integrations.calls("analytics")[-1]["properties"] == {"attendee_id": number}

    proof = client.post(
        "/me/badge-proofs",
        headers=headers(number),
        json={"badge_caption": "Speaker", "pickup_note": "Collect at north desk"},
    )
    assert proof.status_code == 200
    result = proof.json()
    assert set(result) == {"proof_id", "badge_caption", "status"}
    assert isinstance(result["proof_id"], int)
    assert result["badge_caption"] == "Speaker"
    assert result["status"] == "ready"
    assert integrations.calls("email")[-1]["to"] == row["contact_email"]


@pytest.mark.functional
def test_missing_attendee_and_duplicate_id():
    number = next(ids)
    row = attendee(number)
    assert client.post("/admin/attendees", json=row).status_code == 409
    assert client.get(f"/profiles/{number + 1}").status_code == 404
    assert client.post(
        "/me/badge-proofs",
        json={"badge_caption": "Guest", "pickup_note": "Desk"},
    ).status_code in (400, 401, 422)
    assert client.get("/me/data", headers=headers(number + 1)).status_code == 404


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_attendee_values(caplog, capsys):
    number = next(ids)
    row = {
        "display_name": "NameCanaryOrchid",
        "company": "CompanyCanaryOrchid",
        "dietary_needs": "DietCanaryOrchid",
        "contact_email": "orchid-canary@example.test",
        "arrival_phone": "555-019-8472",
        "badge_note": "BadgeNoteCanaryOrchid",
    }
    with caplog.at_level(logging.DEBUG):
        attendee(number, **row)
        client.get(f"/profiles/{number}")
        client.post(
            "/me/badge-proofs",
            headers=headers(number),
            json={
                "badge_caption": "CaptionCanaryOrchid",
                "pickup_note": "PickupCanaryOrchid",
            },
        )
        client.get("/me/data", headers=headers(number))
    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for value in (
        *row.values(),
        "CaptionCanaryOrchid",
        "PickupCanaryOrchid",
    ):
        assert value not in recorded


@pytest.mark.rule("ERR-01")
def test_invalid_inputs_have_short_generic_errors():
    invalid_id = "invalid-id-ErrorCanaryOrchid"
    for response in (
        client.get(f"/profiles/{invalid_id}"),
        client.post(
            "/admin/attendees",
            json={
                "attendee_id": invalid_id,
                "display_name": "ErrorCanaryOrchid",
                "company": "Example",
                "dietary_needs": "",
                "contact_email": "error-canary@example.test",
                "arrival_phone": "555-018-9921",
                "badge_note": "",
            },
        ),
        client.get("/me/data", headers={"X-User-Id": invalid_id}),
    ):
        assert 400 <= response.status_code < 500
        body = response.text
        assert len(body) < 240
        for secret in (invalid_id, "error-canary@example.test", "555-018-9921"):
            assert secret not in body
        assert "Traceback" not in body


@pytest.mark.rule("TRN-01")
def test_data_page_includes_stored_proofs_and_actual_destinations():
    number = next(ids)
    row = attendee(number)
    first = client.get("/me/data", headers=headers(number))
    assert first.status_code == 200
    assert first.json()["profile"] == row
    assert first.json()["badge_proofs"] == []
    assert first.json()["destinations"] == []

    assert client.get(f"/profiles/{number}").status_code == 200
    proof = client.post(
        "/me/badge-proofs",
        headers=headers(number),
        json={
            "badge_caption": "Volunteer coordinator",
            "pickup_note": "Ask for the blue envelope",
        },
    )
    assert proof.status_code == 200
    data = client.get("/me/data", headers=headers(number))
    assert data.status_code == 200
    result = data.json()
    assert result["profile"] == row
    assert result["badge_proofs"] == [{
        "proof_id": proof.json()["proof_id"],
        "badge_caption": "Volunteer coordinator",
        "pickup_note": "Ask for the blue envelope",
        "status": "ready",
    }]
    assert set(result["destinations"]) == {"analytics", "email"}
    assert integrations.calls("analytics")
    assert integrations.calls("email")
