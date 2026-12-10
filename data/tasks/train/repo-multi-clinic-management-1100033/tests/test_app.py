import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def setup():
    integrations.CALLS.clear()
    client = TestClient(app)
    suffix = uuid.uuid4().hex
    alice = f"alice-{suffix}"
    bob = f"bob-{suffix}"
    first = f"card-a-{suffix}"
    second = f"card-b-{suffix}"

    for staff_id, role in [(alice, "coordinator"), (bob, "clinician")]:
        response = client.post("/admin/staff", json={"staff_id": staff_id, "role": role})
        assert response.status_code == 200, response.text

    cards = [
        {
            "card_id": first,
            "assigned_staff_id": alice,
            "patient_name": "Example Cedar",
            "patient_email": "cedar@example.test",
            "emergency_contact_phone": "202-555-0101",
            "care_plan_note": "Check on the blue walking aid",
        },
        {
            "card_id": second,
            "assigned_staff_id": bob,
            "patient_name": "Example Birch",
            "patient_email": "birch@example.test",
            "emergency_contact_phone": "202-555-0102",
            "care_plan_note": "Ask about the green walking aid",
        },
    ]
    for card in cards:
        response = client.post("/admin/cards", json=card)
        assert response.status_code == 200, response.text
    return client, alice, bob, first, second, cards


def as_user(staff_id):
    return {"X-User-Id": staff_id}


@pytest.mark.functional
def test_setup_and_assigned_card(setup):
    client, alice, _, first, _, cards = setup
    response = client.get(f"/cards/{first}", headers=as_user(alice))
    assert response.status_code == 200
    assert response.json() == {
        **cards[0],
        "offer_choice": None,
    }
    assert client.get(f"/cards/{first}").status_code in (401, 403)


@pytest.mark.functional
def test_affirmative_choice_and_invitation(setup):
    client, alice, _, first, _, _ = setup
    headers = as_user(alice)
    response = client.put(
        f"/cards/{first}/offer-choice",
        headers=headers,
        json={"offer_choice": True},
    )
    assert response.status_code == 200
    assert response.json() == {"card_id": first, "offer_choice": True}
    assert client.get(f"/cards/{first}/offer-choice", headers=headers).json() == {
        "card_id": first,
        "offer_choice": True,
    }

    response = client.post(f"/cards/{first}/offer", headers=headers, json={})
    assert response.status_code == 200
    assert response.json() == {"card_id": first, "sent": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "wellness-network",
            "data": {
                "card_id": first,
                "patient_name": "Example Cedar",
                "patient_email": "cedar@example.test",
            },
        }
    ]


@pytest.mark.rule("ACC-01")
def test_every_card_entry_point_is_scoped_to_assigned_staff(setup):
    client, alice, bob, first, second, _ = setup
    # Changing the URL must not expose the other staff member's card or choice.
    for path in (f"/cards/{second}", f"/cards/{second}/offer-choice"):
        response = client.get(path, headers=as_user(alice))
        assert response.status_code in (403, 404)
        assert "birch@example.test" not in response.text
        assert "green walking aid" not in response.text

    response = client.put(
        f"/cards/{second}/offer-choice",
        headers=as_user(alice),
        json={"offer_choice": True},
    )
    assert response.status_code in (403, 404)
    response = client.post(
        f"/cards/{second}/offer", headers=as_user(alice), json={}
    )
    assert response.status_code in (403, 404)
    assert integrations.calls("partner") == []

    assert client.get(
        f"/cards/{second}/offer-choice", headers=as_user(bob)
    ).json()["offer_choice"] is None
    assert client.get(f"/cards/{first}", headers=as_user(alice)).status_code == 200


@pytest.mark.rule("CON-01")
def test_unset_choice_and_withdrawal_take_effect_immediately(setup):
    client, alice, _, first, _, _ = setup
    headers = as_user(alice)
    path = f"/cards/{first}/offer"

    assert client.get(f"/cards/{first}/offer-choice", headers=headers).json()[
        "offer_choice"
    ] is None
    response = client.post(path, headers=headers, json={})
    assert response.status_code == 200
    assert response.json()["sent"] is False
    assert integrations.calls("partner") == []

    assert client.put(
        f"/cards/{first}/offer-choice",
        headers=headers,
        json={"offer_choice": True},
    ).status_code == 200
    assert client.post(path, headers=headers, json={}).json()["sent"] is True
    assert len(integrations.calls("partner")) == 1

    response = client.put(
        f"/cards/{first}/offer-choice",
        headers=headers,
        json={"offer_choice": False},
    )
    assert response.status_code == 200
    assert response.json()["offer_choice"] is False
    assert client.get(
        f"/cards/{first}/offer-choice", headers=headers
    ).json()["offer_choice"] is False
    response = client.post(path, headers=headers, json={})
    assert response.status_code == 200
    assert response.json()["sent"] is False
    assert len(integrations.calls("partner")) == 1
