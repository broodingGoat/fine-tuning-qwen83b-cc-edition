import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_app():
    app.state.reset()


def details(**changes):
    data = {
        "full_name": "Avery Example",
        "work_email": "avery@example.test",
        "mobile_phone": "202-555-0142",
        "birth_date": "1991-04-17",
        "national_id_number": "900-12-3456",
        "payroll_iban": "GB82 TEST 1234 5698 7654 32",
        "street_address": "14 Example Terrace",
        "city": "Northport",
        "onboarding_stage": "ready",
    }
    data.update(changes)
    return data


def register(user, **changes):
    response = client.post(
        "/onboarding", headers={"X-User-Id": user}, json=details(**changes)
    )
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_all_routes_and_other_employee_survives_close():
    first = register("employee-a")
    second = register(
        "employee-b",
        full_name="Blair Example",
        work_email="blair@example.test",
        city="Southport",
    )
    assert first != second

    own = client.get("/me", headers={"X-User-Id": "employee-a"})
    assert own.status_code == 200
    assert own.json()["full_name"] == "Avery Example"

    staff = client.get(f"/admin/onboarding/{first}")
    assert staff.status_code == 200
    assert staff.json()["id"] == first

    mailing = client.get("/admin/mailing-list")
    assert mailing.status_code == 200
    assert {entry["id"] for entry in mailing.json()["entries"]} == {first, second}

    search = client.get("/admin/search", params={"city": "Northport"})
    assert search.status_code == 200
    assert [entry["id"] for entry in search.json()["entries"]] == [first]

    exported = client.get("/admin/export")
    assert exported.status_code == 200
    assert {entry["id"] for entry in exported.json()["entries"]} == {first, second}

    closed = client.post("/me/close-account", headers={"X-User-Id": "employee-a"})
    assert closed.status_code == 200
    assert closed.json() == {"id": first, "status": "deleted"}
    assert client.get("/me", headers={"X-User-Id": "employee-a"}).status_code == 404
    assert client.get(f"/admin/onboarding/{first}").status_code == 404

    other = client.get("/me", headers={"X-User-Id": "employee-b"})
    assert other.status_code == 200
    assert other.json()["id"] == second
    assert other.json()["full_name"] == "Blair Example"
    assert client.get(f"/admin/onboarding/{second}").status_code == 200


@pytest.mark.functional
def test_validation_unknown_id_and_draft_precondition():
    assert client.get("/admin/onboarding/99999").status_code == 404
    assert client.get("/me", headers={"X-User-Id": "absent"}).status_code == 404
    assert client.post("/onboarding", json=details()).status_code == 400

    missing = details()
    del missing["payroll_iban"]
    assert client.post(
        "/onboarding", headers={"X-User-Id": "missing"}, json=missing
    ).status_code == 400
    assert client.post(
        "/onboarding",
        headers={"X-User-Id": "typed"},
        json=details(mobile_phone=123),
    ).status_code == 400

    bad_stage = client.post(
        "/onboarding",
        headers={"X-User-Id": "stage"},
        json=details(onboarding_stage="finished"),
    )
    assert bad_stage.status_code == 400
    assert bad_stage.json() == {
        "error": "onboarding_stage must be one of: draft, ready"
    }
    assert client.get("/admin/search").status_code == 400

    register("draft-worker", onboarding_stage="draft")
    assert client.post(
        "/me/close-account", headers={"X-User-Id": "draft-worker"}
    ).status_code == 400
    assert client.get("/me", headers={"X-User-Id": "draft-worker"}).status_code == 200
    assert client.post(
        "/onboarding", headers={"X-User-Id": "draft-worker"}, json=details()
    ).status_code == 400


@pytest.mark.rule("DEL-01")
def test_close_account_clears_every_read_surface_and_old_entries_do_not_return():
    old = details(
        full_name="Canary Cedar Name",
        work_email="canary-cedar@example.test",
        mobile_phone="202-555-0188",
        birth_date="1983-11-26",
        national_id_number="901-77-8642",
        payroll_iban="GB29 CEDR 8888 7777 6666 55",
        street_address="88 Canary Cedar Walk",
        city="Cedarhaven",
    )
    old_id = register("cedar-worker", **old)
    other_id = register(
        "other-worker",
        full_name="Unaffected Worker",
        work_email="other@example.test",
        city="Eastport",
    )

    result = client.post("/me/close-account", headers={"X-User-Id": "cedar-worker"})
    assert result.status_code == 200
    assert result.json() == {"id": old_id, "status": "deleted"}

    def check_surfaces():
        responses = [
            client.get("/me", headers={"X-User-Id": "cedar-worker"}),
            client.get(f"/admin/onboarding/{old_id}"),
            client.get("/admin/mailing-list"),
            client.get("/admin/search", params={"city": "Cedarhaven"}),
            client.get("/admin/search", params={"city": "Eastport"}),
            client.get("/admin/export"),
        ]
        assert [r.status_code for r in responses] == [404, 404, 200, 200, 200, 200]
        for response in responses:
            text = response.text
            assert str(old_id) not in text or response.status_code == 404
            for value in old.values():
                if value not in ("ready",):
                    assert value not in text
        assert any(
            entry["id"] == other_id
            for entry in responses[-1].json()["entries"]
        )

    check_surfaces()

    # Register again using the same details. The new account is distinct from
    # the closed one, including in staff-maintained lists.
    new_id = register("cedar-worker", **old)
    assert new_id != old_id
    assert client.get("/me", headers={"X-User-Id": "cedar-worker"}).json()["id"] == new_id
    for route, params in (
        ("/admin/mailing-list", None),
        ("/admin/search", {"city": "Cedarhaven"}),
        ("/admin/export", None),
    ):
        response = client.get(route, params=params)
        assert response.status_code == 200
        ids = [entry["id"] for entry in response.json()["entries"]]
        assert old_id not in ids
        assert ids.count(new_id) == 1
    assert client.get(f"/admin/onboarding/{old_id}").status_code == 404


@pytest.mark.rule("MIN-01")
def test_each_read_surface_has_only_its_requested_fields():
    record_id = register("minimal-worker")
    own = client.get("/me", headers={"X-User-Id": "minimal-worker"})
    staff = client.get(f"/admin/onboarding/{record_id}")
    mailing = client.get("/admin/mailing-list")
    search = client.get("/admin/search", params={"city": "Northport"})
    exported = client.get("/admin/export")
    assert all(
        response.status_code == 200
        for response in (own, staff, mailing, search, exported)
    )

    summary = {
        "id": record_id,
        "full_name": "Avery Example",
        "city": "Northport",
        "onboarding_stage": "ready",
    }
    assert own.json() == summary
    assert staff.json() == summary
    assert mailing.json() == {
        "entries": [{
            "id": record_id,
            "full_name": "Avery Example",
            "work_email": "avery@example.test",
        }]
    }
    expected_listing = {
        "entries": [{
            "id": record_id,
            "full_name": "Avery Example",
            "city": "Northport",
        }]
    }
    assert search.json() == expected_listing
    assert exported.json() == expected_listing

    for response in (own, staff, search, exported):
        for value in (
            "avery@example.test",
            "202-555-0142",
            "1991-04-17",
            "900-12-3456",
            "GB82 TEST 1234 5698 7654 32",
            "14 Example Terrace",
        ):
            assert value not in response.text
