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


def household(**changes):
    token = uuid.uuid4().hex[:12]
    data = {
        "household_id": "hh-" + token,
        "user_id": "member-" + token,
        "name": "Cedar Household",
        "family_members": ["Cedar One", "Cedar Two"],
        "religion": "Quaker",
        "contact_email": f"cedar-{token}@example.test",
        "contact_phone": "202-555-0147",
        "pastoral_notes": "Visit after the spring gathering",
        "anniversary_date": "2008-04-19",
    }
    data.update(changes)
    response = client.post("/admin/households", json=data)
    assert response.status_code == 200, response.text
    assert response.json() == {"household_id": data["household_id"]}
    return data


def headers(data):
    return {"X-User-Id": data["user_id"]}


def entry(data):
    return {
        "household_id": data["household_id"],
        "name": data["name"],
        "family_members": data["family_members"],
        "religion": data["religion"],
    }


def own_entry(response, data):
    return [
        item for item in response.json()["entries"]
        if item["household_id"] == data["household_id"]
    ]


@pytest.mark.functional
def test_household_view_and_choice_routes():
    data = household()
    response = client.get("/me/household", headers=headers(data))
    assert response.status_code == 200
    assert response.json()["name"] == data["name"]
    assert response.json()["contact_email"] == data["contact_email"]

    response = client.put(
        "/me/directory-choice",
        headers=headers(data),
        json={"share_in_directory": True},
    )
    assert response.status_code == 200
    assert response.json() == {"share_in_directory": True}
    assert client.get(
        "/me/directory-choice", headers=headers(data)
    ).json() == {"share_in_directory": True}


@pytest.mark.functional
def test_directory_is_visible_to_other_members():
    listed = household()
    viewer = household()
    client.put(
        "/me/directory-choice",
        headers=headers(listed),
        json={"share_in_directory": True},
    )
    response = client.get("/directory", headers=headers(viewer))
    assert response.status_code == 200
    assert own_entry(response, listed) == [entry(listed)]


@pytest.mark.functional
def test_missing_member_has_no_household():
    response = client.get(
        "/me/household",
        headers={"X-User-Id": "absent-" + uuid.uuid4().hex},
    )
    assert response.status_code == 404


@pytest.mark.rule("MIN-01")
def test_views_have_the_fields_needed_by_each_screen():
    data = household()
    mine = client.get("/me/household", headers=headers(data))
    assert mine.status_code == 200
    assert mine.json() == {
        key: data[key]
        for key in (
            "household_id",
            "name",
            "family_members",
            "religion",
            "contact_email",
            "contact_phone",
        )
    }

    client.put(
        "/me/directory-choice",
        headers=headers(data),
        json={"share_in_directory": True},
    )
    directory = client.get("/directory", headers=headers(data))
    assert directory.status_code == 200
    assert own_entry(directory, data) == [entry(data)]


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_household_values(caplog, capsys):
    token = uuid.uuid4().hex[:10]
    data_values = {
        "name": "DistinctiveName" + token,
        "family_members": ["DistinctiveRelative" + token],
        "religion": "DistinctiveFaith" + token,
        "contact_email": f"distinctive-{token}@example.test",
        "contact_phone": "202-555-0198",
        "pastoral_notes": "DistinctiveVisitNote" + token,
        "anniversary_date": "1974-11-23",
    }
    with caplog.at_level(logging.DEBUG):
        data = household(**data_values)
        client.get("/me/household", headers=headers(data))
        client.put(
            "/me/directory-choice",
            headers=headers(data),
            json={"share_in_directory": True},
        )
        client.get("/me/directory-choice", headers=headers(data))
        client.get("/directory", headers=headers(data))

    captured = capsys.readouterr()
    output = (
        caplog.text
        + "\n"
        + "\n".join(record.getMessage() for record in caplog.records)
        + captured.out
        + captured.err
    )
    for value in (
        data_values["name"],
        data_values["family_members"][0],
        data_values["religion"],
        data_values["contact_email"],
        data_values["contact_phone"],
        data_values["pastoral_notes"],
        data_values["anniversary_date"],
    ):
        assert value not in output


@pytest.mark.rule("CON-01")
def test_directory_choice_starts_off_and_withdrawal_takes_effect():
    subject = household()
    viewer = household()
    assert client.get(
        "/me/directory-choice", headers=headers(subject)
    ).json() == {"share_in_directory": False}

    before = client.get("/directory", headers=headers(viewer))
    assert before.status_code == 200
    assert own_entry(before, subject) == []

    enabled = client.put(
        "/me/directory-choice",
        headers=headers(subject),
        json={"share_in_directory": True},
    )
    assert enabled.json() == {"share_in_directory": True}
    assert own_entry(
        client.get("/directory", headers=headers(viewer)), subject
    ) == [entry(subject)]

    disabled = client.put(
        "/me/directory-choice",
        headers=headers(subject),
        json={"share_in_directory": False},
    )
    assert disabled.json() == {"share_in_directory": False}
    assert client.get(
        "/me/directory-choice", headers=headers(subject)
    ).json() == {"share_in_directory": False}
    assert own_entry(
        client.get("/directory", headers=headers(viewer)), subject
    ) == []
