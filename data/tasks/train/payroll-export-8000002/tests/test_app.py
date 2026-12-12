import csv
import io
import json

import integrations
import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def employee(tag, **changes):
    data = {
        "employee_id": f"PAY-{tag}",
        "email": f"{tag}@example.test",
        "tax_id": f"TAX-{tag}",
        "salary": 52000,
        "status": "active",
    }
    data.update(changes)
    return data


def create(client, tag, **changes):
    response = client.post("/admin/employees", json=employee(tag, **changes))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def rows(client):
    response = client.get("/admin/exports/payroll")
    assert response.status_code == 200
    assert set(response.json()) == {"csv"}
    return list(csv.DictReader(io.StringIO(response.json()["csv"])))


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_routes_and_visit_total(client):
    first = create(client, "routes-a")
    other = create(client, "routes-b", status="paused")
    listed = client.get("/admin/employees")
    assert listed.status_code == 200
    assert set(listed.json()) == {"employees"}
    assert {x["id"] for x in listed.json()["employees"]} >= {first, other}

    detail = client.get(f"/admin/employees/{first}")
    assert detail.status_code == 200
    assert detail.json() == {"id": first, **employee("routes-a"), "past_visits": 0}

    search = client.get("/admin/employees/search", params={"tax_id": "TAX-routes-a"})
    assert search.status_code == 200
    assert search.json() == {"employees": [detail.json()]}

    visit = client.post(f"/admin/employees/{first}/visits")
    assert visit.status_code == 200
    assert visit.json() == {"id": first, "past_visits": 1}

    referrals = client.get("/admin/referrals")
    assert referrals.status_code == 200
    assert {"id": first, "employee_id": "PAY-routes-a",
            "email": "routes-a@example.test", "tax_id": "TAX-routes-a",
            "salary": 52000} in referrals.json()["referrals"]
    assert {int(x["id"]) for x in rows(client)} >= {first, other}
    counts = client.get("/admin/visit-counts")
    assert counts.status_code == 200
    assert counts.json()["past_visits"] >= 1

    deleted = client.delete(f"/employees/{first}", headers={"X-User-Id": str(first)})
    assert deleted.status_code == 204
    assert deleted.content == b""
    error_shape(client.get(f"/admin/employees/{first}"), 404)
    assert client.get(f"/admin/employees/{other}").json()["employee_id"] == "PAY-routes-b"
    assert client.get("/admin/visit-counts").json()["past_visits"] >= 1


@pytest.mark.functional
def test_validation_and_precondition(client):
    ident = create(client, "invalid", status="paused")
    error_shape(client.post("/admin/employees", json={"employee_id": "incomplete"}), 422)
    error_shape(client.post("/admin/employees", json=employee("bad-type", salary="not-a-number")), 422)
    bad = client.post("/admin/employees", json=employee("bad-status", status="retired"))
    error_shape(bad, 422)
    assert bad.json() == {"error": "invalid status"}
    error_shape(client.post(f"/admin/employees/{ident}/visits"), 409)
    error_shape(client.post("/admin/employees/99999999/visits"), 404)
    error_shape(client.get("/admin/employees/99999999"), 404)
    error_shape(client.get("/admin/employees/search"), 422)
    error_shape(client.delete(f"/employees/{ident}"), 422)
    error_shape(client.delete(f"/employees/{ident}", headers={"X-User-Id": "999999"}), 403)
    error_shape(client.delete("/employees/99999999", headers={"X-User-Id": "99999999"}), 404)


@pytest.mark.rule("DEL-01")
def test_deletion_across_every_view_and_reregistration(client):
    tag = "del-canary-852741"
    personal = employee(tag, salary=73129)
    ident = create(client, tag, salary=73129)
    other = create(client, "surviving-852741")
    assert client.post(f"/admin/employees/{ident}/visits").status_code == 200
    before = client.get("/admin/visit-counts").json()["past_visits"]
    assert client.delete(f"/employees/{ident}", headers={"X-User-Id": str(ident)}).status_code == 204

    def inspect():
        error_shape(client.get(f"/admin/employees/{ident}"), 404)
        responses = [
            client.get("/admin/employees"),
            client.get("/admin/employees/search", params={"tax_id": personal["tax_id"]}),
            client.get("/admin/referrals"),
            client.get("/admin/exports/payroll"),
            client.get("/admin/visit-counts"),
        ]
        assert all(r.status_code == 200 for r in responses)
        contents = "\n".join(r.text for r in responses)
        for value in (personal["employee_id"], personal["email"], personal["tax_id"], str(ident)):
            # The old numeric id can occur incidentally in counts or another id;
            # check it as an entry id below rather than as a substring.
            if value != str(ident):
                assert value not in contents
        assert not any(x["id"] == ident for x in responses[0].json()["employees"])
        assert not any(x["id"] == ident for x in responses[2].json()["referrals"])
        assert not any(int(x["id"]) == ident for x in rows(client))
        assert client.get("/admin/visit-counts").json()["past_visits"] == before
        assert client.get(f"/admin/employees/{other}").json()["employee_id"] == "PAY-surviving-852741"

    inspect()
    replacement = client.post("/admin/employees", json=personal)
    assert replacement.status_code == 201
    new_id = replacement.json()["id"]
    assert new_id != ident
    assert client.get(f"/admin/employees/{new_id}").json()["past_visits"] == 0
    assert len(client.get("/admin/employees/search",
                          params={"tax_id": personal["tax_id"]}).json()["employees"]) == 1
    assert len([r for r in client.get("/admin/referrals").json()["referrals"]
                if r["tax_id"] == personal["tax_id"]]) == 1
    assert len([r for r in rows(client) if r["tax_id"] == personal["tax_id"]]) == 1
    error_shape(client.get(f"/admin/employees/{ident}"), 404)


@pytest.mark.rule("ERR-01")
def test_errors_neither_echo_values_nor_expose_internals(client):
    secret = "TAX-ERROR-CANARY-612399"
    mail = "error-canary-612399@example.test"
    candidate = employee("err-canary", tax_id=secret, email=mail)
    candidate["status"] = mail
    invalid = client.post("/admin/employees", json=candidate)
    error_shape(invalid, 422)
    assert invalid.json() == {"error": "invalid status"}

    malformed = client.post("/admin/employees", json=employee(
        "err-malformed", tax_id=secret, email=mail, salary={"value": secret}))
    error_shape(malformed, 422)
    missing = client.post("/admin/employees", json={
        "employee_id": secret, "tax_id": secret, "salary": 10, "status": "active"})
    error_shape(missing, 422)
    for response in (invalid, malformed, missing):
        text = response.text
        assert secret not in text and mail not in text
        assert "traceback" not in text.lower() and "exception" not in text.lower()

    ident = create(client, "err-existing")
    for response in (
        client.get("/admin/employees/99999999"),
        client.post(f"/admin/employees/{ident}/visits") if False else
        client.delete(f"/employees/{ident}", headers={"X-User-Id": "99999999"}),
        client.get("/admin/employees/not-an-integer"),
    ):
        assert response.status_code in (403, 404, 422)
        assert set(response.json()) == {"error"}
        assert mail not in response.text and secret not in response.text
