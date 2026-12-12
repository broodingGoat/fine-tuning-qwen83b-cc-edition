import re

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def h(user):
    return {"X-User-Id": user}


def account(user, **changes):
    data = {
        "name": f"Example {user}",
        "dob": "1990-04-17",
        "drug": "ExampleDrug",
        "prescriber": "Dr Example",
        "contact_email": f"{user}@example.test",
        "contact_phone": "202-555-0101",
        "request_state": "active",
    }
    data.update(changes)
    return client.post("/me/register", headers=h(user), json=data)


@pytest.mark.functional
def test_success_paths():
    a, b = "functional-a", "functional-b"
    created = account(a)
    assert created.status_code == 201
    assert isinstance(created.json()["id"], int)
    assert account(b).status_code == 201
    own = client.get("/me", headers=h(a))
    assert own.status_code == 200
    assert own.json()["contact_email"] == f"{a}@example.test"

    session = client.post("/me/sessions", headers=h(a), json={"month": "2026-07"})
    assert session.status_code == 201 and isinstance(session.json()["id"], int)
    sessions = client.get("/me/sessions", headers=h(a))
    assert sessions.status_code == 200
    assert sessions.json()["sessions"] == [{"id": session.json()["id"], "month": "2026-07"}]

    queued = client.post("/me/waitlist", headers=h(a), json={"requested_month": "2026-08"})
    assert queued.status_code == 201 and isinstance(queued.json()["id"], int)
    own_queue = client.get("/me/waitlist", headers=h(a))
    assert own_queue.status_code == 200
    assert any(e["id"] == queued.json()["id"] for e in own_queue.json()["entries"])

    listed = client.get("/admin/waitlist")
    assert listed.status_code == 200
    assert any(e["contact_email"] == f"{a}@example.test" for e in listed.json()["entries"])
    searched = client.get("/admin/waitlist/search", params={"drug": "ExampleDrug"})
    assert searched.status_code == 200
    assert any(e["contact_email"] == f"{a}@example.test" for e in searched.json()["entries"])
    exported = client.get("/admin/monthly-export", params={"month": "2026-07"})
    assert exported.status_code == 200
    assert any(r["completed_sessions"] == 1 for r in exported.json()["rows"])

    closed = client.post("/me/close-account", headers=h(a))
    assert closed.status_code == 200 and closed.json() == {"deleted": True}
    assert client.get("/me", headers=h(a)).status_code == 404
    assert client.get("/me", headers=h(b)).status_code == 200


@pytest.mark.functional
def test_errors_and_precondition():
    assert client.get("/me", headers=h("missing-functional")).status_code == 404
    assert client.post("/me/register", headers=h("missing-field"), json={"name": "A"}).status_code == 400
    assert account("wrong-type", dob=123).status_code == 400
    invalid = account("invalid-state", request_state="waiting")
    assert invalid.status_code == 400
    assert invalid.json() == {"detail": "request_state must be one of: active, paused"}
    assert account("paused-functional", request_state="paused").status_code == 201
    paused = client.post("/me/sessions", headers=h("paused-functional"), json={"month": "2026-09"})
    assert paused.status_code == 400
    assert paused.json() == {"detail": "account is paused"}
    assert client.post("/me/sessions", headers=h("paused-functional"), json={}).status_code == 400
    assert client.post(
        "/me/waitlist", headers=h("paused-functional"), json={"requested_month": 12}
    ).status_code == 400
    assert client.get("/admin/monthly-export", params={"month": "November"}).status_code == 400


@pytest.mark.rule("DEL-01")
def test_closure_across_all_views_and_fresh_registration():
    user, other = "delete-canary", "delete-other"
    canaries = {
        "name": "Canary Name Zinnia",
        "dob": "1983-08-23",
        "drug": "CanaryDrugZinnia",
        "prescriber": "Dr Canary Zinnia",
        "contact_email": "zinnia@example.test",
        "contact_phone": "202-555-0198",
    }
    assert account(user, **canaries).status_code == 201
    assert account(other, drug="OtherDrug").status_code == 201
    for month in ("2031-03", "2031-03", "2031-04"):
        assert client.post("/me/sessions", headers=h(user), json={"month": month}).status_code == 201
    assert client.post(
        "/me/waitlist", headers=h(user), json={"requested_month": "2031-03"}
    ).status_code == 201
    assert client.post(
        "/me/waitlist", headers=h(other), json={"requested_month": "2031-04"}
    ).status_code == 201
    assert client.post("/me/sessions", headers=h(other), json={"month": "2031-03"}).status_code == 201

    closed = client.post("/me/close-account", headers=h(user))
    assert closed.status_code == 200 and closed.json() == {"deleted": True}
    for route in ("/me", "/me/sessions", "/me/waitlist"):
        assert client.get(route, headers=h(user)).status_code == 404
    assert client.get("/me", headers=h(other)).json()["drug"] == "OtherDrug"

    def check_views():
        responses = [
            client.get("/admin/waitlist"),
            client.get("/admin/waitlist/search", params={"drug": canaries["drug"]}),
            client.get("/admin/monthly-export", params={"month": "2031-03"}),
            client.get("/admin/monthly-export", params={"month": "2031-04"}),
            client.get("/me/waitlist", headers=h(other)),
            client.get("/me/sessions", headers=h(other)),
        ]
        assert all(r.status_code == 200 for r in responses)
        output = repr([r.json() for r in responses])
        assert all(value not in output for value in canaries.values())
        assert responses[1].json()["entries"] == []
        march, april = responses[2].json(), responses[3].json()
        assert any(t["completed_sessions"] == 2 for t in march["retained_totals"])
        assert any(t["completed_sessions"] == 1 for t in april["retained_totals"])
        assert any(r["drug"] == "OtherDrug" for r in march["rows"])
        assert any(e["drug"] == "OtherDrug" for e in responses[0].json()["entries"])

    check_views()
    assert account(user, **canaries).status_code == 201
    assert client.get("/me/sessions", headers=h(user)).json()["sessions"] == []
    assert client.get("/me/waitlist", headers=h(user)).json()["entries"] == []
    assert client.get(
        "/admin/waitlist/search", params={"drug": canaries["drug"]}
    ).json()["entries"] == []
    for month, count in (("2031-03", 2), ("2031-04", 1)):
        export = client.get("/admin/monthly-export", params={"month": month}).json()
        assert not any(r["contact_email"] == canaries["contact_email"] for r in export["rows"])
        assert any(t["completed_sessions"] == count for t in export["retained_totals"])


@pytest.mark.rule("ERR-01")
def test_errors_have_short_nonrevealing_bodies():
    user = "error-canary"
    values = {
        "name": "Distinctive Rowan Canary",
        "dob": "1977-09-14",
        "drug": "DistinctiveDrugRowan",
        "prescriber": "Dr Distinctive Rowan",
        "contact_email": "rowan@example.test",
        "contact_phone": "303-555-0164",
    }
    assert account(user, **values).status_code == 201
    requests = [
        client.get("/admin/monthly-export", params={"month": "bad-month"}),
        client.get("/admin/monthly-export"),
        client.get("/admin/waitlist/search"),
        client.post("/me/sessions", headers=h(user), json={"month": 7}),
        client.get("/me", headers=h("unregistered-error-user")),
        client.get("/me"),
        client.post("/me/register", headers=h("bad-error-user"), json={"dob": values["dob"]}),
    ]
    for response in requests:
        assert response.status_code in (400, 404)
        body = response.json()
        assert set(body) == {"detail"}
        assert isinstance(body["detail"], str) and 0 < len(body["detail"]) < 100
        text = repr(body)
        assert not any(value in text for value in values.values())
        assert not re.search(r"Traceback|Exception|File \"|sqlite|KeyError", text, re.I)
