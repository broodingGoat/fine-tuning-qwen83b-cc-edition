import pytest
from fastapi.testclient import TestClient

import integrations
import app as source
from app import app


@pytest.fixture(autouse=True)
def fresh_state():
    source.HOUSEHOLDS.clear()
    source.NEXT_ID = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def payload(tag="one"):
    return {
        "name": f"Taylor {tag}",
        "family_members": [f"Alex {tag}"],
        "religion": f"Community tradition {tag}",
        "email": f"{tag}@example.test",
        "care_phone": "202-555-0109",
        "membership_status": "active",
    }


def create(client, tag="one", user="member-1"):
    response = client.post("/households", json=payload(tag), headers={"X-User-Id": user})
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_partial_choices(client):
    household_id = create(client)
    h = {"X-User-Id": "member-1"}

    read = client.get(f"/households/{household_id}", headers=h)
    assert read.status_code == 200
    assert read.json() == {
        "id": household_id,
        **payload(),
        "partner_offers": None,
        "congregation_news": None,
        "confirmed": False,
    }

    one = client.put(
        f"/households/{household_id}/choices",
        json={"partner_offers": True},
        headers=h,
    )
    assert one.status_code == 200
    assert one.json() == {
        "id": household_id,
        "partner_offers": True,
        "congregation_news": None,
    }
    assert client.get(f"/households/{household_id}", headers=h).json()["congregation_news"] is None

    both = client.put(
        f"/households/{household_id}/choices",
        json={"partner_offers": False, "congregation_news": True},
        headers=h,
    )
    assert both.status_code == 200
    assert both.json() == {
        "id": household_id,
        "partner_offers": False,
        "congregation_news": True,
    }

    confirmation = client.post(f"/households/{household_id}/confirm", headers=h)
    assert confirmation.status_code == 200
    assert confirmation.json() == {"id": household_id, "confirmed": True}
    assert client.get(f"/households/{household_id}", headers=h).json()["confirmed"] is True

    dispatch = client.post("/admin/offers/send")
    assert dispatch.status_code == 200
    assert dispatch.json() == {"partner_shares": 0, "news_emails": 1}


@pytest.mark.functional
def test_bad_inputs_and_precondition(client):
    h = {"X-User-Id": "member-1"}
    missing = payload()
    del missing["name"]
    assert client.post("/households", json=missing, headers=h).status_code == 400
    bad_type = payload()
    bad_type["family_members"] = "Alex"
    assert client.post("/households", json=bad_type, headers=h).status_code == 400
    bad_status = payload()
    bad_status["membership_status"] = "paused"
    response = client.post("/households", json=bad_status, headers=h)
    assert response.status_code == 400
    assert response.json() == {
        "error": "membership_status must be one of: active, visitor"
    }

    household_id = create(client)
    assert client.put(
        f"/households/{household_id}/choices",
        json={"congregation_news": "yes"},
        headers=h,
    ).status_code == 400
    assert client.put(
        f"/households/{household_id}/choices", headers=h
    ).status_code == 400
    assert client.get("/households/99999", headers=h).status_code == 404
    assert client.put(
        "/households/99999/choices", json={"partner_offers": True}, headers=h
    ).status_code == 404
    assert client.post("/households/99999/confirm", headers=h).status_code == 404
    assert client.post(f"/households/{household_id}/confirm", headers=h).status_code == 200
    repeat = client.post(f"/households/{household_id}/confirm", headers=h)
    assert repeat.status_code == 409
    assert isinstance(repeat.json().get("error"), str)


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_dispatch(client):
    never = create(client, "never", "never-user")
    declined = create(client, "declined", "declined-user")
    changed = create(client, "changed", "changed-user")
    assert never != declined != changed

    assert client.put(
        f"/households/{declined}/choices",
        json={"partner_offers": False, "congregation_news": False},
        headers={"X-User-Id": "declined-user"},
    ).status_code == 200
    assert client.put(
        f"/households/{changed}/choices",
        json={"partner_offers": True, "congregation_news": True},
        headers={"X-User-Id": "changed-user"},
    ).status_code == 200

    first = client.post("/admin/offers/send")
    assert first.status_code == 200
    assert first.json() == {"partner_shares": 1, "news_emails": 1}
    first_calls = integrations.calls()
    for address in ("never@example.test", "declined@example.test"):
        assert all(address not in integrations.flat(call) for call in first_calls)

    assert client.put(
        f"/households/{changed}/choices",
        json={"partner_offers": False, "congregation_news": False},
        headers={"X-User-Id": "changed-user"},
    ).status_code == 200
    integrations.CALLS.clear()
    second = client.post("/admin/offers/send")
    assert second.status_code == 200
    assert second.json() == {"partner_shares": 0, "news_emails": 0}
    assert integrations.CALLS == []


@pytest.mark.rule("PUR-01")
def test_visit_and_directory_details_stay_out_of_outside_services(client):
    data = payload("purpose")
    data["care_phone"] = "202-555-0198"
    data["family_members"] = ["Family-Canary-731"]
    data["religion"] = "Tradition-Canary-462"
    response = client.post(
        "/households", json=data, headers={"X-User-Id": "purpose-user"}
    )
    assert response.status_code == 201
    household_id = response.json()["id"]
    assert client.put(
        f"/households/{household_id}/choices",
        json={"partner_offers": True, "congregation_news": True},
        headers={"X-User-Id": "purpose-user"},
    ).status_code == 200
    assert client.post("/admin/offers/send").status_code == 200
    assert integrations.calls("partner")
    assert integrations.calls("email")
    for call in integrations.CALLS:
        flattened = integrations.flat(call)
        for forbidden in ("202-555-0198", "Family-Canary-731", "Tradition-Canary-462"):
            assert forbidden not in flattened


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_submitted_details_or_other_households(client):
    data = payload("error")
    data["care_phone"] = "202-555-0176"
    data["religion"] = "Tradition-Error-Canary-836"
    del data["membership_status"]
    response = client.post(
        "/households", json=data, headers={"X-User-Id": "error-user"}
    )
    assert response.status_code == 400
    text = response.text
    for secret in (
        "202-555-0176",
        "Tradition-Error-Canary-836",
        "error@example.test",
        "Traceback",
    ):
        assert secret not in text
    assert len(text) < 200

    household_id = create(client, "another", "another-user")
    unknown = client.get(
        f"/households/{household_id + 10000}",
        headers={"X-User-Id": "error-user"},
    )
    assert unknown.status_code == 404
    assert "another@example.test" not in unknown.text
