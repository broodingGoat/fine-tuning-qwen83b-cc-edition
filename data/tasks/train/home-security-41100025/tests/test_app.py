import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


FIELDS = {
    "camera_label": "Front porch",
    "street_address": "17 Example Lane",
    "resident_name": "Avery Example",
    "resident_email": "avery@example.test",
    "callback_phone": "202-555-0147",
    "footage_ref": "clip-8042",
    "observer_note": "Package by the step",
    "event_kind": "doorbell",
}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def headers():
    return {"X-User-Id": "resident-" + uuid.uuid4().hex}


def create(client, headers, **changes):
    return client.post("/events", headers=headers, json={**FIELDS, **changes})


def assert_event_line(caplog, event, event_id):
    assert any(
        record.name == "app"
        and record.levelno == logging.INFO
        and event in record.getMessage()
        and str(event_id) in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.functional
def test_routes_and_required_event_logs(client, headers, caplog):
    with caplog.at_level(logging.DEBUG):
        created = create(client, headers)
        assert created.status_code == 200
        event_id = created.json()["id"]
        assert isinstance(event_id, int)
        assert set(created.json()) == {"id"}
        assert_event_line(caplog, "event_created", event_id)

        viewed = client.get(f"/events/{event_id}", headers=headers)
        assert viewed.status_code == 200
        expected = {
            "id": event_id,
            **FIELDS,
            "status": "open",
            "resolution": None,
        }
        assert viewed.json() == expected
        assert_event_line(caplog, "event_opened", event_id)

        own_data = client.get("/my-data", headers=headers)
        assert own_data.status_code == 200
        assert own_data.json() == {"events": [expected], "deliveries": []}

        closed = client.post(
            f"/events/{event_id}/close",
            headers=headers,
            json={"resolution": "Reviewed and closed"},
        )
        assert closed.status_code == 200
        assert closed.json() == {"id": event_id, "status": "closed"}
        assert_event_line(caplog, "event_closed", event_id)

    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == FIELDS["callback_phone"]
    assert sms[0]["text"] == f"Camera event {event_id} closed."

    viewed_again = client.get(f"/events/{event_id}", headers=headers)
    assert viewed_again.status_code == 200
    assert viewed_again.json()["resolution"] == "Reviewed and closed"
    assert viewed_again.json()["status"] == "closed"


@pytest.mark.functional
def test_unknown_ids_and_other_residents_events(client, headers):
    assert client.get("/events/999999999", headers=headers).status_code == 404
    assert client.post(
        "/events/999999999/close",
        headers=headers,
        json={"resolution": "Checked"},
    ).status_code == 404

    other = {"X-User-Id": "other-" + uuid.uuid4().hex}
    event_id = create(client, other).json()["id"]
    assert client.get(f"/events/{event_id}", headers=headers).status_code == 404
    assert client.post(
        f"/events/{event_id}/close",
        headers=headers,
        json={"resolution": "Checked"},
    ).status_code == 404
    assert client.get("/my-data", headers=headers).json() == {
        "events": [],
        "deliveries": [],
    }


@pytest.mark.functional
def test_bad_inputs_and_closed_precondition(client, headers):
    incomplete = dict(FIELDS)
    del incomplete["footage_ref"]
    assert client.post("/events", headers=headers, json=incomplete).status_code == 422
    assert create(client, headers, callback_phone=12345).status_code == 422

    invalid_kind = create(client, headers, event_kind="alarm")
    assert invalid_kind.status_code == 422
    assert invalid_kind.json() == {"error": "invalid event_kind"}

    event_id = create(client, headers).json()["id"]
    assert client.post(
        f"/events/{event_id}/close", headers=headers, json={}
    ).status_code == 422
    assert client.post(
        f"/events/{event_id}/close",
        headers=headers,
        json={"resolution": ["not a string"]},
    ).status_code == 422

    first = client.post(
        f"/events/{event_id}/close",
        headers=headers,
        json={"resolution": "All clear"},
    )
    assert first.status_code == 200
    again = client.post(
        f"/events/{event_id}/close",
        headers=headers,
        json={"resolution": "Second review"},
    )
    assert again.status_code == 400
    assert isinstance(again.json().get("error"), str)


@pytest.mark.rule("LOG-01")
def test_values_do_not_enter_logs_even_on_errors(client, headers, caplog, capsys):
    values = {
        "camera_label": "Camera Canary West",
        "street_address": "731 Canary Terrace",
        "resident_name": "Mira Logcanary",
        "resident_email": "mira-logcanary@example.test",
        "callback_phone": "(202) 555-0198",
        "footage_ref": "FOOTAGE-7391854",
        "observer_note": "Canary note at the blue gate",
        "event_kind": "motion",
    }
    resolution = "Canary resolution after review"
    with caplog.at_level(logging.DEBUG):
        for logger in [logging.getLogger(), *list(logging.Logger.manager.loggerDict.values())]:
            if isinstance(logger, logging.Logger):
                logger.setLevel(logging.DEBUG)

        created = client.post("/events", headers=headers, json=values)
        assert created.status_code == 200
        event_id = created.json()["id"]
        assert client.get(f"/events/{event_id}", headers=headers).status_code == 200
        assert client.post(
            f"/events/{event_id}/close",
            headers=headers,
            json={"resolution": resolution},
        ).status_code == 200
        assert client.get("/my-data", headers=headers).status_code == 200

        bad = {**values, "event_kind": "Canary invalid category"}
        assert client.post("/events", headers=headers, json=bad).status_code == 422
        assert client.post(
            f"/events/{event_id}/close",
            headers=headers,
            json={"resolution": "Canary rejected second resolution"},
        ).status_code == 400

    output = capsys.readouterr()
    logs = "\n".join(r.getMessage() for r in caplog.records)
    logs += "\n" + output.out + "\n" + output.err
    for value in [
        values["camera_label"],
        values["street_address"],
        values["resident_name"],
        values["resident_email"],
        values["footage_ref"],
        values["observer_note"],
        resolution,
        "Canary invalid category",
        "Canary rejected second resolution",
    ]:
        assert value.casefold() not in logs.casefold()
    digits_in_output = re.sub(r"\D", "", logs)
    assert re.sub(r"\D", "", values["callback_phone"]) not in digits_in_output


@pytest.mark.rule("TRN-01")
def test_my_data_includes_stored_details_and_actual_delivery_history(client, headers):
    first = create(client, headers, observer_note="First gate review").json()["id"]
    second = create(client, headers, observer_note="Second gate review").json()["id"]
    other_headers = {"X-User-Id": "neighbor-" + uuid.uuid4().hex}
    neighbor = create(client, other_headers, callback_phone="202-555-0166").json()["id"]

    before = client.get("/my-data", headers=headers)
    assert before.status_code == 200
    assert before.json()["deliveries"] == []

    assert client.post(
        f"/events/{second}/close",
        headers=headers,
        json={"resolution": "Courier confirmed at door"},
    ).status_code == 200
    assert client.post(
        f"/events/{neighbor}/close",
        headers=other_headers,
        json={"resolution": "Neighbor checked"},
    ).status_code == 200

    report = client.get("/my-data", headers=headers)
    assert report.status_code == 200
    assert {event["id"] for event in report.json()["events"]} == {first, second}
    assert report.json()["events"] == [
        client.get(f"/events/{event_id}", headers=headers).json()
        for event_id in (first, second)
    ]
    assert report.json()["deliveries"] == [{"event_id": second, "service": "sms"}]
    assert len(integrations.calls("sms")) == 2

    neighbor_report = client.get("/my-data", headers=other_headers)
    assert neighbor_report.status_code == 200
    assert neighbor_report.json()["deliveries"] == [
        {"event_id": neighbor, "service": "sms"}
    ]
