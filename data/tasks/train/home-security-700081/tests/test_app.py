import logging

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)
STAMP = "2035-06-01T12:00:00+00:00"
CUTOFF = "2036-01-01T00:00:00+00:00"


@pytest.fixture(autouse=True)
def clear_previous_events():
    client.post("/admin/retention/run", json={"cutoff": "9999-01-01T00:00:00+00:00"})
    integrations.CALLS.clear()
    yield
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def event(**changes):
    data = {
        "occurred_at": STAMP,
        "address": "81 Example Lane",
        "resident_names": ["Avery Example"],
        "footage_refs": ["camera-front-81"],
        "callback_phone": "202-555-0181",
        "notification_email": "avery@example.test",
        "event_note": "A parcel was left by the door.",
    }
    data.update(changes)
    return data


def add(user, **changes):
    response = client.post("/events", headers=headers(user), json=event(**changes))
    assert response.status_code == 200, response.text
    return response.json()


def sweep(cutoff=CUTOFF):
    response = client.post("/admin/retention/run", json={"cutoff": cutoff})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_events_are_listed_for_their_household_and_retained_by_time():
    old = add("functional-house-a", event_note="Earlier arrival")
    newer = add(
        "functional-house-a",
        occurred_at=CUTOFF,
        event_note="Arrival exactly at the cutoff",
    )
    add("functional-house-b", event_note="Different household")

    listing = client.get("/events", headers=headers("functional-house-a"))
    assert listing.status_code == 200
    assert listing.json() == {"events": [old, newer]}
    assert client.get("/events", headers=headers("functional-house-b")).json()["events"][0][
        "event_note"
    ] == "Different household"

    result = sweep()
    assert result == {"removed_count": 2, "reports_sent": 0}
    assert client.get("/events", headers=headers("functional-house-a")).json() == {
        "events": [newer]
    }


@pytest.mark.functional
def test_preference_routes_and_required_user_header():
    user = headers("functional-preference-house")
    response = client.get("/preferences/retention-analytics", headers=user)
    assert response.status_code == 200
    assert response.json() == {"retention_analytics": False}

    response = client.put(
        "/preferences/retention-analytics",
        headers=user,
        json={"retention_analytics": True},
    )
    assert response.status_code == 200
    assert response.json() == {"retention_analytics": True}
    assert client.get("/preferences/retention-analytics", headers=user).json() == {
        "retention_analytics": True
    }
    assert client.get("/events").status_code == 401


@pytest.mark.rule("CON-01")
def test_unanswered_and_explicitly_declined_choices_send_no_summary():
    add("unanswered-house")
    add("declined-house")
    response = client.put(
        "/preferences/retention-analytics",
        headers=headers("declined-house"),
        json={"retention_analytics": False},
    )
    assert response.status_code == 200

    assert sweep() == {"removed_count": 2, "reports_sent": 0}
    assert integrations.calls("analytics") == []


@pytest.mark.rule("CON-01")
def test_yes_sends_a_summary_and_withdrawal_takes_effect_on_next_run():
    user = "choice-house"
    assert client.put(
        "/preferences/retention-analytics",
        headers=headers(user),
        json={"retention_analytics": True},
    ).json() == {"retention_analytics": True}
    add(user)
    add(user, event_note="Second arrival")
    assert sweep() == {"removed_count": 2, "reports_sent": 1}
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "retention_summary",
            "properties": {"user_id": user, "removed_count": 2},
        }
    ]

    add(user, event_note="Arrival after choice changed")
    assert client.put(
        "/preferences/retention-analytics",
        headers=headers(user),
        json={"retention_analytics": False},
    ).json() == {"retention_analytics": False}
    assert client.get("/preferences/retention-analytics", headers=headers(user)).json() == {
        "retention_analytics": False
    }
    assert sweep() == {"removed_count": 1, "reports_sent": 0}
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.rule("LOG-01")
def test_ordinary_operations_do_not_log_event_details(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in [logging.getLogger(), *logging.root.manager.loggerDict.values()]:
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    values = {
        "address": "81 Juniper Canary Terrace",
        "resident_names": ["Marina Canaryvale"],
        "footage_refs": ["footage-781234680-canary"],
        "callback_phone": "202-555-0187",
        "notification_email": "marina.canary@example.test",
        "event_note": "Canary note: birthday 1992-03-19, entry code 781234680.",
    }
    add("logging-house", **values)
    client.get("/events", headers=headers("logging-house"))
    client.put(
        "/preferences/retention-analytics",
        headers=headers("logging-house"),
        json={"retention_analytics": True},
    )
    sweep()

    output = "\n".join(record.getMessage() for record in caplog.records)
    captured = capsys.readouterr()
    output += captured.out + captured.err
    for value in (
        values["address"],
        values["resident_names"][0],
        values["footage_refs"][0],
        values["callback_phone"],
        "2025550187",
        values["notification_email"],
        values["event_note"],
        "1992-03-19",
        "781234680",
    ):
        assert value not in output
    assert any(record.name == "app" for record in caplog.records)
