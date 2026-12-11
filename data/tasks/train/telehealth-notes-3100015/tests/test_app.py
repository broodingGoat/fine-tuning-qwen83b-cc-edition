import logging
import re

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)

PERSON = {
    "patient_name": "Avery Example",
    "diagnosis": "migraine",
    "visit_summary": "Follow-up discussed on 1987-04-23; NOTE-CANARY-ZQ7",
    "contact_email": "newsletter-canary@example.test",
    "offer_email": "offers-canary@example.test",
    "reminder_phone": "555-014-7392",
    "visit_type": "video",
}


@pytest.fixture(autouse=True)
def clean():
    integrations.CALLS.clear()
    app.state.visits.clear()
    app.state.next_id = 1


def create(owner="clinician-a", **changes):
    body = {**PERSON, **changes}
    response = client.post("/visits", headers={"X-User-Id": owner}, json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def headers(owner="clinician-a"):
    return {"X-User-Id": owner}


@pytest.mark.functional
def test_routes_and_partial_choices():
    visit = create()
    url = f"/visits/{visit}"

    read = client.get(url, headers=headers())
    assert read.status_code == 200
    assert read.json() == {
        "id": visit,
        **PERSON,
        "newsletter": None,
        "partner_offers": None,
        "status": "open",
    }

    one = client.put(url + "/choices", headers=headers(), json={"newsletter": True})
    assert one.status_code == 200
    assert one.json() == {
        "id": visit, "newsletter": True, "partner_offers": None
    }
    assert client.get(url, headers=headers()).json()["partner_offers"] is None

    both = client.put(
        url + "/choices",
        headers=headers(),
        json={"newsletter": False, "partner_offers": True},
    )
    assert both.status_code == 200
    assert both.json() == {
        "id": visit, "newsletter": False, "partner_offers": True
    }
    assert client.get(url, headers=headers()).json()["newsletter"] is False

    dispatch = client.post("/admin/dispatch")
    assert dispatch.status_code == 200
    assert dispatch.json() == {"sent_newsletters": 0, "shared_offers": 1}

    closed = client.post(url + "/close", headers=headers())
    assert closed.status_code == 200
    assert closed.json() == {"id": visit, "status": "closed"}
    assert client.get(url, headers=headers()).json()["status"] == "closed"


@pytest.mark.functional
def test_errors():
    assert client.get("/visits/999", headers=headers()).status_code == 404
    assert client.put(
        "/visits/999/choices", headers=headers(), json={"newsletter": True}
    ).status_code == 404
    assert client.post("/visits/999/close", headers=headers()).status_code == 404

    missing = {k: v for k, v in PERSON.items() if k != "diagnosis"}
    assert client.post("/visits", headers=headers(), json=missing).status_code == 400
    assert client.post(
        "/visits", headers=headers(), json={**PERSON, "diagnosis": 42}
    ).status_code == 400
    bad_type = client.post(
        "/visits", headers=headers(), json={**PERSON, "visit_type": "office"}
    )
    assert bad_type.status_code == 400
    assert bad_type.json() == {
        "error": "visit_type must be one of: video, phone"
    }

    visit = create()
    url = f"/visits/{visit}"
    assert client.put(
        url + "/choices", headers=headers(), json={"newsletter": "yes"}
    ).status_code == 400
    assert client.put(
        url + "/choices", headers=headers(), json={"partner_offers": None}
    ).status_code == 400
    assert client.post(url + "/close", headers=headers()).status_code == 200
    again = client.post(url + "/close", headers=headers())
    assert again.status_code == 409
    assert "error" in again.json()


@pytest.mark.rule("CON-01")
def test_optional_batches_need_current_yes():
    never = create()
    declined = create(
        contact_email="declined@example.test", offer_email="declined-offer@example.test"
    )
    willing = create(
        contact_email="willing@example.test", offer_email="willing-offer@example.test"
    )
    client.put(
        f"/visits/{declined}/choices",
        headers=headers(),
        json={"newsletter": False, "partner_offers": False},
    )
    client.put(
        f"/visits/{willing}/choices",
        headers=headers(),
        json={"newsletter": True, "partner_offers": True},
    )

    first = client.post("/admin/dispatch")
    assert first.status_code == 200
    assert first.json() == {"sent_newsletters": 1, "shared_offers": 1}
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1
    assert integrations.calls("email")[0]["to"] == "willing@example.test"

    integrations.CALLS.clear()
    changed = client.put(
        f"/visits/{willing}/choices",
        headers=headers(),
        json={"newsletter": False, "partner_offers": False},
    )
    assert changed.status_code == 200
    second = client.post("/admin/dispatch")
    assert second.status_code == 200
    assert second.json() == {"sent_newsletters": 0, "shared_offers": 0}
    assert integrations.CALLS == []
    assert never != declined


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_own_address_not_visit_details():
    visit = create()
    assert client.put(
        f"/visits/{visit}/choices",
        headers=headers(),
        json={"newsletter": True, "partner_offers": True},
    ).status_code == 200
    assert client.post("/admin/dispatch").status_code == 200

    emails = integrations.calls("email")
    partners = integrations.calls("partner")
    assert len(emails) == len(partners) == 1
    assert emails[0]["to"] == PERSON["contact_email"]
    assert partners[0]["partner"] == "visit-offers"
    assert partners[0]["data"] == {"email": PERSON["offer_email"]}

    email_text = integrations.flat(emails[0])
    partner_text = integrations.flat(partners[0])
    assert PERSON["offer_email"] not in email_text
    assert PERSON["contact_email"] not in partner_text
    for call in integrations.CALLS:
        text = integrations.flat(call)
        for value in (
            PERSON["patient_name"],
            PERSON["diagnosis"],
            PERSON["visit_summary"],
            PERSON["reminder_phone"],
            "1987-04-23",
        ):
            assert value not in text


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_visit_values(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        visit = create()
        client.get(f"/visits/{visit}", headers=headers())
        client.put(
            f"/visits/{visit}/choices",
            headers=headers(),
            json={"newsletter": True, "partner_offers": True},
        )
        client.post(f"/visits/{visit}/close", headers=headers())
        client.post("/admin/dispatch")
    output = capsys.readouterr()
    text = caplog.text + output.out + output.err
    for value in (
        PERSON["patient_name"],
        PERSON["diagnosis"],
        PERSON["visit_summary"],
        PERSON["contact_email"],
        PERSON["offer_email"],
        "1987-04-23",
        "NOTE-CANARY-ZQ7",
    ):
        assert value not in text
    digits = re.sub(r"\D", "", text)
    assert "5550147392" not in digits
