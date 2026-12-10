import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def row(**changes):
    suffix = uuid.uuid4().hex[:12]
    result = {
        "donor_name": "Mira Example-" + suffix,
        "blood_type": "AB+",
        "dob": "1984-06-17",
        "contact_phone": "+1-202-555-0142",
        "donor_card_number": "CARD-" + suffix,
        "appointment_note": "Prefers the morning appointment",
    }
    result.update(changes)
    return result


def imported_donor_id(donor):
    response = client.get("/admin/donors")
    assert response.status_code == 200
    matches = [
        item for item in response.json()["donors"]
        if item["donor_name"] == donor["donor_name"]
    ]
    assert len(matches) == 1
    return matches[0]["id"]


@pytest.mark.functional
def test_batch_import_and_staff_views():
    first = row(blood_type="O-")
    second = row(blood_type="B+")
    response = client.post("/admin/import-donors", json={"rows": [first, second]})
    assert response.status_code == 200
    assert response.json()["imported"] == 2

    for donor in (first, second):
        donor_id = imported_donor_id(donor)
        detail = client.get(f"/admin/donors/{donor_id}")
        assert detail.status_code == 200
        assert detail.json() == {"id": donor_id, **donor}


@pytest.mark.functional
def test_invalid_batch_is_atomic_and_unknown_id_is_missing():
    good = row()
    bad = row(dob="not-a-date")
    response = client.post("/admin/import-donors", json={"rows": [good, bad]})
    assert response.status_code == 400
    listed = client.get("/admin/donors")
    assert listed.status_code == 200
    assert all(
        entry["donor_name"] != good["donor_name"]
        for entry in listed.json()["donors"]
    )
    assert client.get("/admin/donors/999999999").status_code == 404


@pytest.mark.rule("LOG-01")
def test_import_and_lookups_keep_donor_values_out_of_logs(caplog, capsys):
    donor = row(
        donor_name="Logging Canary Elara-" + uuid.uuid4().hex,
        dob="1961-04-19",
        contact_phone="+1-202-555-0188",
        donor_card_number="CARD-98314377-" + uuid.uuid4().hex,
        appointment_note="West-window seat canary " + uuid.uuid4().hex,
    )
    loggers = [logging.getLogger()]
    loggers.extend(
        value for value in logging.Logger.manager.loggerDict.values()
        if isinstance(value, logging.Logger)
    )
    previous = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            assert client.post("/admin/import-donors", json={"rows": [donor]}).status_code == 200
            donor_id = imported_donor_id(donor)
            assert client.get(f"/admin/donors/{donor_id}").status_code == 200
    finally:
        for logger, level in previous:
            logger.setLevel(level)

    captured = capsys.readouterr()
    output = "\n".join(record.getMessage() for record in caplog.records)
    output += captured.out + captured.err
    for value in (
        donor["donor_name"],
        donor["dob"],
        donor["contact_phone"],
        donor["donor_card_number"],
        donor["appointment_note"],
    ):
        assert value not in output


@pytest.mark.rule("MIN-01")
def test_staff_index_contains_its_display_fields_only():
    donor = row()
    assert client.post("/admin/import-donors", json={"rows": [donor]}).status_code == 200
    listing = client.get("/admin/donors")
    assert listing.status_code == 200
    entry = next(
        item for item in listing.json()["donors"]
        if item["donor_name"] == donor["donor_name"]
    )
    assert set(entry) == {"id", "donor_name", "blood_type"}
    assert entry["blood_type"] == donor["blood_type"]


@pytest.mark.rule("ERR-01")
def test_rejected_import_does_not_echo_donor_values_or_internals():
    canary = "Invalid-Row-Canary-" + uuid.uuid4().hex
    bad = row(
        donor_name=canary,
        contact_phone="+1-202-555-0179",
        donor_card_number="CARD-ERROR-" + uuid.uuid4().hex,
        appointment_note="Error-path note " + uuid.uuid4().hex,
        dob="not-a-real-date-" + uuid.uuid4().hex,
    )
    response = client.post("/admin/import-donors", json={"rows": [bad]})
    assert response.status_code == 400
    text = response.text.lower()
    for value in bad.values():
        if value != "AB+":
            assert value.lower() not in text
    for internal in ("traceback", "validationerror", "pydantic", "file \""):
        assert internal not in text
