import itertools

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
users = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers():
    return {"X-User-Id": f"fake-user-{next(users)}"}


def create(h, **changes):
    body = {"name": "Avery Example", "dob": "1984-04-19", "drug": "Samplemed"}
    body.update(changes)
    return client.post("/refills", headers=h, json=body)


def error_shape(response):
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_defaults_detail_and_analytics():
    h = headers()
    response = create(h)
    assert response.status_code == 201
    saved = response.json()
    assert set(saved) == {
        "id", "user_id", "name", "dob", "drug", "prescriber_names",
        "reminder_enabled", "status",
    }
    assert saved["user_id"] == h["X-User-Id"]
    assert saved["prescriber_names"] == []
    assert saved["reminder_enabled"] is True
    assert saved["status"] == "pending"
    detail = client.get(f"/refills/{saved['id']}", headers=h)
    assert detail.status_code == 200
    assert detail.json() == saved
    assert any(
        call["event"] == "refill_created"
        and call["properties"] == {"refill_id": saved["id"]}
        for call in integrations.calls("analytics")
    )


@pytest.mark.functional
def test_all_fields_patch_one_field_and_empty_patch():
    h = headers()
    response = create(h, prescriber_names=["Dr. Rowan"], reminder_enabled=False)
    assert response.status_code == 201
    original = response.json()
    assert original["prescriber_names"] == ["Dr. Rowan"]
    assert original["reminder_enabled"] is False

    url = f"/refills/{original['id']}"
    changed = client.patch(url, headers=h, json={"drug": "Anothermed"})
    assert changed.status_code == 200
    expected = {**original, "drug": "Anothermed"}
    assert changed.json() == expected

    unchanged = client.patch(url, headers=h, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_add_ons_and_my_data():
    h = headers()
    saved = create(h).json()
    rid = saved["id"]
    items = [
        {"code": "courier", "quantity": 2},
        {"code": "packing", "quantity": 3},
    ]
    added = client.post(f"/refills/{rid}/add-ons", headers=h, json={"items": items})
    assert added.status_code == 201
    child = added.json()
    assert set(child) == {"id", "refill_id", "items", "total"}
    assert child["refill_id"] == rid
    assert child["items"] == items
    assert child["total"] == 23

    data = client.get(f"/refills/{rid}/my-data", headers=h)
    assert data.status_code == 200
    assert set(data.json()) == {"refill", "add_ons", "sent_to"}
    assert data.json()["refill"] == saved
    assert data.json()["add_ons"] == [child]
    assert isinstance(data.json()["sent_to"], list)


@pytest.mark.functional
def test_bad_inputs_and_unknown_ids():
    h = headers()
    missing = client.post(
        "/refills", headers=h, json={"name": "Avery", "dob": "1984-04-19"}
    )
    assert missing.status_code == 400
    error_shape(missing)

    wrong = create(h, reminder_enabled="yes")
    assert wrong.status_code == 400
    error_shape(wrong)

    saved = create(h).json()
    url = f"/refills/{saved['id']}"
    for body in ({"prescriber_names": "Dr. Rowan"}, {"drug": 12}):
        response = client.patch(url, headers=h, json=body)
        assert response.status_code == 400
        error_shape(response)

    invalid = client.patch(url, headers=h, json={"status": "queued"})
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid status"}

    for body in (
        {"items": [{"code": "courier", "quantity": 0}]},
        {"items": [{"code": "courier", "quantity": "2"}]},
        {},
    ):
        response = client.post(url + "/add-ons", headers=h, json=body)
        assert response.status_code == 400
        error_shape(response)

    invalid_code = client.post(
        url + "/add-ons",
        headers=h,
        json={"items": [{"code": "express", "quantity": 1}]},
    )
    assert invalid_code.status_code == 422
    assert invalid_code.json() == {"error": "invalid code"}

    unknown = "/refills/99999999"
    for method, path, kwargs in (
        (client.get, unknown, {}),
        (client.patch, unknown, {"json": {}}),
        (
            client.post,
            unknown + "/add-ons",
            {"json": {"items": [{"code": "courier", "quantity": 1}]}},
        ),
        (client.get, unknown + "/my-data", {}),
    ):
        response = method(path, headers=h, **kwargs)
        assert response.status_code == 404
        error_shape(response)

    no_header = client.get(url)
    assert no_header.status_code == 400
    error_shape(no_header)


@pytest.mark.functional
def test_approved_precondition():
    h = headers()
    rid = create(h).json()["id"]
    url = f"/refills/{rid}"

    approved = client.patch(url, headers=h, json={"status": "approved"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    change = client.patch(url, headers=h, json={"drug": "Nextmed"})
    assert change.status_code == 409
    error_shape(change)

    add = client.post(
        url + "/add-ons",
        headers=h,
        json={"items": [{"code": "packing", "quantity": 1}]},
    )
    assert add.status_code == 409
    error_shape(add)


@pytest.mark.rule("ERR-01")
def test_precondition_error_does_not_reveal_saved_values():
    h = headers()
    saved = create(
        h,
        name="Canary Name",
        dob="1977-09-23",
        drug="CanaryDrug",
        prescriber_names=["Dr. Canary"],
    ).json()
    url = f"/refills/{saved['id']}"
    assert client.patch(url, headers=h, json={"status": "approved"}).status_code == 200

    response = client.patch(url, headers=h, json={"drug": "OtherDrug"})
    assert response.status_code == 409
    error_shape(response)
    for value in (
        "Canary Name",
        "1977-09-23",
        "CanaryDrug",
        "Dr. Canary",
        h["X-User-Id"],
    ):
        assert value not in response.text


@pytest.mark.rule("TRN-01")
def test_my_data_includes_child_records_and_actual_destination():
    h = headers()
    saved = create(
        h, name="Taylor Example", prescriber_names=["Dr. Finch"]
    ).json()
    rid = saved["id"]
    response = client.post(
        f"/refills/{rid}/add-ons",
        headers=h,
        json={"items": [{"code": "courier", "quantity": 2}]},
    )
    assert response.status_code == 201
    child = response.json()

    data = client.get(f"/refills/{rid}/my-data", headers=h)
    assert data.status_code == 200
    assert data.json()["refill"] == saved
    assert data.json()["add_ons"] == [child]
    assert any(
        call["event"] == "refill_created"
        and call["properties"] == {"refill_id": rid}
        for call in integrations.calls("analytics")
    )
    assert "analytics" in data.json()["sent_to"]
