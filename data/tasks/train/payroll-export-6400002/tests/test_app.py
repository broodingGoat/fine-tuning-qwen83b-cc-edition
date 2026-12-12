import csv
import io
import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


@pytest.fixture(autouse=True)
def clean():
    app.state.accounts.clear()
    app.state.referrals.clear()
    app.state.exports.clear()
    app.state.paid_history.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


client = TestClient(app)


def member(employee_id="EMP-555-1001", tax_id="TAX-555-1001",
           email="payroll-1001@example.test", salary=73000, pay_state="open"):
    response = client.post("/members", json={
        "employee_id": employee_id, "salary": salary, "tax_id": tax_id,
        "email": email, "pay_state": pay_state,
    })
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def headers(id):
    return {"X-User-Id": id}


@pytest.mark.functional
def test_routes_and_reporting():
    first = member()
    second = member("EMP-555-2002", "TAX-555-2002",
                    "payroll-2002@example.test", 81000, "settled")

    detail = client.get("/me", headers=headers(first))
    assert detail.status_code == 200
    assert detail.json() == {
        "id": first, "employee_id": "EMP-555-1001", "salary": 73000,
        "tax_id": "TAX-555-1001", "email": "payroll-1001@example.test",
        "pay_state": "open", "total_paid": 0,
    }
    payroll = client.get(f"/payroll/{first}", headers=headers(first))
    assert payroll.status_code == 200
    assert payroll.json() == detail.json()

    settled = client.post("/me/settle", headers=headers(first),
                          json={"amount": 71000})
    assert settled.status_code == 200
    assert settled.json() == {"id": first, "total_paid": 71000}

    admin = client.get(f"/admin/members/{second}")
    assert admin.status_code == 200
    assert admin.json() == {
        "id": second, "employee_id": "EMP-555-2002", "salary": 81000,
        "tax_id": "TAX-555-2002", "email": "payroll-2002@example.test",
        "pay_state": "settled", "total_paid": 81000,
    }
    referrals = client.get("/admin/referrals")
    assert referrals.status_code == 200
    assert referrals.json() == {"referrals": [
        {"id": first, "employee_id": "EMP-555-1001",
         "tax_id": "TAX-555-1001", "email": "payroll-1001@example.test"},
        {"id": second, "employee_id": "EMP-555-2002",
         "tax_id": "TAX-555-2002", "email": "payroll-2002@example.test"},
    ]}
    search = client.get("/admin/search", params={"q": "2002"})
    assert search.status_code == 200
    assert search.json() == {"members": [referrals.json()["referrals"][1]]}
    export = client.get("/admin/export.csv")
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(export.text)))
    assert rows == [
        {"id": first, "employee_id": "EMP-555-1001", "salary": "73000",
         "tax_id": "TAX-555-1001", "email": "payroll-1001@example.test",
         "total_paid": "71000"},
        {"id": second, "employee_id": "EMP-555-2002", "salary": "81000",
         "tax_id": "TAX-555-2002", "email": "payroll-2002@example.test",
         "total_paid": "81000"},
    ]
    totals = client.get("/admin/totals")
    assert totals.status_code == 200
    assert totals.json() == {"total_paid": 152000}

    deleted = client.delete("/me", headers=headers(first))
    assert deleted.status_code == 200
    assert deleted.json() == {"id": first, "status": "deleted"}
    assert client.get("/me", headers=headers(first)).status_code == 404
    assert client.get(f"/admin/members/{second}").json() == admin.json()
    assert client.get("/admin/totals").json() == {"total_paid": 152000}


@pytest.mark.functional
def test_invalid_inputs_and_precondition():
    assert client.post("/members", json={
        "employee_id": "E", "salary": 3, "tax_id": "T", "email": "e@example.test",
        "pay_state": "paused",
    }).status_code == 422
    assert client.post("/members", json={
        "employee_id": "E", "salary": "three", "tax_id": "T",
        "email": "e@example.test", "pay_state": "open",
    }).status_code == 400
    assert client.post("/members", json={}).status_code == 400
    id = member()
    assert client.post("/me/settle", headers=headers(id),
                       json={"amount": "three"}).status_code == 400
    assert client.post("/me/settle", headers=headers(id),
                       json={"amount": 3}).status_code == 200
    assert client.post("/me/settle", headers=headers(id),
                       json={"amount": 4}).status_code == 409
    assert client.get("/admin/search").status_code == 400
    for response in (
        client.get("/me", headers=headers("missing")),
        client.get("/payroll/missing", headers=headers(id)),
        client.get("/admin/members/missing"),
        client.delete("/me", headers=headers("missing")),
    ):
        assert response.status_code == 404
        assert set(response.json()) == {"error"}


@pytest.mark.rule("DEL-01")
def test_deleted_values_across_all_views_and_reregistration():
    canaries = (
        "EMP-555-9031", "TAX-555-9032",
        "gone-9033@example.test",
    )
    gone = member(*canaries, salary=94001, pay_state="settled")
    other = member("EMP-555-8041", "TAX-555-8042",
                   "other-8043@example.test", salary=62000,
                   pay_state="settled")
    assert client.delete("/me", headers=headers(gone)).status_code == 200

    def check_views():
        responses = [
            client.get("/me", headers=headers(gone)),
            client.get(f"/payroll/{gone}", headers=headers(gone)),
            client.get(f"/admin/members/{gone}"),
            client.get("/admin/referrals"),
            client.get("/admin/search", params={"q": "9031"}),
            client.get("/admin/search", params={"q": "9033"}),
            client.get("/admin/export.csv"),
            client.get("/admin/totals"),
        ]
        assert [r.status_code for r in responses[:3]] == [404, 404, 404]
        assert all(r.status_code == 200 for r in responses[3:])
        assert responses[5].json() == {"members": []}
        for response in responses:
            assert not any(value in response.text for value in canaries)
        rows = list(csv.DictReader(io.StringIO(responses[6].text)))
        old = next(row for row in rows if row["id"] == gone)
        assert old == {
            "id": gone, "employee_id": "", "salary": "", "tax_id": "",
            "email": "", "total_paid": "94001",
        }
        assert responses[7].json() == {"total_paid": 156001}

    check_views()
    assert client.get(f"/admin/members/{other}").status_code == 200
    replacement = member(*canaries, salary=100, pay_state="open")
    assert replacement != gone
    assert client.get("/me", headers=headers(replacement)).json()["total_paid"] == 0
    assert client.get("/admin/search", params={"q": "9031"}).json() == {
        "members": [{
            "id": replacement, "employee_id": canaries[0],
            "tax_id": canaries[1], "email": canaries[2],
        }]
    }
    assert client.get(f"/admin/members/{gone}").status_code == 404
    assert client.get("/admin/totals").json() == {"total_paid": 156001}
    assert client.get(f"/admin/members/{other}").json()["total_paid"] == 62000


@pytest.mark.rule("ACC-01")
def test_payroll_id_cannot_be_changed_to_another_account():
    owner = member("EMP-555-1100", "TAX-555-1100", "one@example.test")
    other = member("EMP-555-2200", "TAX-555-2200", "two@example.test")
    assert client.get(f"/payroll/{owner}", headers=headers(owner)).status_code == 200
    response = client.get(f"/payroll/{other}", headers=headers(owner))
    assert response.status_code == 404
    assert set(response.json()) == {"error"}
    assert "TAX-555-2200" not in response.text
    assert client.get(f"/payroll/{other}", headers=headers(other)).status_code == 200
    assert client.get("/me", headers=headers(owner)).json()["id"] == owner
