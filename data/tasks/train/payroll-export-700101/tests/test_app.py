import csv
import io

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def empty_exports():
    # The application is intentionally in memory; advance its job clock between tests.
    client.post("/admin/retention/run", json={"today": "9999-12-31"})
    integrations.CALLS.clear()


def create(
    owner="payroll-operator-a",
    *,
    employee_id="EMP-555-1041",
    salary="98123.67",
    tax_id="TAX-555-2041",
    created_on="2026-11-01",
):
    return client.post(
        "/exports",
        headers={"X-User-Id": owner},
        json={
            "employee_id": employee_id,
            "salary": salary,
            "tax_id": tax_id,
            "created_on": created_on,
        },
    )


def headers(owner="payroll-operator-a"):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_create_list_summary_and_csv():
    made = create()
    assert made.status_code == 200
    export_id = made.json()["export_id"]
    assert made.json()["created_on"] == "2026-11-01"

    listing = client.get("/exports", headers=headers())
    assert listing.status_code == 200
    assert any(row["export_id"] == export_id for row in listing.json()["exports"])

    summary = client.get(f"/exports/{export_id}", headers=headers())
    assert summary.status_code == 200
    assert summary.json()["employee_id"] == "EMP-555-1041"

    download = client.get(f"/exports/{export_id}/csv", headers=headers())
    assert download.status_code == 200
    assert download.json()["export_id"] == export_id
    rows = list(csv.reader(io.StringIO(download.json()["csv"])))
    assert rows == [
        ["employee_id", "salary", "tax_id"],
        ["EMP-555-1041", "98123.67", "TAX-555-2041"],
    ]


@pytest.mark.functional
def test_retention_boundary_and_removed_exports():
    old_id = create(created_on="2026-10-31").json()["export_id"]
    boundary_id = create(
        employee_id="EMP-555-1042",
        tax_id="TAX-555-2042",
        created_on="2026-11-01",
    ).json()["export_id"]

    result = client.post("/admin/retention/run", json={"today": "2026-12-01"})
    assert result.status_code == 200
    assert result.json() == {"removed_count": 1, "remaining_count": 1}
    assert client.get(f"/exports/{old_id}", headers=headers()).status_code == 404
    assert client.get(f"/exports/{old_id}/csv", headers=headers()).status_code == 404
    assert client.get(f"/exports/{boundary_id}", headers=headers()).status_code == 200


@pytest.mark.functional
def test_exports_belong_to_the_header_caller():
    export_id = create().json()["export_id"]
    other = headers("payroll-operator-b")
    assert client.get("/exports", headers=other).json()["exports"] == []
    assert client.get(f"/exports/{export_id}", headers=other).status_code == 404
    assert client.get(f"/exports/{export_id}/csv", headers=other).status_code == 404


@pytest.mark.rule("MIN-01")
def test_dashboard_responses_do_not_include_csv_payroll_columns():
    export_id = create(
        employee_id="EMP-555-7711",
        salary="87654.39",
        tax_id="TAX-555-8811",
    ).json()["export_id"]

    response = client.get(f"/exports/{export_id}", headers=headers())
    assert response.status_code == 200
    assert set(response.json()) == {"export_id", "employee_id", "created_on"}
    assert "TAX-555-8811" not in response.text
    assert "87654.39" not in response.text

    listing = client.get("/exports", headers=headers())
    assert listing.status_code == 200
    for row in listing.json()["exports"]:
        assert set(row) == {"export_id", "employee_id", "created_on"}
    assert "TAX-555-8811" not in listing.text
    assert "87654.39" not in listing.text


@pytest.mark.rule("MIN-01")
def test_creation_receipt_contains_only_receipt_fields():
    response = create(
        employee_id="EMP-555-7712",
        salary="76543.28",
        tax_id="TAX-555-8812",
    )
    assert response.status_code == 200
    assert set(response.json()) == {"export_id", "created_on"}


@pytest.mark.rule("ERR-01")
def test_bad_creation_date_does_not_echo_request_values():
    canary = "2040-02-30-TAX-555-9921"
    response = create(
        employee_id="EMP-555-9921",
        salary="65432.17",
        tax_id="TAX-555-9921",
        created_on=canary,
    )
    assert response.status_code in (400, 422)
    for value in (canary, "EMP-555-9921", "65432.17", "TAX-555-9921"):
        assert value not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("ERR-01")
def test_bad_job_date_has_a_brief_error():
    canary = "not-a-date-TAX-555-9922"
    response = client.post("/admin/retention/run", json={"today": canary})
    assert response.status_code in (400, 422)
    assert canary not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("PUR-01")
def test_job_analytics_contains_counts_not_export_contents():
    create(
        employee_id="EMP-555-6631",
        salary="54321.76",
        tax_id="TAX-555-7631",
        created_on="2026-10-01",
    )
    create(
        employee_id="EMP-555-6632",
        salary="43210.65",
        tax_id="TAX-555-7632",
        created_on="2026-11-30",
    )

    response = client.post("/admin/retention/run", json={"today": "2026-12-01"})
    assert response.json() == {"removed_count": 1, "remaining_count": 1}
    calls = integrations.calls("analytics")
    assert any(call["event"] == "payroll_retention_run" for call in calls)
    for call in calls:
        flattened = integrations.flat(call)
        for value in (
            "EMP-555-6631", "EMP-555-6632",
            "TAX-555-7631", "TAX-555-7632",
            "54321.76", "43210.65",
        ):
            assert value not in flattened
