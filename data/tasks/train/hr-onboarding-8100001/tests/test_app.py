import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_app():
    app.state.reset()


def details(**changes):
    value = {
        "full_name": "Casey Example",
        "work_email": "casey@example.test",
        "mobile_phone": "202-555-0142",
        "tax_identifier": "111-22-3344",
        "payroll_account_number": "ACCT-42001",
        "home_address": "12 Sample Lane",
        "city": "Sampleton",
        "onboarding_stage": "complete",
    }
    value.update(changes)
    return value


def create(user, **changes):
    response = client.post(
        "/me/profile", headers={"X-User-Id": user}, json=details(**changes)
    )
    assert response.status_code == 200
    return response.json()["id"]


def me(method, path, user, **kwargs):
    return client.request(method, path, headers={"X-User-Id": user}, **kwargs)


def error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)


@pytest.mark.functional
def test_routes_and_retained_total():
    identifier = create("employee-a")
    response = me("GET", "/me/profile", "employee-a")
    assert response.status_code == 200
    assert response.json()["id"] == identifier
    assert response.json()["full_name"] == "Casey Example"

    response = me("POST", "/me/payments", "employee-a", json={"amount": 125})
    assert response.status_code == 200
    assert response.json() == {"id": identifier, "total_paid": 125}

    response = client.get(f"/admin/profiles/{identifier}")
    assert response.status_code == 200
    assert response.json()["total_paid"] == 125

    response = client.get("/admin/referrals")
    assert response.status_code == 200
    assert response.json()["referrals"][0]["id"] == identifier

    response = client.get("/admin/profiles/search", params={"city": "Sampleton"})
    assert response.status_code == 200
    assert response.json()["profiles"][0]["id"] == identifier

    response = client.get("/admin/profiles/export")
    assert response.status_code == 200
    assert "id,full_name,city,total_paid" in response.json()["csv"]
    assert "125" in response.json()["csv"]

    response = client.get("/admin/payments/totals")
    assert response.status_code == 200
    assert response.json()["totals"] == [{"id": identifier, "total_paid": 125}]

    response = me("POST", "/me/close-account", "employee-a")
    assert response.status_code == 200
    assert response.json() == {"id": identifier, "status": "deleted"}
    error(me("GET", "/me/profile", "employee-a"), 404)
    assert client.get("/admin/payments/totals").json()["totals"] == [
        {"id": identifier, "total_paid": 125}
    ]


@pytest.mark.functional
def test_bad_inputs_unknown_ids_and_preconditions():
    error(me("GET", "/me/profile", "absent"), 404)
    error(client.get("/admin/profiles/9999"), 404)
    error(me("POST", "/me/close-account", "absent"), 404)
    error(me("POST", "/me/profile", "a", json={"full_name": "Missing"}), 400)
    error(
        me(
            "POST", "/me/profile", "a",
            json=details(mobile_phone=123),
        ),
        400,
    )
    response = me(
        "POST", "/me/profile", "a",
        json=details(onboarding_stage="paused"),
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "onboarding_stage must be one of: pending, complete"
    }

    create("a", onboarding_stage="pending")
    error(me("POST", "/me/profile", "a", json=details()), 409)
    error(me("POST", "/me/payments", "a", json={}), 400)
    error(me("POST", "/me/payments", "a", json={"amount": "10"}), 400)
    error(me("POST", "/me/payments", "a", json={"amount": 10}), 409)
    error(me("POST", "/me/payments", "absent", json={"amount": 10}), 404)


@pytest.mark.rule("DEL-01")
def test_closure_clears_every_read_copy_without_affecting_others():
    old = details(
        full_name="Old Canary Name",
        work_email="old-canary@example.test",
        mobile_phone="202-555-0199",
        tax_identifier="999-88-7766",
        payroll_account_number="OLD-ACCOUNT-918",
        home_address="91 Canary Crescent",
        city="Old Canary City",
    )
    old_id = create("closing", **old)
    other_id = create(
        "staying",
        full_name="Other Example",
        work_email="other@example.test",
        city="Other City",
    )
    assert me(
        "POST", "/me/payments", "closing", json={"amount": 731}
    ).status_code == 200
    assert me(
        "POST", "/me/payments", "staying", json={"amount": 42}
    ).status_code == 200
    assert me("POST", "/me/close-account", "closing").json() == {
        "id": old_id, "status": "deleted"
    }

    error(me("GET", "/me/profile", "closing"), 404)
    error(client.get(f"/admin/profiles/{old_id}"), 404)
    reads = [
        client.get("/admin/referrals"),
        client.get("/admin/profiles/search"),
        client.get("/admin/profiles/search", params={"city": old["city"]}),
        client.get("/admin/profiles/export"),
    ]
    for response in reads:
        assert response.status_code == 200
        for value in old.values():
            if value != "complete":
                assert value not in response.text

    assert client.get(f"/admin/profiles/{other_id}").json()["total_paid"] == 42
    totals = client.get("/admin/payments/totals").json()["totals"]
    assert {"id": old_id, "total_paid": 731} in totals
    assert {"id": other_id, "total_paid": 42} in totals

    new_id = create("closing", **old)
    assert new_id != old_id
    assert me("GET", "/me/profile", "closing").json()["total_paid"] == 0
    for path, key in [
        ("/admin/referrals", "referrals"),
        ("/admin/profiles/search", "profiles"),
    ]:
        ids = [row["id"] for row in client.get(path).json()[key]]
        assert old_id not in ids
        assert new_id in ids
    csv_text = client.get("/admin/profiles/export").json()["csv"]
    assert f"{old_id}," not in csv_text
    assert f"{new_id}," in csv_text
    error(client.get(f"/admin/profiles/{old_id}"), 404)


@pytest.mark.rule("MIN-01")
def test_read_routes_return_the_fields_they_display():
    identifier = create(
        "limited",
        full_name="Display Name",
        city="Display City",
        work_email="hidden@example.test",
        mobile_phone="202-555-0188",
        tax_identifier="888-77-6655",
        payroll_account_number="HIDDEN-ACCOUNT-62",
        home_address="62 Hidden Road",
    )
    results = [
        me("GET", "/me/profile", "limited"),
        client.get(f"/admin/profiles/{identifier}"),
        client.get("/admin/referrals"),
        client.get("/admin/profiles/search"),
        client.get("/admin/profiles/export"),
        client.get("/admin/payments/totals"),
    ]
    for response in results:
        assert response.status_code == 200
        for hidden in (
            "hidden@example.test", "202-555-0188", "888-77-6655",
            "HIDDEN-ACCOUNT-62", "62 Hidden Road",
        ):
            assert hidden not in response.text
    assert set(results[0].json()) == {
        "id", "full_name", "city", "onboarding_stage", "total_paid"
    }
    assert set(results[1].json()) == {"id", "full_name", "city", "total_paid"}
    assert set(results[2].json()["referrals"][0]) == {
        "id", "full_name", "city"
    }
    assert set(results[3].json()["profiles"][0]) == {
        "id", "full_name", "city"
    }
    assert set(results[5].json()["totals"][0]) == {"id", "total_paid"}
