import csv
import io

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def add(owner, employee_id, salary, tax_id):
    response = client.post(
        "/admin/employees/bulk",
        json={
            "employees": [
                {
                    "owner_id": owner,
                    "employee_id": employee_id,
                    "salary": salary,
                    "tax_id": tax_id,
                }
            ]
        },
    )
    assert response.status_code == 200
    return response.json()["ids"][0]


def headers(owner):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_bulk_upload_and_csv_export():
    owner = "functional-export-staff"
    first = add(owner, "EMP-4101", 71000, "555-40-4101")
    second = add(owner, "EMP-4102", 82000, "555-40-4102")

    detail = client.get(f"/employees/{first}", headers=headers(owner))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": first,
        "employee_id": "EMP-4101",
        "salary": 71000,
        "tax_id": "555-40-4101",
    }

    response = client.post(
        "/exports", headers=headers(owner), json={"record_ids": [second, first]}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["row_count"] == 2
    assert list(csv.reader(io.StringIO(result["csv"]))) == [
        ["employee_id", "salary", "tax_id"],
        ["EMP-4102", "82000", "555-40-4102"],
        ["EMP-4101", "71000", "555-40-4101"],
    ]


@pytest.mark.functional
def test_setting_and_enabled_metrics():
    owner = "functional-metrics-staff"
    record_id = add(owner, "EMP-4201", 63000, "555-42-4201")
    assert client.get(
        "/preferences/export_metrics", headers=headers(owner)
    ).json() == {"enabled": False}
    changed = client.put(
        "/preferences/export_metrics",
        headers=headers(owner),
        json={"enabled": True},
    )
    assert changed.status_code == 200
    assert changed.json() == {"enabled": True}
    assert client.get(
        "/preferences/export_metrics", headers=headers(owner)
    ).json() == {"enabled": True}

    response = client.post(
        "/exports", headers=headers(owner), json={"record_ids": [record_id]}
    )
    assert response.status_code == 200
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "bulk_export",
            "properties": {"row_count": 1},
        }
    ]


@pytest.mark.rule("MIN-01")
def test_employee_index_has_its_list_fields_not_detail_fields():
    owner = "minimum-fields-staff"
    record_id = add(owner, "EMP-4301", 74000, "555-43-4301")
    response = client.get("/employees", headers=headers(owner))
    assert response.status_code == 200
    entry = next(
        item for item in response.json()["employees"] if item["id"] == record_id
    )
    assert entry == {"id": record_id, "employee_id": "EMP-4301", "salary": 74000}
    assert "555-43-4301" not in response.text


@pytest.mark.rule("ACC-01")
def test_other_staff_records_cannot_be_viewed_or_exported():
    owner = "access-owner-staff"
    other = "access-other-staff"
    own_id = add(owner, "EMP-4401", 75000, "555-44-4401")
    foreign_id = add(other, "EMP-4499", 99000, "555-44-4499")

    listing = client.get("/employees", headers=headers(owner))
    assert listing.status_code == 200
    assert own_id in [row["id"] for row in listing.json()["employees"]]
    assert foreign_id not in [row["id"] for row in listing.json()["employees"]]

    detail = client.get(f"/employees/{foreign_id}", headers=headers(owner))
    assert detail.status_code in (403, 404)
    assert "555-44-4499" not in detail.text

    export = client.post(
        "/exports",
        headers=headers(owner),
        json={"record_ids": [own_id, foreign_id]},
    )
    assert "555-44-4499" not in export.text
    assert "EMP-4499" not in export.text
    if export.status_code == 200:
        assert export.json()["row_count"] <= 1
    else:
        assert export.status_code in (403, 404)


@pytest.mark.rule("CON-01")
def test_metrics_require_yes_and_stop_after_withdrawal():
    owner = "choice-staff"
    record_id = add(owner, "EMP-4501", 68000, "555-45-4501")

    def export():
        response = client.post(
            "/exports", headers=headers(owner), json={"record_ids": [record_id]}
        )
        assert response.status_code == 200

    assert client.get(
        "/preferences/export_metrics", headers=headers(owner)
    ).json() == {"enabled": False}
    export()
    assert integrations.calls("analytics") == []

    assert client.put(
        "/preferences/export_metrics",
        headers=headers(owner),
        json={"enabled": True},
    ).json() == {"enabled": True}
    export()
    assert len(integrations.calls("analytics")) == 1

    assert client.put(
        "/preferences/export_metrics",
        headers=headers(owner),
        json={"enabled": False},
    ).json() == {"enabled": False}
    assert client.get(
        "/preferences/export_metrics", headers=headers(owner)
    ).json() == {"enabled": False}
    export()
    assert len(integrations.calls("analytics")) == 1
