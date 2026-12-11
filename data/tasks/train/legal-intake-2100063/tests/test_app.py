import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def headers():
    return {"X-User-Id": "user-" + uuid.uuid4().hex}


def intake_payload():
    return {
        "name": "Morgan Example",
        "case_type": "employment",
        "case_details": "Meeting on 1991-04-17; reference FILE-72841.",
        "contact_email": "morgan@example.test",
        "contact_phone": "202-555-0147",
    }


def create_and_submit(headers):
    created = client.post("/intakes", headers=headers, json=intake_payload())
    assert created.status_code == 200
    intake_id = created.json()["id"]
    submitted = client.post(f"/intakes/{intake_id}/submit", headers=headers, json={})
    assert submitted.status_code == 200
    return intake_id


@pytest.mark.functional
def test_route_successes(headers):
    assert client.get("/preferences/export_metrics", headers=headers).status_code == 200
    assert client.get("/preferences/export_metrics", headers=headers).json() == {"enabled": False}

    changed = client.put(
        "/preferences/export_metrics", headers=headers, json={"enabled": True}
    )
    assert changed.status_code == 200
    assert changed.json() == {"enabled": True}

    payload = intake_payload()
    created = client.post("/intakes", headers=headers, json=payload)
    assert created.status_code == 200
    assert set(created.json()) == {"id"}
    intake_id = created.json()["id"]

    submitted = client.post(f"/intakes/{intake_id}/submit", headers=headers, json={})
    assert submitted.status_code == 200
    assert submitted.json() == {"id": intake_id, "status": "submitted"}

    exported = client.post(
        "/exports", headers=headers, json={"intake_ids": [intake_id]}
    )
    assert exported.status_code == 200
    body = exported.json()
    assert set(body) == {"export_id", "rows"}
    assert body["rows"] == [{"id": intake_id, **payload, "status": "submitted"}]

    fetched = client.get(f"/exports/{body['export_id']}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json() == body
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "intakes_exported",
            "properties": {"count": 1},
        }
    ]


@pytest.mark.functional
def test_bad_inputs_and_preconditions(headers):
    assert client.post("/intakes", headers=headers, json={"name": "Only"}).status_code == 400
    assert client.post(
        "/intakes", headers=headers, json={**intake_payload(), "contact_phone": 123}
    ).status_code == 400
    invalid = client.post(
        "/intakes", headers=headers, json={**intake_payload(), "case_type": "other"}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid case_type"}

    assert client.post("/intakes/987654321/submit", headers=headers, json={}).status_code == 404
    assert client.get("/exports/987654321", headers=headers).status_code == 404
    assert client.post(
        "/exports", headers=headers, json={"intake_ids": [987654321]}
    ).status_code == 404
    assert client.post("/exports", headers=headers, json={"intake_ids": ["1"]}).status_code == 400
    assert client.post("/exports", headers=headers, json={}).status_code == 400
    assert client.put(
        "/preferences/export_metrics", headers=headers, json={"enabled": "yes"}
    ).status_code == 400

    created = client.post("/intakes", headers=headers, json=intake_payload())
    assert created.status_code == 200
    intake_id = created.json()["id"]
    assert client.post(
        "/exports", headers=headers, json={"intake_ids": [intake_id]}
    ).status_code == 409
    assert client.post(f"/intakes/{intake_id}/submit", headers=headers, json={}).status_code == 200
    assert client.post(f"/intakes/{intake_id}/submit", headers=headers, json={}).status_code == 409


@pytest.mark.rule("CON-01")
def test_export_metrics_need_current_yes(headers):
    intake_id = create_and_submit(headers)

    def export():
        response = client.post(
            "/exports", headers=headers, json={"intake_ids": [intake_id]}
        )
        assert response.status_code == 200

    export()
    assert integrations.calls("analytics") == []

    assert client.put(
        "/preferences/export_metrics", headers=headers, json={"enabled": True}
    ).status_code == 200
    assert client.get("/preferences/export_metrics", headers=headers).json() == {"enabled": True}
    export()
    assert len(integrations.calls("analytics")) == 1

    assert client.put(
        "/preferences/export_metrics", headers=headers, json={"enabled": False}
    ).status_code == 200
    assert client.get("/preferences/export_metrics", headers=headers).json() == {"enabled": False}
    export()
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_intake_values(headers, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger_name in list(logging.root.manager.loggerDict):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)

    payload = intake_payload()
    created = client.post("/intakes", headers=headers, json=payload)
    assert created.status_code == 200
    intake_id = created.json()["id"]
    assert client.post(f"/intakes/{intake_id}/submit", headers=headers, json={}).status_code == 200
    assert client.post(
        "/exports", headers=headers, json={"intake_ids": [intake_id]}
    ).status_code == 200

    output = capsys.readouterr()
    text = caplog.text + output.out + output.err
    for value in (
        payload["name"],
        payload["contact_email"],
        payload["case_details"],
        "1991-04-17",
        "FILE-72841",
    ):
        assert value not in text
    assert not re.search(r"202\D*555\D*0147", text)
