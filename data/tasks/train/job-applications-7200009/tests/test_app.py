import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
USER = {"X-User-Id": "applicant-1"}


@pytest.fixture(autouse=True)
def reset():
    app.state.records.clear()
    app.state.orders.clear()
    app.state.next_record_id = 1
    app.state.next_order_id = 1
    integrations.CALLS.clear()


def create(**fields):
    return client.post(
        "/applications",
        headers=USER,
        json={"name": "Avery Example", "email": "avery@example.test", **fields},
    )


def error_shape(response):
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_create_defaults_detail_and_all_fields():
    response = create()
    assert response.status_code == 201
    assert response.json() == {"id": 1}

    detail = client.get("/applications/1", headers=USER)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": 1,
        "owner_user_id": "applicant-1",
        "name": "Avery Example",
        "email": "avery@example.test",
        "open_to_roles": False,
        "resume_text": "",
        "stage": "draft",
    }

    filled = create(open_to_roles=True, resume_text="Python and SQL")
    assert filled.status_code == 201
    response = client.get("/applications/2", headers=USER)
    assert response.status_code == 200
    assert response.json()["open_to_roles"] is True
    assert response.json()["resume_text"] == "Python and SQL"


@pytest.mark.functional
def test_partial_and_empty_update():
    assert create(open_to_roles=True, resume_text="Original resume").status_code == 201
    response = client.put("/applications/1", headers=USER, json={"name": "Avery Updated"})
    assert response.status_code == 200
    expected = {
        "id": 1,
        "owner_user_id": "applicant-1",
        "name": "Avery Updated",
        "email": "avery@example.test",
        "open_to_roles": True,
        "resume_text": "Original resume",
        "stage": "draft",
    }
    assert response.json() == expected
    unchanged = client.put("/applications/1", headers=USER, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_order_total_confirmation_and_my_data():
    assert create().status_code == 201
    items = [
        {"document": "resume", "quantity": 3},
        {"document": "cover letter", "quantity": 2},
    ]
    before = client.get("/applications/1/my-data", headers=USER)
    assert before.status_code == 200
    assert before.json()["print_orders"] == []
    assert before.json()["destinations"] == []

    response = client.post(
        "/applications/1/print-orders", headers=USER, json={"items": items}
    )
    assert response.status_code == 201
    order = {
        "id": 1,
        "application_id": 1,
        "items": items,
        "total_copies": 5,
    }
    assert response.json() == order
    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0]["to"] == "avery@example.test"

    data = client.get("/applications/1/my-data", headers=USER)
    assert data.status_code == 200
    assert data.json() == {
        "application": client.get("/applications/1", headers=USER).json(),
        "print_orders": [order],
        "destinations": ["email"],
    }


@pytest.mark.functional
def test_invalid_inputs_and_unknown_ids():
    bad_creates = [
        {"name": "Avery"},
        {"name": "Avery", "email": "avery@example.test", "open_to_roles": "yes"},
    ]
    for body in bad_creates:
        response = client.post("/applications", headers=USER, json=body)
        assert response.status_code == 400
        error_shape(response)

    assert create().status_code == 201
    bad_update = client.put(
        "/applications/1", headers=USER, json={"open_to_roles": "yes"}
    )
    assert bad_update.status_code == 400
    error_shape(bad_update)

    bad_stage = client.put(
        "/applications/1", headers=USER, json={"stage": "interviewing"}
    )
    assert bad_stage.status_code == 400
    assert bad_stage.json() == {"error": "stage must be one of: draft, submitted"}

    for body in (
        {},
        {"items": []},
        {"items": [{"document": "resume", "quantity": "three"}]},
        {"items": [{"document": "resume", "quantity": 0}]},
    ):
        response = client.post(
            "/applications/1/print-orders", headers=USER, json=body
        )
        assert response.status_code == 400
        error_shape(response)

    submitted = client.put(
        "/applications/1", headers=USER, json={"stage": "submitted"}
    )
    assert submitted.status_code == 200
    blocked = client.post(
        "/applications/1/print-orders",
        headers=USER,
        json={"items": [{"document": "resume", "quantity": 1}]},
    )
    assert blocked.status_code == 400
    error_shape(blocked)

    for method, path, body in (
        ("get", "/applications/999", None),
        ("put", "/applications/999", {}),
        ("post", "/applications/999/print-orders", {"items": [{"document": "resume", "quantity": 1}]}),
        ("get", "/applications/999/my-data", None),
    ):
        response = getattr(client, method)(
            path, headers=USER, **({"json": body} if body is not None else {})
        )
        assert response.status_code == 404
        error_shape(response)


@pytest.mark.rule("ERR-01")
def test_precondition_error_does_not_echo_application_information():
    created = client.post(
        "/applications",
        headers=USER,
        json={
            "name": "Distinctive Applicant",
            "email": "distinctive@example.test",
            "resume_text": "Unique portfolio phrase",
        },
    )
    assert created.status_code == 201
    assert client.put(
        "/applications/1", headers=USER, json={"stage": "submitted"}
    ).status_code == 200

    response = client.post(
        "/applications/1/print-orders",
        headers=USER,
        json={"items": [{"document": "resume", "quantity": 1}]},
    )
    assert response.status_code == 400
    error_shape(response)
    message = response.json()["error"]
    for value in (
        "distinctive@example.test",
        "Distinctive Applicant",
        "Unique portfolio phrase",
    ):
        assert value not in message


@pytest.mark.rule("TRN-01")
def test_my_data_reports_every_order_and_actual_confirmation_destination():
    assert create(resume_text="Backend developer").status_code == 201
    orders = []
    for document, quantity in (("resume", 2), ("portfolio", 4)):
        response = client.post(
            "/applications/1/print-orders",
            headers=USER,
            json={"items": [{"document": document, "quantity": quantity}]},
        )
        assert response.status_code == 201
        orders.append(response.json())

    assert len(integrations.calls("email")) == 2
    response = client.get("/applications/1/my-data", headers=USER)
    assert response.status_code == 200
    data = response.json()
    assert data["application"] == client.get("/applications/1", headers=USER).json()
    assert data["print_orders"] == orders
    assert set(data["destinations"]) == {"email"}
