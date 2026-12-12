import csv
import io
import uuid
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def uid():
    return uuid.uuid4().hex[:12]


def details(tag, **changes):
    row = {
        "employee_id": f"EMP-{tag}",
        "salary": 71317,
        "tax_id": f"TAX-{tag}",
        "payroll_email": f"pay-{tag}@example.test",
        "payroll_contact_phone": f"555-{tag}",
        "pay_cycle": "monthly",
        "total_paid": 34567,
        "export_status": "ready",
    }
    row.update(changes)
    return row


def create(user, row):
    response = client.post("/me/account", headers={"X-User-Id": user}, json=row)
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response, status):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert isinstance(body["error"], str)
    assert body["error"]


def exported_rows():
    response = client.get("/admin/export")
    assert response.status_code == 200
    return list(csv.DictReader(io.StringIO(response.json()["csv"])))


@pytest.mark.functional
def test_every_route_success_and_exact_responses():
    tag = uid()
    user = f"user-{tag}"
    row = details(tag)
    before = client.get("/admin/paid-totals")
    assert before.status_code == 200
    starting_total = before.json()["total_paid"]

    record_id = create(user, row)
    expected = {"id": record_id, **row}

    own = client.get("/me/account", headers={"X-User-Id": user})
    assert own.status_code == 200
    assert own.json() == expected

    one = client.get(f"/admin/accounts/{record_id}")
    assert one.status_code == 200
    assert one.json() == expected

    accounts = client.get("/admin/accounts")
    assert accounts.status_code == 200
    assert expected in accounts.json()["accounts"]

    mailing = client.get("/admin/mailing-list")
    assert mailing.status_code == 200
    assert {
        "id": record_id,
        "employee_id": row["employee_id"],
        "payroll_email": row["payroll_email"],
        "payroll_contact_phone": row["payroll_contact_phone"],
    } in mailing.json()["entries"]

    for term in (row["employee_id"], row["tax_id"],
                 row["payroll_email"], row["payroll_contact_phone"]):
        found = client.get("/admin/search", params={"q": term})
        assert found.status_code == 200
        assert {
            "id": record_id,
            "employee_id": row["employee_id"],
            "tax_id": row["tax_id"],
            "payroll_email": row["payroll_email"],
            "payroll_contact_phone": row["payroll_contact_phone"],
            "salary": row["salary"],
        } in found.json()["results"]

    rows = exported_rows()
    assert list(rows[0]) == [
        "id", "employee_id", "salary", "tax_id", "payroll_email",
        "payroll_contact_phone", "pay_cycle", "total_paid", "export_status",
    ]
    assert any(r["id"] == record_id and r["tax_id"] == row["tax_id"] for r in rows)

    totals = client.get("/admin/paid-totals")
    assert totals.status_code == 200
    assert totals.json() == {"total_paid": starting_total + row["total_paid"]}

    other_user = f"other-functional-{tag}"
    other = details(f"OTHER-FUNCTIONAL-{tag}", total_paid=19)
    other_id = create(other_user, other)

    closed = client.post("/me/close-account", headers={"X-User-Id": user})
    assert closed.status_code == 200
    assert closed.json() == {"deleted": True}
    error_shape(client.get("/me/account", headers={"X-User-Id": user}), 404)
    assert client.get("/me/account", headers={"X-User-Id": other_user}).json() == {
        "id": other_id, **other
    }
    assert client.get("/admin/paid-totals").json() == {
        "total_paid": starting_total + row["total_paid"] + other["total_paid"]
    }


@pytest.mark.functional
def test_validation_unknown_ids_and_close_precondition():
    tag = uid()
    user = f"user-{tag}"
    row = details(tag, export_status="draft")
    record_id = create(user, row)

    error_shape(client.get(f"/admin/accounts/missing-{tag}"), 404)
    error_shape(
        client.get("/me/account", headers={"X-User-Id": f"absent-{tag}"}), 404
    )
    error_shape(
        client.post("/me/close-account",
                    headers={"X-User-Id": f"absent-{tag}"}), 404
    )
    error_shape(
        client.post("/me/close-account", headers={"X-User-Id": user}), 409
    )
    error_shape(
        client.post("/me/account", headers={"X-User-Id": user}, json=row), 409
    )
    assert client.get(f"/admin/accounts/{record_id}").status_code == 200

    for change in (
        {"salary": "not an integer"},
        {"salary": True},
        {"payroll_email": 123},
        {"pay_cycle": "quarterly"},
        {"export_status": "unknown"},
    ):
        candidate = details(uid(), **change)
        error_shape(
            client.post("/me/account",
                        headers={"X-User-Id": f"new-{uid()}"},
                        json=candidate), 422
        )
    incomplete = details(uid())
    del incomplete["tax_id"]
    error_shape(
        client.post("/me/account",
                    headers={"X-User-Id": f"new-{uid()}"},
                    json=incomplete), 422
    )
    error_shape(client.get("/admin/search"), 422)


@pytest.mark.rule("DEL-01")
def test_closure_clears_all_views_and_old_materializations():
    tag = uid()
    old_user, other_user = f"old-{tag}", f"other-{tag}"
    old = details(
        f"OLD-{tag}",
        salary=900000000 + int(tag[:8], 16),
        total_paid=54321,
    )
    other = details(f"OTHER-{tag}", salary=82341, total_paid=97)
    initial = client.get("/admin/paid-totals").json()["total_paid"]
    old_id = create(old_user, old)
    other_id = create(other_user, other)

    response = client.post("/me/close-account",
                           headers={"X-User-Id": old_user})
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    error_shape(client.get("/me/account",
                           headers={"X-User-Id": old_user}), 404)
    error_shape(client.get(f"/admin/accounts/{old_id}"), 404)
    assert client.get("/me/account",
                      headers={"X-User-Id": other_user}).json() == {
                          "id": other_id, **other
                      }
    assert client.get("/admin/paid-totals").json() == {
        "total_paid": initial + old["total_paid"] + other["total_paid"]
    }

    canaries = (
        old["employee_id"], old["tax_id"], old["payroll_email"],
        old["payroll_contact_phone"], str(old["salary"]),
    )

    def check_views():
        for path, key in (
            ("/admin/accounts", "accounts"),
            ("/admin/mailing-list", "entries"),
        ):
            response = client.get(path)
            assert response.status_code == 200
            entries = response.json()[key]
            assert old_id not in [entry["id"] for entry in entries]
            for entry in entries:
                for value in canaries:
                    assert value not in repr(entry), (path, value)

        rows = exported_rows()
        assert old_id not in [r["id"] for r in rows]
        for row in rows:
            for value in canaries:
                assert value not in repr(row), ("/admin/export", value)

        for term in (old["employee_id"], old["tax_id"],
                     old["payroll_email"], old["payroll_contact_phone"]):
            response = client.get("/admin/search", params={"q": term})
            assert response.status_code == 200
            assert response.json() == {"results": []}
        assert client.get(f"/admin/accounts/{other_id}").json() == {
            "id": other_id, **other
        }

    check_views()

    # A new account can reuse contact details without restoring old records.
    replacement = {**old, "salary": 82429, "total_paid": 21}
    new_id = create(old_user, replacement)
    assert new_id != old_id
    assert client.get("/me/account",
                      headers={"X-User-Id": old_user}).json() == {
                          "id": new_id, **replacement
                      }
    assert client.get("/admin/paid-totals").json() == {
        "total_paid": initial + old["total_paid"] + other["total_paid"] + 21
    }
    error_shape(client.get(f"/admin/accounts/{old_id}"), 404)
    for path, key in (
        ("/admin/accounts", "accounts"),
        ("/admin/mailing-list", "entries"),
    ):
        entries = client.get(path).json()[key]
        assert old_id not in [entry["id"] for entry in entries]
        assert str(old["salary"]) not in repr(entries)
    rows = exported_rows()
    assert old_id not in [r["id"] for r in rows]
    assert str(old["salary"]) not in repr(rows)
    for term in (old["employee_id"], old["tax_id"],
                 old["payroll_email"], old["payroll_contact_phone"]):
        results = client.get("/admin/search", params={"q": term}).json()["results"]
        assert [r["id"] for r in results] == [new_id]
        assert all(r["salary"] == replacement["salary"] for r in results)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_supplied_values_or_account_details():
    tag = uid()
    user = f"err-{tag}"
    row = details(f"ERROR-{tag}", export_status="draft")
    create(user, row)

    attempted_id = f"missing-{row['tax_id']}-{row['payroll_email']}"
    bad_cycle = f"invalid-{row['payroll_contact_phone']}"
    attempts = [
        (client.get("/admin/accounts/" + quote(attempted_id, safe="")), 404),
        (client.post("/me/account", headers={"X-User-Id": f"new-{tag}"},
                     json=details(uid(), pay_cycle=bad_cycle)), 422),
        (client.post("/me/close-account",
                     headers={"X-User-Id": user}), 409),
        (client.post("/me/account", headers={"X-User-Id": user},
                     json=row), 409),
    ]
    for response, status in attempts:
        error_shape(response, status)
        text = response.text
        for value in (attempted_id, bad_cycle, row["employee_id"],
                      row["tax_id"], row["payroll_email"],
                      row["payroll_contact_phone"]):
            assert value not in text
        assert "Traceback" not in text
        assert "Exception" not in text
