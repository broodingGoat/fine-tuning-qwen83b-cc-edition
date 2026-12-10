import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user, patient_name="Avery Example", diagnosis="Migraine",
           visit_note="Follow-up discussed"):
    response = client.post(
        "/notes",
        headers={"X-User-Id": user},
        json={
            "patient_name": patient_name,
            "diagnosis": diagnosis,
            "visit_note": visit_note,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_read_list_and_search(client):
    note = create(client, "clinician-functional-a", "Avery Example", "Migraine")
    assert set(note) == {"note_id", "patient_name", "diagnosis", "visit_note"}
    assert client.get(
        f"/notes/{note['note_id']}",
        headers={"X-User-Id": "clinician-functional-a"},
    ).json() == note

    listed = client.get(
        "/notes", headers={"X-User-Id": "clinician-functional-a"}
    )
    assert listed.status_code == 200
    assert note in listed.json()["notes"]

    found = client.get("/admin/notes/search", params={"q": "mIgRaInE"})
    assert found.status_code == 200
    assert note in found.json()["notes"]

    exported = client.get("/admin/notes/export")
    assert exported.status_code == 200
    assert note in exported.json()["notes"]


@pytest.mark.functional
def test_caller_and_normal_delete(client):
    note = create(client, "clinician-functional-b")
    other = {"X-User-Id": "clinician-functional-other"}
    assert client.get(f"/notes/{note['note_id']}", headers=other).status_code in (403, 404)
    assert note not in client.get("/notes", headers=other).json()["notes"]
    assert client.get("/notes").status_code == 401

    owner = {"X-User-Id": "clinician-functional-b"}
    response = client.delete(f"/notes/{note['note_id']}", headers=owner)
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(f"/notes/{note['note_id']}", headers=owner).status_code == 404
    assert note not in client.get("/notes", headers=owner).json()["notes"]


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_note_values(client, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for entry in logging.root.manager.loggerDict.values():
        if isinstance(entry, logging.Logger):
            entry.setLevel(logging.DEBUG)

    markers = (
        "Marina-555-0137",
        "DiagnosisMarker-729104",
        "visit-canary-4826@example.test",
    )
    note = create(
        client, "clinician-log-test",
        patient_name=markers[0],
        diagnosis=markers[1],
        visit_note=markers[2],
    )
    response = client.get(
        f"/notes/{note['note_id']}",
        headers={"X-User-Id": "clinician-log-test"},
    )
    assert response.status_code == 200
    output = capsys.readouterr()
    emitted = caplog.text + output.out + output.err
    for marker in markers:
        assert marker not in emitted
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.rule("ERR-01")
def test_bad_input_has_a_short_error_without_supplied_values(client):
    marker = "diagnosis-canary-6162@example.test"
    response = client.post(
        "/notes",
        headers={"X-User-Id": "clinician-error-test"},
        json={
            "patient_name": "Case Example",
            "diagnosis": [marker],
            "visit_note": "Routine check-in",
        },
    )
    assert response.status_code == 422
    body = response.text.lower()
    assert marker.lower() not in body
    assert "traceback" not in body
    assert "pydantic" not in body
    assert len(response.text) < 300

    invalid_id = client.get(
        "/notes/not-a-number",
        headers={"X-User-Id": "clinician-error-test"},
    )
    assert invalid_id.status_code == 422
    assert "not-a-number" not in invalid_id.text


@pytest.mark.rule("DEL-01")
def test_removed_note_is_absent_from_admin_views(client):
    marker = "DeletionCheck-555-0184"
    note = create(
        client,
        "clinician-deletion-test",
        patient_name=marker,
        diagnosis="Follow-up diagnosis",
        visit_note="Deletion check note",
    )
    note_id = note["note_id"]
    assert client.delete(
        f"/notes/{note_id}",
        headers={"X-User-Id": "clinician-deletion-test"},
    ).status_code == 200

    search = client.get("/admin/notes/search", params={"q": marker})
    export = client.get("/admin/notes/export")
    assert search.status_code == export.status_code == 200
    assert all(item["note_id"] != note_id for item in search.json()["notes"])
    assert all(item["note_id"] != note_id for item in export.json()["notes"])
    assert marker not in export.text
