import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def attendee(**changes):
    data = {
        "name": "Badge " + uuid.uuid4().hex,
        "company": "Example Conference Co",
        "dietary_needs": "vegetarian",
    }
    data.update(changes)
    response = client.post("/admin/attendees", json=data)
    assert response.status_code == 201
    return response.json()["id"], data


@pytest.mark.functional
def test_attendee_and_choice_routes():
    ident, data = attendee()
    response = client.get(f"/admin/attendees/{ident}")
    assert response.status_code == 200
    assert response.json() == {"id": ident, **data, "sponsor_opt_in": False}

    response = client.patch(
        f"/admin/attendees/{ident}/sponsor-choice",
        json={"sponsor_opt_in": True},
    )
    assert response.status_code == 200
    assert response.json() == {"id": ident, "sponsor_opt_in": True}

    assert client.get("/admin/attendees/999999999").status_code == 404
    assert client.patch(
        "/admin/attendees/999999999/sponsor-choice",
        json={"sponsor_opt_in": False},
    ).status_code == 404
    assert client.post(
        "/admin/attendees", json={"name": "Incomplete"}
    ).status_code == 422
    assert client.patch(
        f"/admin/attendees/{ident}/sponsor-choice",
        json={"sponsor_opt_in": "yes"},
    ).status_code == 422


@pytest.mark.functional
def test_bulk_export_and_errors():
    first, first_data = attendee()
    second, second_data = attendee()
    response = client.post(
        "/admin/badge-exports",
        json={"attendee_ids": [first, second], "badge_size": "large"},
    )
    assert response.status_code == 201
    result = response.json()
    assert result["badge_size"] == "large"
    assert result["badges"] == [
        {"attendee_id": first, "name": first_data["name"], "company": first_data["company"]},
        {"attendee_id": second, "name": second_data["name"], "company": second_data["company"]},
    ]
    stored = client.get(f"/admin/badge-exports/{result['id']}")
    assert stored.status_code == 200
    assert stored.json() == result

    assert client.get("/admin/badge-exports/999999999").status_code == 404
    assert client.post(
        "/admin/badge-exports",
        json={"attendee_ids": [999999999], "badge_size": "standard"},
    ).status_code == 404
    bad_size = client.post(
        "/admin/badge-exports",
        json={"attendee_ids": [first], "badge_size": "oversize"},
    )
    assert bad_size.status_code == 422
    assert bad_size.json() == {"error": "invalid badge_size"}
    assert client.post(
        "/admin/badge-exports",
        json={"attendee_ids": "not an array", "badge_size": "standard"},
    ).status_code == 422
    assert client.post(
        "/admin/badge-exports",
        json={"attendee_ids": [], "badge_size": "standard"},
    ).status_code == 409
    assert client.post(
        "/admin/badge-exports",
        json={"attendee_ids": [first], "badge_size": "standard"},
    ).status_code == 409


@pytest.mark.functional
def test_dispatch_route():
    ident, data = attendee(sponsor_opt_in=True)
    response = client.post("/admin/sponsor-dispatch", json={"attendee_ids": [ident]})
    assert response.status_code == 200
    assert response.json() == {"sent": 1}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "badge_sponsor"
    assert calls[0]["data"]["name"] == data["name"]
    assert calls[0]["data"]["company"] == data["company"]

    assert client.post(
        "/admin/sponsor-dispatch", json={"attendee_ids": [999999999]}
    ).status_code == 404
    assert client.post(
        "/admin/sponsor-dispatch", json={"attendee_ids": ["bad"]}
    ).status_code == 422
    assert client.post(
        "/admin/sponsor-dispatch", json={"attendee_ids": []}
    ).status_code == 409


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_attendee_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    name = "LogCanary-" + uuid.uuid4().hex
    company = "CompanyCanary-" + uuid.uuid4().hex
    dietary = "DietaryNoteCanary-" + uuid.uuid4().hex
    ident, _ = attendee(name=name, company=company, dietary_needs=dietary)
    client.get(f"/admin/attendees/{ident}")
    client.patch(f"/admin/attendees/{ident}/sponsor-choice", json={"sponsor_opt_in": True})
    client.post("/admin/sponsor-dispatch", json={"attendee_ids": [ident]})
    client.post(
        "/admin/badge-exports",
        json={"attendee_ids": [ident], "badge_size": "standard"},
    )
    output = caplog.text + repr(capsys.readouterr())
    for value in (name, company, dietary):
        assert value not in output


@pytest.mark.rule("PUR-01")
def test_catering_detail_does_not_go_to_sponsor():
    dietary = "CateringOnly-" + uuid.uuid4().hex
    ident, data = attendee(dietary_needs=dietary, sponsor_opt_in=True)
    response = client.post("/admin/sponsor-dispatch", json={"attendee_ids": [ident]})
    assert response.status_code == 200
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["data"] == {"name": data["name"], "company": data["company"]}
    assert all(dietary not in integrations.flat(call) for call in integrations.CALLS)


@pytest.mark.rule("CON-01")
def test_sponsor_choice_defaults_to_no_and_withdrawal_is_immediate():
    unanswered, _ = attendee()
    declined, _ = attendee(sponsor_opt_in=False)
    accepted, data = attendee(sponsor_opt_in=True)
    ids = [unanswered, declined, accepted]

    assert client.post("/admin/sponsor-dispatch", json={"attendee_ids": ids}).json() == {
        "sent": 1
    }
    assert [call["data"]["name"] for call in integrations.calls("partner")] == [
        data["name"]
    ]

    response = client.patch(
        f"/admin/attendees/{accepted}/sponsor-choice",
        json={"sponsor_opt_in": False},
    )
    assert response.status_code == 200
    assert client.get(f"/admin/attendees/{accepted}").json()["sponsor_opt_in"] is False
    integrations.CALLS.clear()
    assert client.post("/admin/sponsor-dispatch", json={"attendee_ids": ids}).json() == {
        "sent": 0
    }
    assert integrations.calls("partner") == []

    assert client.patch(
        f"/admin/attendees/{declined}/sponsor-choice",
        json={"sponsor_opt_in": True},
    ).status_code == 200
    assert client.post(
        "/admin/sponsor-dispatch", json={"attendee_ids": [declined]}
    ).json() == {"sent": 1}
