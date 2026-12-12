import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def headers(user="refill-user"):
    return {"X-User-Id": user}


def create(**changes):
    body = {"name": "Avery Example", "dob": "1988-04-12", "drug": "metformin"}
    body.update(changes)
    return client.post("/requests", json=body, headers=headers())


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]


@pytest.mark.functional
def test_defaults_and_complete_create():
    first = create()
    assert first.status_code == 200
    assert set(first.json()) == {"id"}
    record = client.get(f"/requests/{first.json()['id']}", headers=headers())
    assert record.status_code == 200
    assert record.json() == {
        "id": first.json()["id"],
        "name": "Avery Example",
        "dob": "1988-04-12",
        "drug": "metformin",
        "prescriber": None,
        "refill_count": 0,
    }

    complete = create(
        name="Morgan Example",
        dob="1975-09-23",
        drug="albuterol",
        prescriber="Dr. Chen",
        refill_count=2,
    )
    assert complete.status_code == 200
    detail = client.get(f"/requests/{complete.json()['id']}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == {
        "id": complete.json()["id"],
        "name": "Morgan Example",
        "dob": "1975-09-23",
        "drug": "albuterol",
        "prescriber": "Dr. Chen",
        "refill_count": 2,
    }


@pytest.mark.functional
def test_partial_and_empty_updates():
    request_id = create(prescriber="Dr. Chen", refill_count=3).json()["id"]
    url = f"/requests/{request_id}"
    changed = client.put(url, json={"name": "Avery Updated"}, headers=headers())
    assert changed.status_code == 200
    assert changed.json() == {
        "id": request_id,
        "name": "Avery Updated",
        "dob": "1988-04-12",
        "drug": "metformin",
        "prescriber": "Dr. Chen",
        "refill_count": 3,
    }
    unchanged = client.put(url, json={}, headers=headers())
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()


@pytest.mark.functional
def test_kits_and_data_route():
    request_id = create().json()["id"]
    items = [
        {"code": "SAMPLE-A", "quantity": 2},
        {"code": "SAMPLE-B", "quantity": 3},
    ]
    batch = client.post(
        f"/requests/{request_id}/kits",
        json={"items": items},
        headers=headers(),
    )
    assert batch.status_code == 200
    assert batch.json() == {
        "id": batch.json()["id"],
        "request_id": request_id,
        "items": items,
        "total": 5,
    }
    assert integrations.calls("partner")[-1] == {
        "service": "partner",
        "partner": "kit-fulfillment",
        "data": {
            "request_id": request_id,
            "name": "Avery Example",
            "drug": "metformin",
            "items": items,
        },
    }

    # A fresh caller has a successful, empty data view.
    empty = client.get("/my-data", headers=headers("another-user"))
    assert empty.status_code == 200
    assert empty.json() == {"requests": [], "kits": [], "sent_to": []}


@pytest.mark.functional
def test_bad_inputs_and_precondition():
    assert_error(client.post("/requests", json={"name": "A"}, headers=headers()), 400)
    assert_error(create(name=""), 400)
    assert_error(create(refill_count="two"), 400)
    assert_error(create(drug="unknown-drug"), 400)

    request_id = create().json()["id"]
    url = f"/requests/{request_id}"
    assert_error(client.put(url, json={"refill_count": "two"}, headers=headers()), 400)
    assert_error(
        client.post(
            url + "/kits",
            json={"items": [{"code": "SAMPLE-A", "quantity": "two"}]},
            headers=headers(),
        ),
        400,
    )
    assert_error(
        client.post(
            url + "/kits",
            json={"items": [{"code": "SAMPLE-A", "quantity": 0}]},
            headers=headers(),
        ),
        400,
    )
    good = client.post(
        url + "/kits",
        json={"items": [{"code": "SAMPLE-A", "quantity": 1}]},
        headers=headers(),
    )
    assert good.status_code == 200
    assert_error(client.put(url, json={"name": "Changed"}, headers=headers()), 400)


@pytest.mark.functional
def test_unknown_ids_and_missing_header():
    assert_error(client.get("/requests/999999", headers=headers()), 404)
    assert_error(
        client.put("/requests/999999", json={}, headers=headers()), 404
    )
    assert_error(
        client.post(
            "/requests/999999/kits",
            json={"items": [{"code": "SAMPLE-A", "quantity": 1}]},
            headers=headers(),
        ),
        404,
    )
    assert_error(client.get("/my-data"), 400)


@pytest.mark.rule("ERR-01")
def test_failed_valid_change_does_not_echo_record_values():
    distinctive_name = "Canary Refill Person"
    distinctive_dob = "1964-11-27"
    request_id = create(name=distinctive_name, dob=distinctive_dob).json()["id"]
    url = f"/requests/{request_id}"
    batch = client.post(
        url + "/kits",
        json={"items": [{"code": "KIT-ONE", "quantity": 1}]},
        headers=headers(),
    )
    assert batch.status_code == 200

    response = client.put(url, json={"refill_count": 1}, headers=headers())
    assert_error(response, 400)
    text = response.text
    assert distinctive_name not in text
    assert distinctive_dob not in text
    assert "Traceback" not in text
    assert "Exception" not in text


@pytest.mark.rule("TRN-01")
def test_data_view_includes_batches_and_actual_destination():
    request_id = create(name="Taylor Example", prescriber="Dr. Rivera").json()["id"]
    items = [{"code": "KIT-ALPHA", "quantity": 4}]
    created = client.post(
        f"/requests/{request_id}/kits",
        json={"items": items},
        headers=headers(),
    )
    assert created.status_code == 200

    view = client.get("/my-data", headers=headers())
    assert view.status_code == 200
    data = view.json()
    assert {
        "id": request_id,
        "name": "Taylor Example",
        "dob": "1988-04-12",
        "drug": "metformin",
        "prescriber": "Dr. Rivera",
        "refill_count": 0,
    } in data["requests"]
    assert created.json() in data["kits"]
    assert "kit-fulfillment" in data["sent_to"]
