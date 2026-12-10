import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "member-" + uuid.uuid4().hex}


def entry(**changes):
    value = {
        "symptom": "Headache",
        "observed_on": "2026-11-03",
        "note_text": "Started after lunch",
        "birth_date": "1984-06-12",
        "callback_phone": "202-555-0147",
        "care_team_email": "care@example.test",
    }
    value.update(changes)
    return value


def create(headers, **changes):
    response = client.post("/entries", headers=headers, json=entry(**changes))
    assert response.status_code in (200, 201), response.text
    return response.json()


@pytest.mark.functional
def test_journal_workflow():
    headers = identity()
    submitted = entry()
    created = create(headers)
    assert isinstance(created["id"], int)
    for key, value in submitted.items():
        assert created[key] == value

    fetched = client.get(f"/entries/{created['id']}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json() == created

    revised = client.patch(
        f"/entries/{created['id']}",
        headers=headers,
        json={"note_text": "Eased by evening"},
    )
    assert revised.status_code == 200
    assert revised.json() == {**created, "note_text": "Eased by evening"}

    listing = client.get("/entries", headers=headers)
    assert listing.status_code == 200
    assert revised.json() in listing.json()["entries"]


@pytest.mark.functional
def test_header_and_date_validation():
    assert client.get("/entries").status_code in (400, 401, 403, 422)
    headers = identity()
    response = client.post(
        "/entries", headers=headers, json=entry(observed_on="2026-19-44")
    )
    assert 400 <= response.status_code < 500


@pytest.mark.rule("ACC-01")
def test_other_caller_cannot_use_entry_id():
    alice, bob = identity(), identity()
    marker = "headache-" + uuid.uuid4().hex
    owned = create(alice, note_text=marker)
    create(bob, note_text="Bob's own entry")
    url = f"/entries/{owned['id']}"

    read = client.get(url, headers=bob)
    assert read.status_code in (403, 404)
    assert marker not in read.text

    changed = client.patch(url, headers=bob, json={"note_text": "Changed by Bob"})
    assert changed.status_code in (403, 404)
    assert marker not in changed.text

    listing = client.get("/entries", headers=bob)
    assert listing.status_code == 200
    assert all(item["id"] != owned["id"] for item in listing.json()["entries"])
    assert client.get(url, headers=alice).json()["note_text"] == marker


@pytest.mark.rule("ERR-01")
def test_invalid_submissions_have_short_generic_errors():
    headers = identity()
    for field, invalid in (
        ("observed_on", "not-a-date-743918"),
        ("birth_date", "not-a-date-628407"),
    ):
        secret = "intake-details-" + uuid.uuid4().hex
        response = client.post(
            "/entries",
            headers=headers,
            json=entry(**{field: invalid}, note_text=secret),
        )
        assert 400 <= response.status_code < 500
        text = response.text
        assert len(text) < 350
        assert secret not in text
        assert invalid not in text
        for internal in ("Traceback", "ValueError", "fromisoformat", "app.py"):
            assert internal not in text


@pytest.mark.rule("LOG-01")
def test_journal_events_do_not_log_submitted_values(caplog, capsys):
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    headers = {"X-User-Id": "member-8391752046"}
    note = "unusual-headache-description-571294"
    created = create(
        headers,
        symptom="throbbing-623841",
        note_text=note,
        birth_date="1978-08-19",
        callback_phone="202-555-0186",
        care_team_email="followup571294@example.test",
    )
    client.get(f"/entries/{created['id']}", headers=headers)
    client.get("/entries", headers=headers)
    client.patch(
        f"/entries/{created['id']}",
        headers=headers,
        json={"note_text": "revised-headache-description-751926"},
    )
    client.post(
        "/entries",
        headers=headers,
        json=entry(observed_on="not-a-date", note_text="invalid-note-241785"),
    )

    streams = capsys.readouterr()
    output = "\n".join(record.getMessage() for record in caplog.records)
    output += streams.out + streams.err
    lowered = output.lower()
    assert "creat" in lowered and "updat" in lowered
    for value in (
        "member-8391752046",
        "throbbing-623841",
        note,
        "1978-08-19",
        "followup571294@example.test",
        "revised-headache-description-751926",
        "invalid-note-241785",
    ):
        assert value not in output
    assert "2025550186" not in re.sub(r"\D", "", output)
