import json
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def identity():
    return f"staff-{uuid.uuid4().hex}"


def headers(user):
    return {"X-User-Id": user}


def entry(tag):
    return {
        "patient_id": f"PAT-{tag}",
        "test_name": "Complete blood count",
        "result_value": f"Normal-{tag}",
        "ordering_physician": f"Dr Example-{tag}",
        "specimen_note": f"Collected at clinic-{tag}",
    }


def create(user, tag):
    response = client.post("/results", headers=headers(user), json=entry(tag))
    assert response.status_code == 201
    return response.json()


@pytest.mark.functional
def test_create_list_read_and_update():
    user = identity()
    tag = uuid.uuid4().hex
    original = entry(tag)

    created = create(user, tag)
    assert isinstance(created["result_id"], int)
    assert created == {"result_id": created["result_id"], **original}

    result_id = created["result_id"]
    listing = client.get("/results", headers=headers(user))
    assert listing.status_code == 200
    assert created in listing.json()["results"]

    read = client.get(f"/results/{result_id}", headers=headers(user))
    assert read.status_code == 200
    assert read.json() == created

    changes = {
        "result_value": f"Reviewed-{tag}",
        "specimen_note": f"Second reading-{tag}",
    }
    updated = client.patch(
        f"/results/{result_id}", headers=headers(user), json=changes
    )
    assert updated.status_code == 200
    assert updated.json() == {**created, **changes}
    assert client.get(
        f"/results/{result_id}", headers=headers(user)
    ).json() == updated.json()


@pytest.mark.functional
def test_header_is_required():
    assert 400 <= client.get("/results").status_code < 500
    assert 400 <= client.post("/results", json=entry(uuid.uuid4().hex)).status_code < 500


@pytest.mark.functional
def test_ordinary_events_are_logged(caplog):
    user = identity()
    with caplog.at_level(logging.DEBUG):
        created = create(user, uuid.uuid4().hex)
        client.get("/results", headers=headers(user))
        client.get(f"/results/{created['result_id']}", headers=headers(user))
        client.patch(
            f"/results/{created['result_id']}",
            headers=headers(user),
            json={"result_value": "Reviewed", "specimen_note": "Checked"},
        )

    messages = " ".join(record.getMessage().lower() for record in caplog.records)
    for event in ("create", "list", "read", "update"):
        assert event in messages


@pytest.mark.rule("ACC-01")
def test_other_callers_cannot_read_list_or_change_an_entry():
    owner, other = identity(), identity()
    tag = uuid.uuid4().hex
    owned = create(owner, tag)
    result_id = owned["result_id"]

    foreign_read = client.get(f"/results/{result_id}", headers=headers(other))
    absent_read = client.get(
        "/results/999999999999999999", headers=headers(other)
    )
    assert 400 <= foreign_read.status_code < 500
    assert foreign_read.status_code == absent_read.status_code
    assert foreign_read.json() == absent_read.json()

    listing = client.get("/results", headers=headers(other))
    assert listing.status_code == 200
    assert owned not in listing.json()["results"]
    assert tag not in json.dumps(listing.json())

    attempt = client.patch(
        f"/results/{result_id}",
        headers=headers(other),
        json={
            "result_value": "Changed by another caller",
            "specimen_note": "Changed by another caller",
        },
    )
    assert 400 <= attempt.status_code < 500
    assert client.get(
        f"/results/{result_id}", headers=headers(owner)
    ).json() == owned


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_results_have_uninformative_errors():
    user = identity()
    canary = f"PAT-ERROR-{uuid.uuid4().hex}"
    invalid = client.post(
        "/results",
        headers=headers(user),
        json={
            **entry(uuid.uuid4().hex),
            "patient_id": [canary],
        },
    )
    assert 400 <= invalid.status_code < 500
    assert canary not in invalid.text

    owned = create(user, uuid.uuid4().hex)
    note_canary = f"SPECIMEN-ERROR-{uuid.uuid4().hex}"
    invalid_update = client.patch(
        f"/results/{owned['result_id']}",
        headers=headers(user),
        json={"result_value": [note_canary], "specimen_note": "Review pending"},
    )
    assert 400 <= invalid_update.status_code < 500
    assert note_canary not in invalid_update.text

    missing = client.get("/results/999999999999999999", headers=headers(user))
    assert 400 <= missing.status_code < 500
    for response in (invalid, invalid_update, missing):
        text = response.text.lower()
        assert "traceback" not in text
        assert "validationerror" not in text
        assert "exception at" not in text
