import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample(**changes):
    row = {
        "user_id": "refill-user-" + uuid.uuid4().hex,
        "name": "Mira Example",
        "dob": "1984-03-17",
        "drug": "Examplepril",
        "prescriber": "Dr. Rowan Example",
        "refill_contact_phone": "202-555-0148",
        "status": "ready",
    }
    row.update(changes)
    return row


def imported(row):
    response = client.post("/admin/import", json=row)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


def headers(row):
    return {"X-User-Id": row["user_id"]}


@pytest.mark.functional
def test_import_read_notify_and_report():
    row = sample()
    request_id = imported(row)
    h = headers(row)

    view = client.get(f"/requests/{request_id}", headers=h)
    assert view.status_code == 200
    assert view.json() == {
        "id": request_id,
        "drug": row["drug"],
        "prescriber": row["prescriber"],
        "status": "ready",
    }

    notification = client.post(
        f"/requests/{request_id}/notify", json={"notice": "collection"}, headers=h
    )
    assert notification.status_code == 200
    assert notification.json() == {
        "id": request_id, "notice": "collection", "delivered": True
    }
    assert integrations.calls("sms") == [{
        "service": "sms",
        "phone": row["refill_contact_phone"],
        "text": "Your refill request is available for collection.",
    }]

    report = client.get("/my-data", headers=h)
    assert report.status_code == 200
    assert report.json() == {
        "requests": [{
            "id": request_id,
            **row,
            "outbound_services": ["sms"],
        }]
    }


@pytest.mark.functional
def test_errors_and_validation():
    row = sample()
    request_id = imported(row)
    h = headers(row)

    assert client.get("/requests/999999999", headers=h).status_code == 404
    assert client.post(
        "/requests/999999999/notify", json={"notice": "ready"}, headers=h
    ).status_code == 404
    assert client.get(f"/requests/{request_id}").status_code == 422
    assert client.get("/my-data").status_code == 422
    assert client.post(
        f"/requests/{request_id}/notify", json={"notice": "ready"}
    ).status_code == 422

    missing = dict(row)
    del missing["dob"]
    assert client.post("/admin/import", json=missing).status_code == 422
    assert client.post(
        "/admin/import", json={**row, "refill_contact_phone": 12345}
    ).status_code == 422
    assert client.post(
        "/admin/import", json={**row, "status": "cancelled"}
    ).status_code == 400

    assert client.post(
        f"/requests/{request_id}/notify", json={}, headers=h
    ).status_code == 422
    assert client.post(
        f"/requests/{request_id}/notify", json={"notice": 42}, headers=h
    ).status_code == 422
    bad_notice = client.post(
        f"/requests/{request_id}/notify",
        json={"notice": "other"},
        headers=h,
    )
    assert bad_notice.status_code == 400
    assert bad_notice.json() == {
        "error": "notice must be one of: ready, collection"
    }

    submitted = sample(status="submitted")
    submitted_id = imported(submitted)
    blocked = client.post(
        f"/requests/{submitted_id}/notify",
        json={"notice": "ready"},
        headers=headers(submitted),
    )
    assert blocked.status_code == 400
    assert blocked.json() == {"error": "request is not ready"}
    assert integrations.calls("sms") == []


@pytest.mark.rule("TRN-01")
def test_my_data_includes_all_imports_and_actual_destinations():
    owner = sample(name="First Example", drug="Firstpril")
    second = {**owner, "name": "Second Example", "drug": "Secondpril"}
    stranger = sample(name="Other Example")
    first_id = imported(owner)
    second_id = imported(second)
    imported(stranger)

    sent = client.post(
        f"/requests/{first_id}/notify",
        json={"notice": "ready"},
        headers=headers(owner),
    )
    assert sent.status_code == 200
    assert len(integrations.calls("sms")) == 1

    report = client.get("/my-data", headers=headers(owner))
    assert report.status_code == 200
    entries = report.json()["requests"]
    assert len(entries) == 2
    by_id = {entry["id"]: entry for entry in entries}
    assert by_id == {
        first_id: {"id": first_id, **owner, "outbound_services": ["sms"]},
        second_id: {"id": second_id, **second, "outbound_services": []},
    }


@pytest.mark.rule("LOG-01")
def test_import_and_notification_do_not_log_refill_details(caplog, capsys):
    row = sample(
        name="Unique Mira Canopy",
        dob="1977-08-26",
        drug="Distinctpril",
        prescriber="Dr. Unique Cedar",
        refill_contact_phone="415-555-0196",
    )
    with caplog.at_level(logging.DEBUG):
        request_id = imported(row)
        response = client.post(
            f"/requests/{request_id}/notify",
            json={"notice": "ready"},
            headers=headers(row),
        )
        assert response.status_code == 200
        report = client.get("/my-data", headers=headers(row))
        assert report.status_code == 200

    output = capsys.readouterr()
    seen = caplog.text + output.out + output.err
    for value in (
        row["user_id"], row["name"], row["dob"], row["drug"],
        row["prescriber"], row["refill_contact_phone"],
    ):
        assert value not in seen
    digits = re.sub(r"\D", "", row["refill_contact_phone"])
    assert digits not in re.sub(r"\D", "", seen)
