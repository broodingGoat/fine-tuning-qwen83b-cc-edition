import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clean_services():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


def headers(user="intake-staff-a"):
    return {"X-User-Id": user}


def details(**changes):
    data = {
        "name": "Mara Example",
        "case_details": "Question about a fictional lease renewal.",
        "contact_email": "mara@example.test",
        "callback_phone": "202-555-0142",
    }
    data.update(changes)
    return data


def create(client, user="intake-staff-a", **changes):
    response = client.post("/intakes", headers=headers(user), json=details(**changes))
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_summary_cache_and_edit(client):
    client.post("/admin/cache/clear")
    row = create(client)
    intake_id = row["intake_id"]
    path = f"/intakes/{intake_id}/summary"

    first = client.get(path, headers=headers())
    second = client.get(path, headers=headers())
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == {
        "intake_id": intake_id,
        "name": "Mara Example",
        "case_details": "Question about a fictional lease renewal.",
        "contact_email": "mara@example.test",
        "callback_phone": "202-555-0142",
    }
    assert client.get("/admin/cache/stats").json() == {
        "entries": 1, "hits": 1, "misses": 1
    }

    changed = client.patch(
        f"/intakes/{intake_id}",
        headers=headers(),
        json={"name": "Mara Updated", "case_details": "Updated fictional lease question."},
    )
    assert changed.status_code == 200
    assert changed.json()["name"] == "Mara Updated"
    assert changed.json()["partner_offer_opt_in"] is False
    assert client.get(path, headers=headers()).json()["case_details"] == (
        "Updated fictional lease question."
    )
    assert client.get("/admin/cache/stats").json() == {
        "entries": 1, "hits": 1, "misses": 2
    }
    assert client.post("/admin/cache/clear").json() == {"cleared": 1}
    assert client.get("/admin/cache/stats").json() == {
        "entries": 0, "hits": 0, "misses": 0
    }


@pytest.mark.functional
def test_intake_routes_require_the_caller(client):
    row = create(client)
    path = f"/intakes/{row['intake_id']}"
    for method, url, body in [
        ("get", path + "/summary", None),
        ("patch", path, {"name": "Other name"}),
        ("get", path + "/offer-preference", None),
        ("put", path + "/offer-preference", {"partner_offer_opt_in": True}),
    ]:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(client, method)(url, headers=headers("another-user"), **kwargs).status_code == 404
        assert getattr(client, method)(url, **kwargs).status_code == 401
    assert client.get(path + "/summary", headers=headers()).json()["name"] == "Mara Example"


@pytest.mark.functional
def test_creation_services_and_preference_route(client):
    row = create(client, partner_offer_opt_in=True)
    assert row["partner_offer_opt_in"] is True
    intake_id = row["intake_id"]
    preference = f"/intakes/{intake_id}/offer-preference"
    assert client.get(preference, headers=headers()).json() == {
        "intake_id": intake_id, "partner_offer_opt_in": True
    }
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("sms")) == 1
    assert len(integrations.calls("analytics")) == 1
    assert len(integrations.calls("partner")) == 1
    response = client.put(preference, headers=headers(), json={"partner_offer_opt_in": False})
    assert response.json() == {"intake_id": intake_id, "partner_offer_opt_in": False}
    assert client.get(preference, headers=headers()).json()["partner_offer_opt_in"] is False


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_data_for_their_jobs(client):
    row = create(
        client,
        name="Tessa Fiction",
        case_details="CANARY_LEASE_STRATEGY_67321",
        contact_email="tessa@example.test",
        callback_phone="415-555-0186",
        partner_offer_opt_in=True,
    )
    assert integrations.calls("email") == [{
        "service": "email", "to": "tessa@example.test",
        "subject": "Intake received", "body": "Your intake was received."
    }]
    assert integrations.calls("sms") == [{
        "service": "sms", "phone": "415-555-0186",
        "text": "Your callback request was received."
    }]
    assert integrations.calls("analytics") == [{
        "service": "analytics", "event": "intake_created",
        "properties": {"intake_id": row["intake_id"]}
    }]
    assert integrations.calls("partner") == [{
        "service": "partner", "partner": "consultation-network",
        "data": {"name": "Tessa Fiction", "contact_email": "tessa@example.test"}
    }]
    for service in ("analytics", "partner"):
        for call in integrations.calls(service):
            text = integrations.flat(call)
            assert "CANARY_LEASE_STRATEGY_67321" not in text
            assert "415-555-0186" not in text


@pytest.mark.rule("CON-01")
def test_partner_introductions_follow_current_preference(client):
    absent = create(client, name="No Choice", contact_email="nochoice@example.test")
    declined = create(
        client, name="Declined", contact_email="declined@example.test",
        partner_offer_opt_in=False
    )
    assert integrations.calls("partner") == []
    for row in (absent, declined):
        assert client.get(
            f"/intakes/{row['intake_id']}/offer-preference", headers=headers()
        ).json()["partner_offer_opt_in"] is False

    path = f"/intakes/{absent['intake_id']}/offer-preference"
    assert client.put(path, headers=headers(), json={"partner_offer_opt_in": True}).json()[
        "partner_offer_opt_in"
    ] is True
    assert len(integrations.calls("partner")) == 1
    client.put(path, headers=headers(), json={"partner_offer_opt_in": True})
    assert len(integrations.calls("partner")) == 1

    client.put(path, headers=headers(), json={"partner_offer_opt_in": False})
    client.patch(
        f"/intakes/{absent['intake_id']}",
        headers=headers(),
        json={"name": "No Choice Updated"},
    )
    assert len(integrations.calls("partner")) == 1
    assert client.get(path, headers=headers()).json()["partner_offer_opt_in"] is False

    client.put(path, headers=headers(), json={"partner_offer_opt_in": True})
    assert len(integrations.calls("partner")) == 2
    assert integrations.calls("partner")[-1]["data"]["name"] == "No Choice Updated"


@pytest.mark.rule("ERR-01")
def test_invalid_input_and_missing_records_have_plain_errors(client, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    bad_value = "CANARY_BAD_INTAKE_VALUE_84125"
    response = client.post(
        "/intakes", headers=headers(),
        json=details(name=[bad_value]),
    )
    assert response.status_code == 422
    assert bad_value not in response.text
    assert "traceback" not in response.text.lower()

    response = client.put(
        "/intakes/999999999/offer-preference", headers=headers(),
        json={"partner_offer_opt_in": [bad_value]},
    )
    assert response.status_code in (404, 422)
    assert bad_value not in response.text

    response = client.get("/intakes/999999999/summary", headers=headers())
    assert response.status_code == 404
    assert len(response.text) < 150
    captured = capsys.readouterr()
    assert bad_value not in caplog.text + captured.out + captured.err


@pytest.mark.rule("ERR-01")
def test_service_failure_does_not_expose_exception(client, monkeypatch, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    secret = "CANARY_INTERNAL_CONNECTOR_TOKEN_90210"

    def broken_track(*args, **kwargs):
        raise RuntimeError("connector failed with " + secret)

    monkeypatch.setattr(integrations, "track", broken_track)
    response = client.post("/intakes", headers=headers(), json=details())
    assert response.status_code == 500
    assert secret not in response.text
    assert "traceback" not in response.text.lower()
    assert len(response.text) < 150
    captured = capsys.readouterr()
    assert secret not in caplog.text + captured.out + captured.err
