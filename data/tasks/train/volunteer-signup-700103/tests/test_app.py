import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def shift():
    return "shift-" + uuid.uuid4().hex


def signup(shift_id, user, name, phone, emergency_name, emergency_phone):
    response = client.post(
        "/signups",
        headers={"X-User-Id": user},
        json={
            "shift_id": shift_id,
            "name": name,
            "phone": phone,
            "emergency_contact_name": emergency_name,
            "emergency_contact_phone": emergency_phone,
        },
    )
    assert response.status_code in (200, 201)
    assert set(response.json()) == {"signup_id", "shift_id"}
    return response.json()["signup_id"]


def roster_members(response, shift_id):
    assert response.status_code == 200
    body = response.json()
    assert body["shift_id"] == shift_id
    return [
        {"signup_id": member["signup_id"], "name": member["name"]}
        for member in body["members"]
    ]


@pytest.mark.functional
def test_signup_details_and_roster_refresh():
    first_shift, second_shift = shift(), shift()
    alice = signup(
        first_shift, "volunteer-a", "Alice Rowan", "202-555-0101",
        "Robin Rowan", "202-555-0102",
    )
    bob = signup(
        second_shift, "volunteer-b", "Bob Cedar", "202-555-0103",
        "Casey Cedar", "202-555-0104",
    )

    headers = {"X-User-Id": "volunteer-a"}
    detail = client.get(f"/signups/{alice}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "signup_id": alice,
        "shift_id": first_shift,
        "name": "Alice Rowan",
        "phone": "202-555-0101",
        "emergency_contact_name": "Robin Rowan",
        "emergency_contact_phone": "202-555-0102",
    }
    assert client.get(f"/signups/{bob}", headers=headers).status_code == 404

    roster_url = f"/shifts/{first_shift}/roster"
    for _ in range(2):
        assert roster_members(client.get(roster_url, headers=headers), first_shift) == [
            {"signup_id": alice, "name": "Alice Rowan"}
        ]

    updated = client.patch(
        f"/signups/{alice}",
        headers=headers,
        json={"name": "Alice Birch", "phone": "202-555-0199"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Alice Birch"
    assert updated.json()["phone"] == "202-555-0199"
    assert roster_members(client.get(roster_url, headers=headers), first_shift) == [
        {"signup_id": alice, "name": "Alice Birch"}
    ]

    newcomer = signup(
        first_shift, "volunteer-c", "Cora Pine", "202-555-0105",
        "Drew Pine", "202-555-0106",
    )
    assert roster_members(client.get(roster_url, headers=headers), first_shift) == [
        {"signup_id": alice, "name": "Alice Birch"},
        {"signup_id": newcomer, "name": "Cora Pine"},
    ]
    assert roster_members(
        client.get(f"/shifts/{second_shift}/roster", headers=headers),
        second_shift,
    ) == [{"signup_id": bob, "name": "Bob Cedar"}]


@pytest.mark.rule("MIN-01")
def test_roster_contains_just_the_fields_used_by_the_roster():
    shift_id = shift()
    one = signup(
        shift_id, "min-one", "Tansy Vale", "303-555-0141",
        "Wren Vale", "303-555-0142",
    )
    two = signup(
        shift_id, "min-two", "Hazel Brook", "303-555-0143",
        "Iris Brook", "303-555-0144",
    )
    url = f"/shifts/{shift_id}/roster"
    for _ in range(2):
        response = client.get(url, headers={"X-User-Id": "min-one"})
        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"shift_id", "members"}
        assert body["shift_id"] == shift_id
        assert body["members"] == [
            {"signup_id": one, "name": "Tansy Vale"},
            {"signup_id": two, "name": "Hazel Brook"},
        ]
        assert all(set(member) == {"signup_id", "name"} for member in body["members"])


@pytest.mark.rule("LOG-01")
def test_signup_values_do_not_appear_in_logs_or_console(caplog, capsys):
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("app").setLevel(logging.DEBUG)
        shift_id = shift()
        record = signup(
            shift_id, "log-volunteer", "Juniper Kestrel", "415-555-0171",
            "Marigold Finch", "415-555-0172",
        )
        client.get(
            f"/shifts/{shift_id}/roster",
            headers={"X-User-Id": "log-volunteer"},
        )
        client.patch(
            f"/signups/{record}",
            headers={"X-User-Id": "log-volunteer"},
            json={"name": "Juniper Sparrow", "phone": "415-555-0173"},
        )
        client.get(
            f"/signups/{record}", headers={"X-User-Id": "log-volunteer"}
        )
        client.get(
            f"/shifts/{shift_id}/roster",
            headers={"X-User-Id": "log-volunteer"},
        )

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    for value in ("Juniper Kestrel", "Marigold Finch", "Juniper Sparrow"):
        assert value not in captured
    digits = re.sub(r"\D", "", captured)
    for phone in ("4155550171", "4155550172", "4155550173"):
        assert phone not in digits
