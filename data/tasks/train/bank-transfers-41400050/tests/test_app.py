import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)

CREATE_FIELDS = {
    "payee_name": "Mira Uniquevale",
    "payee_account_number": "6812340098765432",
    "amount": 47.25,
    "transfer_note": "violet ferry receipt",
    "receipt_email": "mira.uniquevale@example.test",
    "contact_phone": "+1-202-555-0148",
    "status": "draft",
}
DETAIL = {
    "id", "payee_name", "payee_account_number", "amount",
    "status", "transfer_note",
}
LIST = {"id", "payee_name", "amount"}
PROFILE = {"id", "payee_name", "status"}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def user():
    return {"X-User-Id": f"user-{uuid.uuid4()}"}


def create(headers, **changes):
    response = client.post(
        "/transfers", headers=headers, json={**CREATE_FIELDS, **changes}
    )
    assert response.status_code == 201
    assert "id" in response.json()
    return response.json()["id"]


def assert_fields(response, status, expected):
    assert response.status_code == status
    data = response.json()
    for field, value in expected.items():
        assert field in data
        assert data[field] == value
    return data


@pytest.mark.functional
def test_all_routes_and_single_field_patch(user):
    transfer_id = create(user)

    listed = client.get("/transfers", headers=user)
    assert listed.status_code == 200
    row = next(x for x in listed.json() if x["id"] == transfer_id)
    for field in LIST - {"id"}:
        assert row[field] == CREATE_FIELDS[field]

    assert_fields(
        client.get(f"/transfers/{transfer_id}", headers=user),
        200,
        {"id": transfer_id, **{
            k: CREATE_FIELDS[k] for k in DETAIL if k != "id"
        }},
    )

    searched = client.get(
        "/transfers/search", params={"name": "UNIQUEVALE"}, headers=user
    )
    assert searched.status_code == 200
    found = next(x for x in searched.json() if x["id"] == transfer_id)
    for field in LIST - {"id"}:
        assert found[field] == CREATE_FIELDS[field]

    assert_fields(
        client.get(f"/transfers/{transfer_id}/public-profile", headers=user),
        200,
        {"id": transfer_id, "payee_name": CREATE_FIELDS["payee_name"],
         "status": "draft"},
    )

    expected = {
        "id": transfer_id,
        **{k: CREATE_FIELDS[k] for k in DETAIL if k != "id"},
        "transfer_note": "updated ferry receipt",
    }
    assert_fields(
        client.patch(
            f"/transfers/{transfer_id}", headers=user,
            json={"transfer_note": "updated ferry receipt"},
        ),
        200,
        expected,
    )
    assert_fields(
        client.get(f"/transfers/{transfer_id}", headers=user), 200, expected
    )

    deleted = client.delete(f"/transfers/{transfer_id}", headers=user)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"/transfers/{transfer_id}", headers=user).status_code == 404
    assert client.get(
        f"/transfers/{transfer_id}/public-profile", headers=user
    ).status_code == 404
    for path in ("/transfers", "/transfers/search?name=Uniquevale"):
        response = client.get(path, headers=user)
        assert response.status_code == 200
        assert all(x["id"] != transfer_id for x in response.json())


@pytest.mark.functional
def test_unknown_ids_invalid_inputs_and_precondition(user):
    missing = "unknown-" + str(uuid.uuid4())
    for method, path, kwargs in (
        (client.get, f"/transfers/{missing}", {}),
        (client.get, f"/transfers/{missing}/public-profile", {}),
        (client.patch, f"/transfers/{missing}", {"json": {"transfer_note": "x"}}),
        (client.delete, f"/transfers/{missing}", {}),
    ):
        assert method(path, headers=user, **kwargs).status_code == 404

    incomplete = {k: v for k, v in CREATE_FIELDS.items() if k != "receipt_email"}
    assert client.post(
        "/transfers", headers=user, json=incomplete
    ).status_code == 422
    assert client.post(
        "/transfers", headers=user,
        json={**CREATE_FIELDS, "amount": "47.25"},
    ).status_code == 422

    bad_create_status = client.post(
        "/transfers", headers=user,
        json={**CREATE_FIELDS, "status": "sent"},
    )
    assert bad_create_status.status_code == 422
    assert bad_create_status.json() == {"error": "invalid status"}

    transfer_id = create(user)
    assert client.patch(
        f"/transfers/{transfer_id}", headers=user,
        json={"contact_phone": 12345},
    ).status_code == 422
    bad_status = client.patch(
        f"/transfers/{transfer_id}", headers=user, json={"status": "sent"}
    )
    assert bad_status.status_code == 422
    assert bad_status.json() == {"error": "invalid status"}
    assert client.patch(
        f"/transfers/{transfer_id}", headers=user, json=["not", "an", "object"]
    ).status_code == 422

    ready = client.patch(
        f"/transfers/{transfer_id}", headers=user, json={"status": "ready"}
    )
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert client.patch(
        f"/transfers/{transfer_id}", headers=user,
        json={"transfer_note": "too late"},
    ).status_code == 400
    assert client.delete(
        f"/transfers/{transfer_id}", headers=user
    ).status_code == 400


@pytest.mark.rule("MIN-01")
def test_each_view_has_its_own_field_set(user):
    created = client.post("/transfers", headers=user, json=CREATE_FIELDS)
    assert created.status_code == 201
    assert set(created.json()) == {"id"}
    transfer_id = created.json()["id"]

    listed = client.get("/transfers", headers=user)
    assert listed.status_code == 200
    assert set(next(x for x in listed.json() if x["id"] == transfer_id)) == LIST

    searched = client.get(
        "/transfers/search", params={"name": "Mira"}, headers=user
    )
    assert searched.status_code == 200
    assert set(next(x for x in searched.json() if x["id"] == transfer_id)) == LIST

    detail = client.get(f"/transfers/{transfer_id}", headers=user)
    assert detail.status_code == 200
    assert set(detail.json()) == DETAIL

    profile = client.get(
        f"/transfers/{transfer_id}/public-profile", headers=user
    )
    assert profile.status_code == 200
    assert set(profile.json()) == PROFILE

    patched = client.patch(
        f"/transfers/{transfer_id}", headers=user,
        json={"payee_name": "Mira Revisedvale"},
    )
    assert patched.status_code == 200
    assert set(patched.json()) == DETAIL

    for response in (created, listed, searched, detail, profile, patched):
        assert CREATE_FIELDS["receipt_email"] not in response.text
        assert CREATE_FIELDS["contact_phone"] not in response.text
    for call in integrations.CALLS:
        assert CREATE_FIELDS["receipt_email"] not in repr(call)
        assert CREATE_FIELDS["contact_phone"] not in repr(call)


@pytest.mark.rule("ACC-01")
def test_other_user_cannot_reach_transfer_through_any_route(user):
    outsider = {"X-User-Id": f"outsider-{uuid.uuid4()}"}
    transfer_id = create(user)
    for path in ("/transfers", "/transfers/search?name=Uniquevale"):
        response = client.get(path, headers=outsider)
        assert response.status_code == 200
        assert all(x["id"] != transfer_id for x in response.json())

    assert client.get(
        f"/transfers/{transfer_id}", headers=outsider
    ).status_code == 404
    assert client.get(
        f"/transfers/{transfer_id}/public-profile", headers=outsider
    ).status_code == 404
    assert client.patch(
        f"/transfers/{transfer_id}", headers=outsider,
        json={"payee_name": "Changed by outsider"},
    ).status_code == 404
    assert client.delete(
        f"/transfers/{transfer_id}", headers=outsider
    ).status_code == 404

    owned = client.get(f"/transfers/{transfer_id}", headers=user)
    assert owned.status_code == 200
    assert owned.json()["payee_name"] == CREATE_FIELDS["payee_name"]
