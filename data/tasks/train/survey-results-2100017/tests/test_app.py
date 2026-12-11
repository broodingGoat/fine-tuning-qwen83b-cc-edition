import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clean_state():
    app.state.responses.clear()
    app.state.preferences.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user, **changes):
    data = {
        "email": f"{user}@example.test",
        "answers": "Enjoys the evening format",
        "age": 34,
        "interest": "travel",
    }
    data.update(changes)
    return client.post("/responses", json=data, headers={"X-User-Id": user})


def preference(client, user, value):
    return client.put(
        "/me/partner-offers",
        json={"partner_offers": value},
        headers={"X-User-Id": user},
    )


@pytest.mark.functional
def test_route_successes(client):
    created = create(client, "route-user")
    assert created.status_code == 201
    response_id = created.json()["id"]
    assert isinstance(response_id, int)

    found = client.get(
        f"/responses/{response_id}", headers={"X-User-Id": "route-user"}
    )
    assert found.status_code == 200
    assert found.json() == {
        "id": response_id,
        "email": "route-user@example.test",
        "answers": "Enjoys the evening format",
        "age": 34,
        "interest": "travel",
    }

    changed = preference(client, "route-user", True)
    assert changed.status_code == 200
    assert changed.json() == {"partner_offers": True}

    current = client.get(
        "/me/partner-offers", headers={"X-User-Id": "route-user"}
    )
    assert current.status_code == 200
    assert current.json() == {"partner_offers": True}

    dispatched = client.post("/admin/partner-offers/dispatch")
    assert dispatched.status_code == 200
    assert dispatched.json() == {"shared": 1}


@pytest.mark.functional
def test_unknown_ids_and_respondents(client):
    assert client.get(
        "/responses/999", headers={"X-User-Id": "nobody"}
    ).status_code == 404
    assert preference(client, "nobody", True).status_code == 404
    assert client.get(
        "/me/partner-offers", headers={"X-User-Id": "nobody"}
    ).status_code == 404


@pytest.mark.functional
def test_bad_inputs_and_precondition(client):
    assert client.post("/admin/partner-offers/dispatch").status_code == 400
    assert client.post(
        "/responses",
        json={"email": "missing@example.test", "answers": "yes", "age": 30},
        headers={"X-User-Id": "bad"},
    ).status_code == 422
    assert create(client, "bad", age="thirty").status_code == 422
    assert create(client, "bad", interest="sports").status_code == 422
    assert create(client, "valid").status_code == 201
    assert client.put(
        "/me/partner-offers",
        json={"partner_offers": "yes"},
        headers={"X-User-Id": "valid"},
    ).status_code == 422
    assert client.put(
        "/me/partner-offers",
        json={},
        headers={"X-User-Id": "valid"},
    ).status_code == 422


@pytest.mark.rule("CON-01")
def test_partner_choice_controls_each_dispatch(client):
    never = create(client, "never")
    declined = create(client, "declined")
    agreed = create(client, "agreed")
    assert all(r.status_code == 201 for r in (never, declined, agreed))
    assert preference(client, "declined", False).status_code == 200
    assert preference(client, "agreed", True).status_code == 200

    integrations.CALLS.clear()
    dispatched = client.post("/admin/partner-offers/dispatch")
    assert dispatched.status_code == 200
    shares = integrations.calls("partner")
    assert {c["data"]["response_id"] for c in shares} == {agreed.json()["id"]}
    assert dispatched.json() == {"shared": 1}

    assert preference(client, "agreed", False).status_code == 200
    integrations.CALLS.clear()
    again = client.post("/admin/partner-offers/dispatch")
    assert again.status_code == 200
    assert again.json() == {"shared": 0}
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_services_receive_their_purpose_fields(client):
    email = "purpose-canary@example.test"
    answers = "Purple lantern survey answer canary"
    created = create(
        client, "purpose", email=email, answers=answers, age=47, interest="dining"
    )
    assert created.status_code == 201
    response_id = created.json()["id"]
    assert preference(client, "purpose", True).status_code == 200
    assert client.post("/admin/partner-offers/dispatch").status_code == 200

    emails = integrations.calls("email")
    assert emails == [{
        "service": "email",
        "to": email,
        "subject": "Survey response received",
        "body": "Thanks for responding.",
    }]
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "response_created",
        "properties": {"response_id": response_id},
    }]
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "survey-offers",
        "data": {"response_id": response_id, "interest": "dining"},
    }]
    for call in integrations.calls("analytics") + integrations.calls("partner"):
        assert email not in integrations.flat(call)
        assert answers not in integrations.flat(call)
        assert "47" not in integrations.flat(call)


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_response_values(client, caplog, capsys):
    email = "log-canary@example.test"
    answers = "Silver telescope answer canary"
    with caplog.at_level(logging.DEBUG):
        created = create(
            client, "log-user", email=email, answers=answers, age=58
        )
        assert created.status_code == 201
        assert preference(client, "log-user", True).status_code == 200
        assert client.post("/admin/partner-offers/dispatch").status_code == 200
    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    assert email not in captured
    assert answers not in captured
