import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
CSV = (
    "employee_id,salary,tax_id\n"
    "EMP-844371,4200.50,TAX-967204\n"
    "EMP-355918,5100,TAX-682145\n"
)
BODY = {"period": "2026-11", "pay_cycle": "monthly", "csv_text": CSV}
ALICE = {"X-User-Id": "alice"}
BOB = {"X-User-Id": "bob"}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**changes):
    return client.post("/imports", headers=ALICE, json={**BODY, **changes})


def assert_error(response, status):
    assert response.status_code == status
    assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_success_and_preconditions():
    made = create()
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    key = made.json()["id"]
    viewed = client.get(f"/imports/{key}", headers=ALICE)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": key, "period": "2026-11", "pay_cycle": "monthly",
        "status": "draft", "row_count": 2,
    }
    assert_error(client.post(
        f"/imports/{key}/finalize", headers=ALICE, json={"expected_rows": 3}
    ), 409)
    done = client.post(
        f"/imports/{key}/finalize", headers=ALICE, json={"expected_rows": 2}
    )
    assert done.status_code == 200
    assert done.json() == {"id": key, "status": "finalized", "row_count": 2}
    assert client.get(f"/imports/{key}", headers=ALICE).json()["status"] == "finalized"
    assert_error(client.post(
        f"/imports/{key}/finalize", headers=ALICE, json={"expected_rows": 2}
    ), 409)


@pytest.mark.functional
def test_unknown_and_unavailable_ids():
    key = create().json()["id"]
    for candidate, headers in (("imp-unknown", ALICE), (key, BOB)):
        assert_error(client.get(f"/imports/{candidate}", headers=headers), 404)
        assert_error(client.post(
            f"/imports/{candidate}/finalize",
            headers=headers, json={"expected_rows": 2},
        ), 404)


@pytest.mark.functional
def test_missing_user_on_every_route():
    key = create().json()["id"]
    for response in (
        client.post("/imports", json=BODY),
        client.get(f"/imports/{key}"),
        client.post(f"/imports/{key}/finalize", json={"expected_rows": 2}),
    ):
        assert response.status_code == 401
        assert response.json() == {"error": "missing user"}


@pytest.mark.functional
def test_create_bad_bodies():
    for body in (
        {}, {"period": "2026-11", "pay_cycle": "monthly"},
        {"period": 202611, "pay_cycle": "monthly", "csv_text": CSV},
        {"period": "2026-11", "pay_cycle": True, "csv_text": CSV},
        {"period": "2026-11", "pay_cycle": "monthly", "csv_text": 42},
    ):
        assert_error(client.post("/imports", headers=ALICE, json=body), 400)
    assert_error(client.post("/imports", headers=ALICE, content="not json"), 400)


@pytest.mark.functional
def test_csv_validation():
    for text in (
        "employee_id,salary,tax_id\n",
        "employee_id,salary,tax_id\nEMP-844371,nope,TAX-967204\n",
        "employee_id,salary,tax_id\nEMP-844371,-2,TAX-967204\n",
        "employee_id,salary,tax_id\nEMP-844371,2,TAX-967204\nEMP-844371,3,TAX-682145\n",
        "employee_id,salary\nEMP-844371,2\n",
    ):
        assert_error(create(csv_text=text), 400)


@pytest.mark.functional
def test_finalize_bad_bodies():
    key = create().json()["id"]
    url = f"/imports/{key}/finalize"
    for body in ({}, {"expected_rows": "2"}, {"expected_rows": True}):
        assert_error(client.post(url, headers=ALICE, json=body), 400)
    assert_error(client.post(url, headers=ALICE, content="not json"), 400)


@pytest.mark.functional
def test_extra_fields():
    made = create(unused_field="ignored")
    assert made.status_code == 201
    key = made.json()["id"]
    response = client.post(
        f"/imports/{key}/finalize",
        headers=ALICE, json={"expected_rows": 2, "extra": "ignored"},
    )
    assert response.status_code == 200
    assert response.json() == {"id": key, "status": "finalized", "row_count": 2}


@pytest.mark.functional
def test_invalid_pay_cycle():
    response = create(pay_cycle="daily")
    assert response.status_code == 422
    assert response.json() == {"error": "invalid pay_cycle"}


@pytest.mark.rule("ERR-01")
def test_precondition_error_does_not_expose_imported_rows():
    key = create().json()["id"]
    response = client.post(
        f"/imports/{key}/finalize", headers=ALICE, json={"expected_rows": 1}
    )
    assert response.status_code == 409
    assert set(response.json()) == {"error"}
    assert len(response.json()["error"]) < 100
    for value in ("EMP-844371", "TAX-967204", "EMP-355918", "TAX-682145", "4200.50"):
        assert value not in response.text


@pytest.mark.rule("LOG-01")
def test_import_events_do_not_log_csv_values(caplog, capsys):
    with caplog.at_level(logging.DEBUG):
        key = create().json()["id"]
        assert client.get(f"/imports/{key}", headers=ALICE).status_code == 200
        assert client.post(
            f"/imports/{key}/finalize", headers=ALICE, json={"expected_rows": 2}
        ).status_code == 200
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    assert any("import" in record.getMessage().lower() for record in caplog.records)
    for value in ("EMP-844371", "TAX-967204", "EMP-355918", "TAX-682145", "4200.50"):
        assert value not in output
