import json
import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def uid():
    return "renter-" + uuid.uuid4().hex


def details(tag=None, **changes):
    tag = tag or uuid.uuid4().hex[:10]
    value = {
        "name": f"Applicant {tag}",
        "email": f"{tag}@example.test",
        "phone": "202-555-0148",
        "income": 731947,
        "prior_addresses": [f"17 {tag} Lane"],
        "city": f"City-{tag}",
        "unit_type": "studio",
    }
    value.update(changes)
    return value


def headers(user):
    return {"X-User-Id": user}


def create(client, user, data=None):
    response = client.post(
        "/me/application", headers=headers(user), json=data or details()
    )
    assert response.status_code == 201
    return response.json()["application_id"]


@pytest.mark.functional
def test_every_route_and_account_closure(client):
    first, second = uid(), uid()
    a = details()
    b = details()
    first_id = create(client, first, a)
    second_id = create(client, second, b)

    view = client.get("/me/application", headers=headers(first))
    assert view.status_code == 200
    assert view.json()["name"] == a["name"]
    assert view.json()["total_paid"] == 0

    payment = client.post(
        "/me/payments", headers=headers(first), json={"amount": 85}
    )
    assert payment.status_code == 201
    assert isinstance(payment.json()["payment_id"], str)

    waiting = client.post(
        "/me/waitlist",
        headers=headers(first),
        json={"preferred_city": "North Quarter"},
    )
    assert waiting.status_code == 201
    assert isinstance(waiting.json()["waitlist_id"], str)

    search = client.get("/admin/applications/search", params={"city": a["city"]})
    assert search.status_code == 200
    assert any(r["application_id"] == first_id for r in search.json()["results"])

    waitlist = client.get("/admin/waitlist")
    assert waitlist.status_code == 200
    assert any(e["email"] == a["email"] for e in waitlist.json()["entries"])

    export = client.get("/admin/monthly-export")
    assert export.status_code == 200
    assert any(
        r["application_id"] == first_id and r["total_paid"] == 85
        for r in export.json()["rows"]
    )

    totals = client.get("/admin/paid-totals")
    assert totals.status_code == 200
    assert any(
        t["application_id"] == first_id and t["total_paid"] == 85
        for t in totals.json()["totals"]
    )

    closed = client.post("/me/close-account", headers=headers(first))
    assert closed.status_code == 204
    assert closed.content == b""
    assert client.get("/me/application", headers=headers(first)).status_code == 404

    other = client.get("/me/application", headers=headers(second))
    assert other.status_code == 200
    assert other.json()["name"] == b["name"]
    assert any(
        r["application_id"] == second_id
        for r in client.get("/admin/monthly-export").json()["rows"]
    )
    assert any(
        t["application_id"] == first_id and t["total_paid"] == 85
        for t in client.get("/admin/paid-totals").json()["totals"]
    )


@pytest.mark.functional
def test_validation_precondition_and_unknown_application(client):
    user = uid()
    for method, path, body in [
        ("get", "/me/application", None),
        ("post", "/me/payments", {"amount": 1}),
        ("post", "/me/waitlist", {"preferred_city": "West"}),
        ("post", "/me/close-account", None),
    ]:
        response = getattr(client, method)(path, headers=headers(user), json=body) if method == "post" else client.get(path, headers=headers(user))
        assert response.status_code == 404
        assert set(response.json()) == {"error"}

    invalid = client.post("/me/application", headers=headers(user), json={"name": "Only"})
    assert invalid.status_code == 400
    assert set(invalid.json()) == {"error"}

    invalid = client.post(
        "/me/application", headers=headers(user), json=details(income="many")
    )
    assert invalid.status_code == 400
    assert set(invalid.json()) == {"error"}

    invalid = client.post(
        "/me/application", headers=headers(user), json=details(unit_type="loft")
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid unit_type"}

    assert client.get("/admin/applications/search").status_code == 400
    assert client.get("/me/application").status_code == 400

    create(client, user)
    assert client.post("/me/application", headers=headers(user), json=details()).status_code == 400
    assert client.post("/me/payments", headers=headers(user), json={"amount": "12"}).status_code == 400
    assert client.post("/me/payments", headers=headers(user), json={"amount": 0}).status_code == 400
    assert client.post("/me/waitlist", headers=headers(user), json={}).status_code == 400
    assert client.post(
        "/me/waitlist", headers=headers(user), json={"preferred_city": "West"}
    ).status_code == 201
    assert client.post(
        "/me/waitlist", headers=headers(user), json={"preferred_city": "East"}
    ).status_code == 400


@pytest.mark.rule("DEL-01")
def test_closure_clears_views_and_reregistration_starts_fresh(client):
    user = uid()
    tag = uuid.uuid4().hex[:12]
    original = details(
        tag,
        name=f"Canary Name {tag}",
        email=f"canary-{tag}@example.test",
        phone="415-555-0183",
        income=864219,
        prior_addresses=[f"88 Canary {tag} Road"],
    )
    old_id = create(client, user, original)
    assert client.post(
        "/me/payments", headers=headers(user), json={"amount": 63}
    ).status_code == 201
    preferred = f"Waitlist-{tag}"
    assert client.post(
        "/me/waitlist", headers=headers(user), json={"preferred_city": preferred}
    ).status_code == 201

    assert client.post("/me/close-account", headers=headers(user)).status_code == 204
    assert client.get("/me/application", headers=headers(user)).status_code == 404

    routes = [
        ("/admin/applications/search", {"city": original["city"]}),
        ("/admin/waitlist", None),
        ("/admin/monthly-export", None),
        ("/admin/paid-totals", None),
    ]
    for path, params in routes:
        response = client.get(path, params=params)
        assert response.status_code == 200
        rendered = json.dumps(response.json())
        for canary in (
            original["name"], original["email"], original["phone"],
            str(original["income"]), original["prior_addresses"][0],
            original["city"], preferred,
        ):
            assert canary not in rendered
    assert any(
        row["application_id"] == old_id and row["total_paid"] == 63
        for row in client.get("/admin/paid-totals").json()["totals"]
    )

    new_id = create(client, user, original)
    assert new_id != old_id
    view = client.get("/me/application", headers=headers(user))
    assert view.status_code == 200
    assert view.json()["total_paid"] == 0
    assert all(
        row["application_id"] != old_id
        for row in client.get("/admin/monthly-export").json()["rows"]
    )
    assert all(
        entry["preferred_city"] != preferred
        for entry in client.get("/admin/waitlist").json()["entries"]
    )
    matching = client.get(
        "/admin/applications/search", params={"city": original["city"]}
    ).json()["results"]
    assert any(row["application_id"] == new_id for row in matching)
    assert all(row["application_id"] != old_id for row in matching)


@pytest.mark.rule("MIN-01")
def test_each_response_has_its_screen_fields_only(client):
    user = uid()
    data = details()
    created = client.post("/me/application", headers=headers(user), json=data)
    assert created.status_code == 201
    assert set(created.json()) == {"application_id"}
    application_id = created.json()["application_id"]

    payment = client.post(
        "/me/payments", headers=headers(user), json={"amount": 29}
    )
    assert payment.status_code == 201
    assert set(payment.json()) == {"payment_id"}

    waiting = client.post(
        "/me/waitlist", headers=headers(user), json={"preferred_city": data["city"]}
    )
    assert waiting.status_code == 201
    assert set(waiting.json()) == {"waitlist_id"}

    view = client.get("/me/application", headers=headers(user))
    assert view.status_code == 200
    assert set(view.json()) == {"name", "city", "unit_type", "total_paid"}

    search = client.get(
        "/admin/applications/search", params={"city": data["city"]}
    )
    assert set(search.json()) == {"results"}
    for row in search.json()["results"]:
        assert set(row) == {"application_id", "name", "city", "unit_type"}

    waiting_rows = client.get("/admin/waitlist").json()
    assert set(waiting_rows) == {"entries"}
    for entry in waiting_rows["entries"]:
        assert set(entry) == {"waitlist_id", "name", "email", "preferred_city"}

    exported = client.get("/admin/monthly-export").json()
    assert set(exported) == {"rows"}
    for row in exported["rows"]:
        assert set(row) == {
            "application_id", "name", "income", "prior_addresses", "total_paid"
        }
    assert any(row["application_id"] == application_id for row in exported["rows"])

    totals = client.get("/admin/paid-totals").json()
    assert set(totals) == {"totals"}
    for row in totals["totals"]:
        assert set(row) == {"application_id", "total_paid"}
