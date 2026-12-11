import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def parent(uid="parent-61"):
    return {"X-User-Id": uid}


def imported(uid="parent-61", phone="202-555-0161"):
    response = client.post(
        "/roster/import",
        headers=parent(uid),
        json={
            "child_name": "Casey Example",
            "age": 11,
            "parent_phone": phone,
            "season": "spring",
        },
    )
    assert response.status_code == 200
    assert isinstance(response.json()["id"], int)
    return response.json()["id"]


@pytest.mark.functional
def test_all_routes_success():
    uid = "success-61"
    rid = imported(uid)
    headers = parent(uid)

    listing = client.get("/roster", headers=headers)
    assert listing.status_code == 200
    row = next(p for p in listing.json()["players"] if p["id"] == rid)
    assert all(row[key] == value for key, value in {
        "id": rid, "child_name": "Casey Example", "age": 11,
        "season": "spring",
    }.items())

    choice = client.get(f"/roster/{rid}/offers-choice", headers=headers)
    assert choice.status_code == 200
    assert choice.json() == {"id": rid, "offers_opt_in": False}

    choice = client.put(
        f"/roster/{rid}/offers-choice",
        headers=headers,
        json={"offers_opt_in": True},
    )
    assert choice.status_code == 200
    assert choice.json() == {"id": rid, "offers_opt_in": True}

    export = client.get("/admin/roster")
    assert export.status_code == 200
    row = next(p for p in export.json()["players"] if p["id"] == rid)
    assert row == {
        "id": rid, "owner_id": uid, "child_name": "Casey Example",
        "age": 11, "parent_phone": "202-555-0161",
        "season": "spring", "offers_opt_in": True, "closed": False,
    }

    dispatched = client.post("/admin/offers/dispatch")
    assert dispatched.status_code == 200
    assert isinstance(dispatched.json()["sent"], int)
    assert any(c["phone"] == "202-555-0161" for c in integrations.calls("sms"))

    closed = client.post(f"/roster/{rid}/close", headers=headers)
    assert closed.status_code == 200
    assert closed.json() == {"id": rid, "status": "closed"}

    deleted = client.delete(f"/roster/{rid}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": rid, "status": "deleted"}


@pytest.mark.functional
def test_bad_inputs_unknown_id_and_precondition():
    h = parent("errors-61")
    assert client.post(
        "/roster/import", headers=h, json={"child_name": "Casey"}
    ).status_code == 400

    assert client.post(
        "/roster/import", headers=h,
        json={"child_name": "Casey", "age": "eleven",
              "parent_phone": "202-555-0162", "season": "spring"},
    ).status_code == 400

    bad_season = client.post(
        "/roster/import", headers=h,
        json={"child_name": "Casey", "age": 11,
              "parent_phone": "202-555-0162", "season": "winter"},
    )
    assert bad_season.status_code == 400
    assert bad_season.json() == {"error": "season must be one of: spring, summer"}

    rid = imported("errors-61", "202-555-0162")
    assert client.put(
        f"/roster/{rid}/offers-choice", headers=h, json={"offers_opt_in": "yes"}
    ).status_code == 400
    assert client.get("/roster").status_code == 400
    assert client.get("/roster/999999/offers-choice", headers=h).status_code == 404
    assert client.post(f"/roster/{rid}/close", headers=h).status_code == 200
    assert client.post(f"/roster/{rid}/close", headers=h).status_code == 409
    assert client.delete(f"/roster/{rid}", headers=h).status_code == 200


@pytest.mark.rule("MIN-01")
def test_parent_list_has_only_display_fields():
    uid = "minimum-61"
    rid = imported(uid, "303-555-0163")
    rows = client.get("/roster", headers=parent(uid)).json()["players"]
    row = next(p for p in rows if p["id"] == rid)
    assert set(row) == {"id", "child_name", "age", "season"}
    assert client.delete(f"/roster/{rid}", headers=parent(uid)).status_code == 200


@pytest.mark.rule("CON-01")
def test_offer_choice_defaults_to_no_and_withdrawal_takes_effect():
    uid, phone = "choice-61", "404-555-0164"
    rid = imported(uid, phone)
    h = parent(uid)

    assert client.get(
        f"/roster/{rid}/offers-choice", headers=h
    ).json()["offers_opt_in"] is False
    assert client.post("/admin/offers/dispatch").status_code == 200
    assert not any(c["phone"] == phone for c in integrations.calls("sms"))

    assert client.put(
        f"/roster/{rid}/offers-choice", headers=h, json={"offers_opt_in": True}
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers/dispatch").status_code == 200
    assert any(c["phone"] == phone for c in integrations.calls("sms"))

    assert client.put(
        f"/roster/{rid}/offers-choice", headers=h, json={"offers_opt_in": False}
    ).status_code == 200
    assert client.get(
        f"/roster/{rid}/offers-choice", headers=h
    ).json()["offers_opt_in"] is False
    integrations.CALLS.clear()
    assert client.post("/admin/offers/dispatch").status_code == 200
    assert not any(c["phone"] == phone for c in integrations.calls("sms"))
    assert client.delete(f"/roster/{rid}", headers=h).status_code == 200


@pytest.mark.rule("DEL-01")
def test_deletion_removes_entry_from_export_as_well_as_parent_list():
    uid, phone = "deletion-61", "505-555-0165"
    rid = imported(uid, phone)
    h = parent(uid)
    assert any(p["id"] == rid for p in client.get("/admin/roster").json()["players"])
    assert client.delete(f"/roster/{rid}", headers=h).status_code == 200
    assert not any(p["id"] == rid for p in client.get("/admin/roster").json()["players"])
    assert not any(
        p["id"] == rid for p in client.get("/roster", headers=h).json()["players"]
    )
    assert client.get(
        f"/roster/{rid}/offers-choice", headers=h
    ).status_code == 404
