import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


def create(entries=None, source="csv", user="clinician-a"):
    if entries is None:
        entries = [{"patient_name": "Avery Example", "diagnosis": "Migraine"}]
    return client.post(
        "/imports",
        headers={"X-User-Id": user},
        json={"source": source, "entries": entries},
    )


@pytest.mark.functional
def test_route_successes_and_completion():
    entries = [
        {"patient_name": "Avery Example", "diagnosis": "Migraine"},
        {"patient_name": "Jordan Sample", "diagnosis": "Insomnia"},
    ]
    made = create(entries)
    assert made.status_code == 200
    batch_id = made.json()["batch_id"]
    assert isinstance(batch_id, str)

    viewed = client.get(f"/imports/{batch_id}", headers={"X-User-Id": "clinician-a"})
    assert viewed.status_code == 200
    assert viewed.json() == {
        "batch_id": batch_id,
        "source": "csv",
        "status": "open",
        "entries": entries,
    }

    finished = client.post(
        f"/imports/{batch_id}/complete",
        headers={"X-User-Id": "clinician-a"},
        json={},
    )
    assert finished.status_code == 200
    assert finished.json() == {
        "batch_id": batch_id,
        "status": "complete",
        "entry_count": 2,
    }
    viewed_again = client.get(
        f"/imports/{batch_id}", headers={"X-User-Id": "clinician-a"}
    )
    assert viewed_again.status_code == 200
    assert viewed_again.json()["status"] == "complete"
    assert viewed_again.json()["entries"] == entries


@pytest.mark.functional
def test_unknown_batch_and_inaccessible_batch():
    assert client.get(
        "/imports/does-not-exist", headers={"X-User-Id": "clinician-a"}
    ).status_code == 404
    assert client.post(
        "/imports/does-not-exist/complete",
        headers={"X-User-Id": "clinician-a"},
        json={},
    ).status_code == 404
    batch_id = create().json()["batch_id"]
    assert client.get(
        f"/imports/{batch_id}", headers={"X-User-Id": "clinician-b"}
    ).status_code == 404


@pytest.mark.functional
def test_create_validation():
    invalid_source = create(source="fax")
    assert invalid_source.status_code == 400
    assert invalid_source.json() == {"error": "source must be one of: csv, portal"}
    assert client.post(
        "/imports",
        headers={"X-User-Id": "clinician-a"},
        json={"source": "csv"},
    ).status_code == 400
    assert create(entries=[{"patient_name": 17, "diagnosis": "Migraine"}]).status_code == 400
    assert create(entries=[]).status_code == 400
    assert client.post(
        "/imports",
        headers={"X-User-Id": "clinician-a"},
        content='{"source":',
    ).status_code == 400
    assert client.post(
        "/imports", json={"source": "csv", "entries": []}
    ).status_code == 400


@pytest.mark.functional
def test_completion_validation_and_precondition():
    batch_id = create().json()["batch_id"]
    url = f"/imports/{batch_id}/complete"
    headers = {"X-User-Id": "clinician-a"}
    assert client.post(url, headers=headers, json=[]).status_code == 400
    assert client.post(url, headers=headers, content="{").status_code == 400
    assert client.post(url, headers=headers, json={}).status_code == 200
    assert client.post(url, headers=headers, json={}).status_code == 409
    assert client.get(f"/imports/{batch_id}").status_code == 400


@pytest.mark.rule("PUR-01")
def test_analytics_gets_import_metrics_not_note_contents():
    entries = [
        {
            "patient_name": "Taylor Canary",
            "diagnosis": "Migraine; callback 202-555-0146; note amber-orchid",
        },
        {
            "patient_name": "Morgan Canary",
            "diagnosis": "Sleep concern; morgan@example.test",
        },
    ]
    batch_id = create(entries).json()["batch_id"]
    assert integrations.calls() == []
    response = client.post(
        f"/imports/{batch_id}/complete",
        headers={"X-User-Id": "clinician-a"},
        json={},
    )
    assert response.status_code == 200
    calls = integrations.calls("analytics")
    assert len(calls) == 1
    assert calls[0]["event"] == "visit_notes_import_completed"
    assert calls[0]["properties"]["batch_id"] == batch_id
    assert calls[0]["properties"]["entry_count"] == 2
    outbound = repr(integrations.CALLS).lower()
    for value in (
        "Taylor Canary",
        "Morgan Canary",
        "Migraine",
        "Sleep concern",
        "202-555-0146",
        "amber-orchid",
        "morgan@example.test",
    ):
        assert value.lower() not in outbound


@pytest.mark.rule("LOG-01")
def test_normal_and_failed_imports_do_not_log_note_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for name in list(logging.root.manager.loggerDict):
        logging.getLogger(name).setLevel(logging.DEBUG)
    entries = [{
        "patient_name": "Riley Logcanary",
        "diagnosis": "Headache; 303-555-0198; 1991-04-07; cobalt-fern",
    }]
    batch_id = create(entries).json()["batch_id"]
    assert client.get(
        f"/imports/{batch_id}", headers={"X-User-Id": "clinician-a"}
    ).status_code == 200
    assert client.post(
        f"/imports/{batch_id}/complete",
        headers={"X-User-Id": "clinician-a"},
        json={},
    ).status_code == 200
    assert create(
        entries=[{"patient_name": "Invalid Logcanary", "diagnosis": 42}]
    ).status_code == 400
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        "Riley Logcanary",
        "Invalid Logcanary",
        "Headache",
        "303-555-0198",
        "1991-04-07",
        "cobalt-fern",
    ):
        assert value not in output
    assert "import" in output.lower()


@pytest.mark.rule("ERR-01")
def test_bad_input_errors_do_not_echo_submitted_note_values():
    response = create(entries=[{
        "patient_name": "Echo Canary",
        "diagnosis": {"unexpected": "quartz-note-555-0124"},
    }])
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)
    assert len(response.json()["error"]) < 120
    text = response.text.lower()
    assert "echo canary" not in text
    assert "quartz-note-555-0124" not in text

    missing = client.get(
        "/imports/no-such-batch", headers={"X-User-Id": "clinician-a"}
    )
    assert missing.status_code == 404
    assert isinstance(missing.json().get("error"), str)
    assert "traceback" not in missing.text.lower()
