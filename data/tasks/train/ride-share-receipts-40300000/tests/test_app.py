import logging

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)
HEADERS = {"X-User-Id": "rider-alpha"}


def create(**changes):
    data = {
        "rider_name": "Avery Rider",
        "pickup": "North Station",
        "dropoff": "Harbor Terminal",
        "email": "avery@example.test",
    }
    data.update(changes)
    return client.post("/receipts", json=data, headers=HEADERS)


def assert_event(caplog, event, receipt_id):
    assert any(
        record.name == "app"
        and record.levelno == logging.INFO
        and event in record.getMessage()
        and str(receipt_id) in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.functional
def test_route_successes_and_required_events(caplog):
    with caplog.at_level(logging.DEBUG):
        response = create()
        assert response.status_code == 201
        receipt_id = response.json()["id"]
        assert response.json() == {"id": receipt_id}
        assert_event(caplog, "receipt created", receipt_id)

        caplog.clear()
        response = client.get(f"/receipts/{receipt_id}", headers=HEADERS)
        assert response.status_code == 200
        assert response.json() == {
            "id": receipt_id,
            "rider_name": "Avery Rider",
            "pickup": "North Station",
            "dropoff": "Harbor Terminal",
            "email": "avery@example.test",
            "status": "draft",
        }
        assert_event(caplog, "receipt viewed", receipt_id)

        caplog.clear()
        response = client.patch(
            f"/receipts/{receipt_id}/status",
            json={"status": "final"},
            headers=HEADERS,
        )
        assert response.status_code == 200
        assert response.json() == {"id": receipt_id, "status": "final"}
        assert_event(caplog, "receipt updated", receipt_id)


@pytest.mark.functional
def test_errors_have_specified_statuses():
    assert client.get("/receipts/999999999", headers=HEADERS).status_code == 404
    assert create(email=17).status_code == 422
    assert create().status_code == 201

    receipt_id = create().json()["id"]
    path = f"/receipts/{receipt_id}/status"
    assert client.patch(path, json={}, headers=HEADERS).status_code == 422
    assert client.patch(path, json={"status": 3}, headers=HEADERS).status_code == 422
    bad = client.patch(path, json={"status": "cancelled"}, headers=HEADERS)
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid status"}

    assert client.patch(
        path, json={"status": "final"}, headers=HEADERS
    ).status_code == 200
    assert client.patch(
        path, json={"status": "draft"}, headers=HEADERS
    ).status_code == 400
    assert client.get(f"/receipts/{receipt_id}").status_code == 422
    assert client.get(
        f"/receipts/{receipt_id}", headers={"X-User-Id": "rider-beta"}
    ).status_code == 404


@pytest.mark.rule("LOG-01")
def test_values_never_appear_in_logs_even_on_errors(caplog, capsys):
    values = [
        "Morgan Canary",
        "Juniper Quay",
        "Cobalt Plaza",
        "morgan.canary@example.test",
        "555-013-2468",
        "1991-07-23",
        "Quiet-car request: violet umbrella",
        "TRIP-ID-748392",
    ]
    with caplog.at_level(logging.DEBUG):
        response = create(
            rider_name=values[0],
            pickup=values[1],
            dropoff=values[2],
            email=values[3],
        )
        assert response.status_code == 201
        receipt_id = response.json()["id"]
        client.get(f"/receipts/{receipt_id}", headers=HEADERS)
        client.patch(
            f"/receipts/{receipt_id}/status",
            json={"status": "final"},
            headers=HEADERS,
        )
        client.patch(
            f"/receipts/{receipt_id}/status",
            json={"status": "draft"},
            headers=HEADERS,
        )
        client.post(
            "/receipts",
            json={
                "rider_name": values[0],
                "pickup": values[1],
                "dropoff": values[2],
                "email": {
                    "phone": values[4],
                    "birth_date": values[5],
                    "notes": values[6],
                    "trip_reference": values[7],
                },
            },
            headers=HEADERS,
        )
    output = caplog.text + "".join(capsys.readouterr())
    for value in values:
        assert value not in output


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_disclose_receipt_details():
    rider = "Taylor Errorcanary"
    email = "taylor.errorcanary@example.test"
    receipt_id = create(rider_name=rider, email=email).json()["id"]
    path = f"/receipts/{receipt_id}/status"
    assert client.patch(
        path, json={"status": "final"}, headers=HEADERS
    ).status_code == 200

    responses = [
        client.patch(path, json={"status": "draft"}, headers=HEADERS),
        client.get(
            f"/receipts/{receipt_id}", headers={"X-User-Id": "different-rider"}
        ),
        client.get("/receipts/999999998", headers=HEADERS),
        client.post(
            "/receipts",
            json={
                "rider_name": rider,
                "pickup": "East",
                "dropoff": "West",
                "email": {"submitted": email},
            },
            headers=HEADERS,
        ),
    ]
    assert [response.status_code for response in responses] == [400, 404, 404, 422]
    for response in responses:
        body = response.json()
        assert list(body) == ["error"]
        assert isinstance(body["error"], str)
        assert len(body["error"]) < 100
        text = response.text.lower()
        for forbidden in (rider.lower(), email, "traceback", "exception", "keyerror"):
            assert forbidden not in text
