import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture
def client():
    return TestClient(app)


def headers(user="employee-1"):
    return {"X-User-Id": user}


def form(**changes):
    data = {
        "full_name": "Avery Example",
        "taxpayer_id": "111-22-5555",
        "payroll_profile": {
            "bank_account": "000012345678",
            "routing_number": "021000021",
            "mailing_address": "10 Example Street, Testville",
        },
    }
    data.update(changes)
    return data


def create(client, **changes):
    response = client.post("/forms", json=form(**changes), headers=headers())
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def assert_error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_defaults_and_every_route(client):
    fid = create(client)
    response = client.get(f"/forms/{fid}", headers=headers())
    assert response.status_code == 200
    saved = {
        "id": fid,
        **form(),
        "onboarding_steps": [],
        "direct_deposit_enabled": True,
        "status": "draft",
    }
    assert response.json() == saved

    response = client.put(
        f"/forms/{fid}", json={"full_name": "Avery Updated"}, headers=headers()
    )
    assert response.status_code == 200
    updated = {**saved, "full_name": "Avery Updated"}
    assert response.json() == updated

    response = client.put(f"/forms/{fid}", json={}, headers=headers())
    assert response.status_code == 200
    assert response.json() == updated

    response = client.post(
        f"/forms/{fid}/services",
        json={"items": [
            {"code": "badge", "quantity": 2},
            {"code": "parking", "quantity": 1},
        ]},
        headers=headers(),
    )
    assert response.status_code == 201
    service = response.json()
    assert set(service) == {"id", "form_id", "items", "total"}
    assert service["form_id"] == fid
    assert service["items"] == [
        {"code": "badge", "quantity": 2},
        {"code": "parking", "quantity": 1},
    ]
    assert service["total"] == 54

    response = client.get("/admin/onboarding")
    assert response.status_code == 200
    assert any(
        row["id"] == fid
        and row["full_name"] == "Avery Updated"
        and row["status"] == "draft"
        for row in response.json()["forms"]
    )

    response = client.post(f"/forms/{fid}/submit", headers=headers())
    assert response.status_code == 200
    assert response.json() == {"id": fid, "status": "submitted"}
    assert_error(client.put(f"/forms/{fid}", json={}, headers=headers()), 409)
    assert_error(client.post(f"/forms/{fid}/submit", headers=headers()), 409)
    assert_error(
        client.post(
            f"/forms/{fid}/services",
            json={"items": [{"code": "badge", "quantity": 1}]},
            headers=headers(),
        ),
        409,
    )


@pytest.mark.functional
def test_all_fields_and_validation(client):
    fid = create(
        client,
        onboarding_steps=["payroll orientation"],
        direct_deposit_enabled=False,
    )
    response = client.get(f"/forms/{fid}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": fid,
        **form(
            onboarding_steps=["payroll orientation"],
            direct_deposit_enabled=False,
        ),
        "status": "draft",
    }

    assert_error(client.post("/forms", json={"full_name": "Missing"}, headers=headers()), 400)
    assert_error(client.post("/forms", json=form(full_name=17), headers=headers()), 400)
    assert_error(
        client.post("/forms", json=form(onboarding_steps="orientation"), headers=headers()),
        400,
    )
    assert_error(
        client.put(f"/forms/{fid}", json={"direct_deposit_enabled": "yes"}, headers=headers()),
        400,
    )
    assert_error(
        client.post(
            f"/forms/{fid}/services",
            json={"items": [{"code": "badge", "quantity": 0}]},
            headers=headers(),
        ),
        400,
    )
    assert_error(
        client.post(f"/forms/{fid}/services", json={"items": "badge"}, headers=headers()),
        400,
    )
    bad_code = client.post(
        f"/forms/{fid}/services",
        json={"items": [{"code": "lunch", "quantity": 1}]},
        headers=headers(),
    )
    assert_error(bad_code, 400)
    assert bad_code.json() == {"error": "code must be one of: badge, parking"}

    missing = 999999999
    assert_error(client.get(f"/forms/{missing}", headers=headers()), 404)
    assert_error(client.put(f"/forms/{missing}", json={}, headers=headers()), 404)
    assert_error(client.post(f"/forms/{missing}/submit", headers=headers()), 404)
    assert_error(
        client.post(
            f"/forms/{missing}/services",
            json={"items": [{"code": "badge", "quantity": 1}]},
            headers=headers(),
        ),
        404,
    )


@pytest.mark.rule("ERR-01")
def test_conflict_error_does_not_disclose_form_values(client):
    fid = create(
        client,
        full_name="Canary Employee Example",
        taxpayer_id="999-88-5555",
        payroll_profile={
            "bank_account": "987654321000",
            "routing_number": "121000248",
            "mailing_address": "88 Canary Avenue, Testville",
        },
    )
    assert client.post(f"/forms/{fid}/submit", headers=headers()).status_code == 200
    for response in (
        client.put(f"/forms/{fid}", json={}, headers=headers()),
        client.post(f"/forms/{fid}/submit", headers=headers()),
        client.post(
            f"/forms/{fid}/services",
            json={"items": [{"code": "badge", "quantity": 1}]},
            headers=headers(),
        ),
    ):
        assert_error(response, 409)
        for value in (
            "Canary Employee Example",
            "999-88-5555",
            "987654321000",
            "121000248",
            "88 Canary Avenue",
        ):
            assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_admin_queue_contains_only_queue_fields(client):
    fid = create(client)
    response = client.get("/admin/onboarding")
    assert response.status_code == 200
    rows = [row for row in response.json()["forms"] if row["id"] == fid]
    assert rows == [{"id": fid, "full_name": "Avery Example", "status": "draft"}]
