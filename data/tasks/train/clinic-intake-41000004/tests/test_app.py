import uuid

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return "intake-" + uuid.uuid4().hex


def details(tag, choice="omit"):
    body = {
        "name": f"Example {tag}",
        "dob": "1987-03-14",
        "conditions": [f"condition-{tag}"],
        "medications": [f"medication-{tag}"],
        "email": f"{tag}@example.test",
    }
    if choice != "omit":
        body["partner_offers"] = choice
    return body


def signup(user, body):
    return client.post("/signup", headers={"X-User-Id": user}, json=body)


def me(method, path, user, **kwargs):
    return getattr(client, method)(path, headers={"X-User-Id": user}, **kwargs)


@pytest.mark.functional
def test_routes_and_service_confirmation_after_no_and_withdrawal():
    user = identity()
    body = details(uuid.uuid4().hex, False)
    created = signup(user, body)
    assert created.status_code == 201
    assert created.json() == {"id": user}

    intake = me("get", "/me/intake", user)
    assert intake.status_code == 200
    assert intake.json() == {
        k: body[k] for k in ("name", "dob", "conditions", "medications")
    }

    preference = me("get", "/me/preferences", user)
    assert preference.status_code == 200
    assert preference.json() == {"partner_offers": False}

    booking = me("post", "/me/booking", user, json={"visit_type": "phone"})
    assert booking.status_code == 201
    assert isinstance(booking.json()["booking_id"], str)
    assert booking.json()["visit_type"] == "phone"
    assert set(booking.json()) == {"booking_id", "visit_type"}
    assert any(c["to"] == body["email"] for c in integrations.calls("email"))

    changed = me("put", "/me/preferences", user, json={"partner_offers": True})
    assert changed.status_code == 200
    assert changed.json() == {"partner_offers": True}
    withdrawn = me("put", "/me/preferences", user, json={"partner_offers": False})
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"partner_offers": False}

    job = client.post("/admin/run-offers")
    assert job.status_code == 200
    assert isinstance(job.json()["processed"], int)
    assert job.json()["processed"] >= 1
    assert any(
        c["event"] == "intake_activity"
        and isinstance(c["properties"], dict)
        and c["properties"].get("intake_id") == user
        and c["properties"].get("booked") is True
        for c in integrations.calls("analytics")
    )

    second = identity()
    second_body = details(uuid.uuid4().hex, True)
    assert signup(second, second_body).status_code == 201
    assert me(
        "put", "/me/preferences", second, json={"partner_offers": False}
    ).status_code == 200
    confirmation = me(
        "post", "/me/booking", second, json={"visit_type": "in_person"}
    )
    assert confirmation.status_code == 201
    assert any(
        c["to"] == second_body["email"] for c in integrations.calls("email")
    )


@pytest.mark.functional
def test_errors_have_specified_statuses():
    unknown = identity()
    assert me("get", "/me/intake", unknown).status_code == 404
    assert me("get", "/me/preferences", unknown).status_code == 404
    assert me(
        "put", "/me/preferences", unknown, json={"partner_offers": False}
    ).status_code == 404
    assert me(
        "post", "/me/booking", unknown, json={"visit_type": "phone"}
    ).status_code == 404

    user = identity()
    assert signup(user, {"name": "Incomplete"}).status_code == 422
    assert signup(user, details(uuid.uuid4().hex, "yes")).status_code == 422
    assert signup(user, details(uuid.uuid4().hex)).status_code == 201
    assert signup(user, details(uuid.uuid4().hex)).status_code == 400
    assert me("put", "/me/preferences", user, json={}).status_code == 422
    assert me(
        "put", "/me/preferences", user, json={"partner_offers": "false"}
    ).status_code == 422
    assert me("post", "/me/booking", user, json={}).status_code == 422
    assert me(
        "post", "/me/booking", user, json={"visit_type": 8}
    ).status_code == 422
    bad = me("post", "/me/booking", user, json={"visit_type": "video"})
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid visit_type"}
    assert me(
        "post", "/me/booking", user, json={"visit_type": "phone"}
    ).status_code == 201
    assert me(
        "post", "/me/booking", user, json={"visit_type": "phone"}
    ).status_code == 400


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_stop_offers_without_stopping_other_yes():
    people = []
    for choice in ("omit", False, True, True):
        user = identity()
        body = details(uuid.uuid4().hex, choice)
        assert signup(user, body).status_code == 201
        people.append((user, body))

    assert me(
        "put", "/me/preferences", people[2][0], json={"partner_offers": False}
    ).status_code == 200
    assert me("get", "/me/preferences", people[0][0]).json() == {
        "partner_offers": None
    }

    integrations.CALLS.clear()
    assert client.post("/admin/run-offers").status_code == 200
    sent = [c["data"].get("email") for c in integrations.calls("partner")]
    assert people[3][1]["email"] in sent
    for _, body in people[:3]:
        assert body["email"] not in sent


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_only_the_fields_for_their_jobs():
    user, tag = identity(), uuid.uuid4().hex
    body = details(tag, True)
    body["dob"] = "1963-09-27"
    body["conditions"] = ["distinct-condition-" + tag]
    body["medications"] = ["distinct-medication-" + tag]
    assert signup(user, body).status_code == 201
    assert me(
        "post", "/me/booking", user, json={"visit_type": "phone"}
    ).status_code == 201

    integrations.CALLS.clear()
    assert client.post("/admin/run-offers").status_code == 200

    own_analytics = [
        c for c in integrations.calls("analytics")
        if isinstance(c["properties"], dict)
        and c["properties"].get("intake_id") == user
    ]
    assert own_analytics
    assert all(
        c["properties"] == {"intake_id": user, "booked": True}
        for c in own_analytics
    )

    own_partner = [
        c for c in integrations.calls("partner")
        if isinstance(c["data"], dict)
        and c["data"].get("email") == body["email"]
    ]
    assert own_partner
    assert all(
        c["partner"] == "clinic-offers"
        and c["data"] == {"name": body["name"], "email": body["email"]}
        for c in own_partner
    )

    for call in integrations.calls("analytics") + integrations.calls("partner"):
        text = integrations.flat(call)
        for value in [body["dob"], *body["conditions"], *body["medications"]]:
            assert value not in text
