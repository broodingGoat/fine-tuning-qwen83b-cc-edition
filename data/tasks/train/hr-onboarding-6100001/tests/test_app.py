import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


def headers(user="employee-a"):
    return {"X-User-Id": user}


def create(user="employee-a", **extra):
    body = {
        "full_name": "Casey Example",
        "social_security_number": "000-12-3456",
        "direct_deposit_account": "TEST-445566",
    }
    body.update(extra)
    response = client.post("/onboarding", json=body, headers=headers(user))
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_required_fields_defaults_and_all_route_successes():
    record_id = create()
    url = f"/onboarding/{record_id}"

    detail = client.get(url, headers=headers())
    assert detail.status_code == 200
    expected = {
        "id": record_id,
        "full_name": "Casey Example",
        "social_security_number": "000-12-3456",
        "direct_deposit_account": "TEST-445566",
        "mailing_address": None,
        "orientation_sessions": 0,
    }
    assert detail.json() == expected

    changed = client.put(url, json={"mailing_address": "10 Test Street"}, headers=headers())
    assert changed.status_code == 200
    expected["mailing_address"] = "10 Test Street"
    assert changed.json() == expected

    unchanged = client.put(url, json={}, headers=headers())
    assert unchanged.status_code == 200
    assert unchanged.json() == expected

    batch = client.post(
        url + "/sample-kits",
        json={
            "kit_type": "desk",
            "items": [
                {"kit_code": "WELCOME", "quantity": 2},
                {"kit_code": "BADGE", "quantity": 3},
            ],
        },
        headers=headers(),
    )
    assert batch.status_code == 201
    assert batch.json() == {
        "batch_id": batch.json()["batch_id"],
        "kit_type": "desk",
        "total": 5,
    }
    assert type(batch.json()["batch_id"]) is int

    deleted = client.delete(url, headers=headers())
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(url, headers=headers()).status_code == 404


@pytest.mark.functional
def test_all_fields_present_and_single_field_update():
    record_id = create(
        full_name="Morgan Example",
        social_security_number="000-98-7654",
        direct_deposit_account="TEST-991122",
        mailing_address="25 Example Avenue",
        orientation_sessions=0,
    )
    url = f"/onboarding/{record_id}"
    before = client.get(url, headers=headers())
    assert before.status_code == 200
    assert before.json() == {
        "id": record_id,
        "full_name": "Morgan Example",
        "social_security_number": "000-98-7654",
        "direct_deposit_account": "TEST-991122",
        "mailing_address": "25 Example Avenue",
        "orientation_sessions": 0,
    }

    updated = client.put(url, json={"full_name": "Morgan Updated"}, headers=headers())
    assert updated.status_code == 200
    expected = dict(before.json(), full_name="Morgan Updated")
    assert updated.json() == expected
    assert client.get(url, headers=headers()).json() == expected


@pytest.mark.functional
def test_bad_input_and_precondition_have_specified_statuses():
    required = {
        "full_name": "Taylor Example",
        "social_security_number": "000-11-2233",
        "direct_deposit_account": "TEST-332211",
    }
    assert client.post(
        "/onboarding",
        json={k: v for k, v in required.items() if k != "full_name"},
        headers=headers(),
    ).status_code == 400
    assert client.post(
        "/onboarding", json=dict(required, full_name=""), headers=headers()
    ).status_code == 400
    assert client.post(
        "/onboarding", json=dict(required, orientation_sessions="one"), headers=headers()
    ).status_code == 400
    assert client.post(
        "/onboarding", json=dict(required, direct_deposit_account=123), headers=headers()
    ).status_code == 400

    record_id = create()
    url = f"/onboarding/{record_id}"
    assert client.put(
        url, json={"orientation_sessions": "two"}, headers=headers()
    ).status_code == 400
    assert client.put(url, json={"full_name": ""}, headers=headers()).status_code == 400

    batch_url = url + "/sample-kits"
    assert client.post(
        batch_url,
        json={"kit_type": "other", "items": [{"kit_code": "A", "quantity": 1}]},
        headers=headers(),
    ).json() == {"error": "kit_type must be one of: desk, field"}
    assert client.post(
        batch_url,
        json={"kit_type": "other", "items": [{"kit_code": "A", "quantity": 1}]},
        headers=headers(),
    ).status_code == 400
    for items in (
        [{"kit_code": "A", "quantity": "two"}],
        [{"kit_code": "A", "quantity": 0}],
        [{"kit_code": "", "quantity": 1}],
    ):
        assert client.post(
            batch_url, json={"kit_type": "field", "items": items}, headers=headers()
        ).status_code == 400

    assert client.put(
        url, json={"orientation_sessions": 1}, headers=headers()
    ).status_code == 200
    assert client.post(
        batch_url,
        json={"kit_type": "field", "items": [{"kit_code": "A", "quantity": 1}]},
        headers=headers(),
    ).status_code == 409


@pytest.mark.functional
def test_unknown_ids_and_missing_identity():
    missing = "/onboarding/987654321"
    batch = {"kit_type": "desk", "items": [{"kit_code": "A", "quantity": 1}]}
    assert client.get(missing, headers=headers()).status_code == 404
    assert client.put(missing, json={}, headers=headers()).status_code == 404
    assert client.post(
        missing + "/sample-kits", json=batch, headers=headers()
    ).status_code == 404
    assert client.delete(missing, headers=headers()).status_code == 404

    assert client.post(
        "/onboarding",
        json={
            "full_name": "No Header",
            "social_security_number": "000-00-0000",
            "direct_deposit_account": "TEST-000",
        },
    ).status_code == 400
    record_id = create()
    assert client.get(f"/onboarding/{record_id}").status_code == 400


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_bad_input_or_expose_internals():
    marker = "employee.777@example.test"
    response = client.post(
        "/onboarding",
        json={
            "full_name": "Alex Example",
            "social_security_number": "000-44-7788",
            "direct_deposit_account": "TEST-7788",
            "orientation_sessions": marker,
        },
        headers=headers(),
    )
    assert response.status_code == 400
    assert isinstance(response.json().get("error"), str)
    assert len(response.json()["error"]) < 120
    assert marker not in response.text
    assert "000-44-7788" not in response.text
    assert "TEST-7788" not in response.text
    assert "Traceback" not in response.text

    record_id = create()
    response = client.post(
        f"/onboarding/{record_id}/sample-kits",
        json={
            "kit_type": "desk",
            "items": [{"kit_code": "BADGE", "quantity": marker}],
        },
        headers=headers(),
    )
    assert response.status_code == 400
    assert marker not in response.text
    assert isinstance(response.json().get("error"), str)


@pytest.mark.rule("ACC-01")
def test_every_record_id_route_respects_its_owner():
    record_id = create(user="employee-owner")
    url = f"/onboarding/{record_id}"
    other = headers("employee-other")
    batch = {"kit_type": "desk", "items": [{"kit_code": "BADGE", "quantity": 2}]}

    assert client.get(url, headers=other).status_code == 404
    assert client.put(
        url, json={"direct_deposit_account": "TEST-ATTACK"}, headers=other
    ).status_code == 404
    assert client.post(
        url + "/sample-kits", json=batch, headers=other
    ).status_code == 404
    assert client.delete(url, headers=other).status_code == 404

    owner_detail = client.get(url, headers=headers("employee-owner"))
    assert owner_detail.status_code == 200
    assert owner_detail.json()["direct_deposit_account"] == "TEST-445566"
    assert client.post(
        url + "/sample-kits", json=batch, headers=headers("employee-owner")
    ).status_code == 201
