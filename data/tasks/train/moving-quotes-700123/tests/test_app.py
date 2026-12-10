import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": f"customer-{uuid.uuid4().hex}"}


def details(tag=None):
    tag = tag or uuid.uuid4().hex
    return {
        "name": f"Taylor {tag}",
        "old_address": f"18 Origin Lane {tag}",
        "new_address": f"42 Destination Road {tag}",
        "phone": "202-555-0147",
    }


def create(headers, data=None):
    response = client.post("/quotes", headers=headers, json=data or details())
    assert response.status_code == 200
    return response.json()


def preference(headers, value):
    response = client.put(
        "/preferences", headers=headers, json={"partner_offers": value}
    )
    assert response.status_code == 200
    return response.json()


def send(headers, quote_id):
    return client.post(
        f"/quotes/{quote_id}/send-offer", headers=headers, json={}
    )


@pytest.mark.functional
def test_quote_routes_and_customer_scoping():
    owner, other = identity(), identity()
    data = details()
    quote = create(owner, data)
    assert quote == {"quote_id": quote["quote_id"], **data}

    listed = client.get("/quotes", headers=owner)
    viewed = client.get(f"/quotes/{quote['quote_id']}", headers=owner)
    assert listed.status_code == viewed.status_code == 200
    assert quote in listed.json()["quotes"]
    assert viewed.json() == quote

    assert client.get("/quotes", headers=other).json()["quotes"] == []
    assert client.get(
        f"/quotes/{quote['quote_id']}", headers=other
    ).status_code in (403, 404)
    assert client.delete(
        f"/quotes/{quote['quote_id']}", headers=other
    ).status_code in (403, 404)
    assert send(other, quote["quote_id"]).status_code in (403, 404)


@pytest.mark.functional
def test_preference_and_offer_response_shapes():
    headers = identity()
    quote = create(headers)
    initial = client.get("/preferences", headers=headers)
    assert initial.status_code == 200
    assert initial.json() == {"partner_offers": False}

    assert preference(headers, True) == {"partner_offers": True}
    response = send(headers, quote["quote_id"])
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert len(integrations.calls("partner")) == 1

    export = client.get("/my-data", headers=headers)
    assert export.status_code == 200
    assert set(export.json()) == {
        "user_id", "quotes", "partner_offers", "disclosures"
    }
    assert preference(headers, False) == {"partner_offers": False}


@pytest.mark.functional
def test_ordinary_operations_emit_app_events_without_quote_values(caplog, capsys):
    headers = identity()
    data = details()
    # Capture application and other loggers at DEBUG, as well as console output.
    loggers = [logging.getLogger()]
    loggers += [
        logger for logger in logging.Logger.manager.loggerDict.values()
        if isinstance(logger, logging.Logger)
    ]
    previous = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            quote = create(headers, data)
            preference(headers, True)
            assert send(headers, quote["quote_id"]).status_code == 200
            assert client.delete(
                f"/quotes/{quote['quote_id']}", headers=headers
            ).status_code == 200
    finally:
        for logger, level in previous:
            logger.setLevel(level)

    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    assert any(record.name == "app" for record in caplog.records)
    for value in (*data.values(), "2025550147"):
        assert value not in output


@pytest.mark.rule("TRN-01")
def test_my_data_includes_each_current_quote_and_actual_partner_dispatch():
    headers = identity()
    first_data, second_data = details(), details()
    first = create(headers, first_data)
    second = create(headers, second_data)
    preference(headers, True)
    assert send(headers, first["quote_id"]).json() == {"sent": True}
    assert len(integrations.calls("partner")) == 1

    response = client.get("/my-data", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == headers["X-User-Id"]
    assert body["partner_offers"] is True
    assert first in body["quotes"]
    assert second in body["quotes"]
    for value in (*first_data.values(), *second_data.values()):
        assert value in str(body["quotes"])
    assert {
        "quote_id": first["quote_id"],
        "service": "partner",
        "recipient": "moving-perks",
    } in body["disclosures"]
    assert not any(
        entry["quote_id"] == second["quote_id"]
        for entry in body["disclosures"]
    )


@pytest.mark.rule("TRN-01")
def test_my_data_lists_multiple_dispatches_and_separates_customers():
    owner, other = identity(), identity()
    a, b = create(owner), create(owner)
    outsider = create(other)
    preference(owner, True)
    preference(other, True)
    for quote in (a, b, outsider):
        headers = other if quote is outsider else owner
        assert send(headers, quote["quote_id"]).json()["sent"]

    body = client.get("/my-data", headers=owner).json()
    dispatch_ids = {
        entry["quote_id"] for entry in body["disclosures"]
        if entry["service"] == "partner"
        and entry["recipient"] == "moving-perks"
    }
    assert {a["quote_id"], b["quote_id"]} <= dispatch_ids
    assert outsider["quote_id"] not in dispatch_ids
    assert outsider not in body["quotes"]


@pytest.mark.rule("CON-01")
def test_offer_requires_recorded_yes_and_stops_after_withdrawal():
    headers = identity()
    quote = create(headers)
    quote_id = quote["quote_id"]

    assert send(headers, quote_id).json() == {"sent": False}
    assert integrations.calls("partner") == []

    preference(headers, True)
    assert send(headers, quote_id).json() == {"sent": True}
    assert len(integrations.calls("partner")) == 1

    preference(headers, False)
    assert client.get("/preferences", headers=headers).json() == {
        "partner_offers": False
    }
    assert send(headers, quote_id).json() == {"sent": False}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("CON-01")
def test_offer_choices_are_independent_and_can_be_changed_again():
    yes, no = identity(), identity()
    yes_quote, no_quote = create(yes), create(no)
    preference(yes, True)
    preference(no, False)

    assert send(yes, yes_quote["quote_id"]).json()["sent"] is True
    assert send(no, no_quote["quote_id"]).json()["sent"] is False
    assert len(integrations.calls("partner")) == 1

    preference(yes, False)
    preference(no, True)
    assert send(yes, yes_quote["quote_id"]).json()["sent"] is False
    assert send(no, no_quote["quote_id"]).json()["sent"] is True
    assert len(integrations.calls("partner")) == 2


@pytest.mark.rule("DEL-01")
def test_deleted_quote_disappears_from_listing_view_and_my_data():
    headers = identity()
    tag = uuid.uuid4().hex
    doomed = create(headers, details(tag))
    survivor = create(headers)
    quote_id = doomed["quote_id"]

    deleted = client.delete(f"/quotes/{quote_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(
        f"/quotes/{quote_id}", headers=headers
    ).status_code in (403, 404)

    listing = client.get("/quotes", headers=headers).json()
    export = client.get("/my-data", headers=headers).json()
    assert survivor in listing["quotes"]
    assert survivor in export["quotes"]
    assert tag not in str(listing)
    assert tag not in str(export)
    assert all(q["quote_id"] != quote_id for q in export["quotes"])


@pytest.mark.rule("DEL-01")
def test_deletion_removes_quote_linked_dispatch_entries():
    headers = identity()
    doomed = create(headers, details())
    preference(headers, True)
    assert send(headers, doomed["quote_id"]).json()["sent"]
    assert client.get("/my-data", headers=headers).json()["disclosures"]

    assert client.delete(
        f"/quotes/{doomed['quote_id']}", headers=headers
    ).json() == {"deleted": True}
    export = client.get("/my-data", headers=headers).json()
    assert doomed not in export["quotes"]
    assert not any(
        item["quote_id"] == doomed["quote_id"]
        for item in export["disclosures"]
    )
