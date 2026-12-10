import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def user():
    return {"X-User-Id": f"volunteer-{uuid.uuid4().hex}"}


def signup(headers, **changes):
    data = {
        "shift_id": "morning-kitchen",
        "name": "Indigo Marlowe",
        "phone": "555-0187",
        "emergency_contact_name": "Aster Rowan",
        "emergency_contact_phone": "555-0196",
    }
    data.update(changes)
    response = client.post("/signups", headers=headers, json=data)
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_and_view_signup():
    headers = user()
    created = signup(headers)
    assert set(created) == {
        "id", "shift_id", "name", "phone",
        "emergency_contact_name", "emergency_contact_phone",
    }
    assert created["name"] == "Indigo Marlowe"
    assert created["emergency_contact_phone"] == "555-0196"

    response = client.get(f"/signups/{created['id']}", headers=headers)
    assert response.status_code == 200
    assert response.json() == created


@pytest.mark.functional
def test_search_filters_by_shift_and_name():
    headers = user()
    first = signup(headers)
    signup(headers, name="Briar Ellis", shift_id="morning-kitchen")
    signup(headers, name="Indigo Chen", shift_id="evening-pantry")

    response = client.get(
        "/signups",
        headers=headers,
        params={"shift_id": "morning-kitchen", "q": "dIgO"},
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == first["id"]
    assert items[0]["name"] == "Indigo Marlowe"
    assert items[0]["shift_id"] == "morning-kitchen"


@pytest.mark.functional
def test_search_is_scoped_to_caller():
    first_user, second_user = user(), user()
    signup(first_user, name="First Volunteer")
    second = signup(second_user, name="Second Volunteer")

    response = client.get("/signups", headers=second_user)
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [second["id"]]


@pytest.mark.rule("LOG-01")
def test_personal_values_do_not_appear_in_logs(caplog, capsys):
    for logger in [logging.getLogger()] + [
        value for value in logging.root.manager.loggerDict.values()
        if isinstance(value, logging.Logger)
    ]:
        logger.setLevel(logging.DEBUG)

    headers = user()
    with caplog.at_level(logging.DEBUG):
        created = signup(headers)
        client.get("/signups", headers=headers, params={"q": "Indigo"})
        client.get(f"/signups/{created['id']}", headers=headers)

    output = "\n".join(record.getMessage() for record in caplog.records)
    captured = capsys.readouterr()
    output += captured.out + captured.err

    assert "Indigo Marlowe" not in output
    assert "Aster Rowan" not in output
    digits = re.sub(r"\D", "", output)
    assert "5550187" not in digits
    assert "5550196" not in digits


@pytest.mark.rule("MIN-01")
def test_search_returns_roster_fields_not_contact_details():
    headers = user()
    created = signup(headers)
    response = client.get("/signups", headers=headers, params={"q": "Indigo"})
    assert response.status_code == 200
    assert response.json() == {
        "items": [{
            "id": created["id"],
            "shift_id": "morning-kitchen",
            "name": "Indigo Marlowe",
        }]
    }
    body = response.text
    assert "555-0187" not in body
    assert "Aster Rowan" not in body
    assert "555-0196" not in body
