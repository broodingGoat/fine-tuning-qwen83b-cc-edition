import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def profile(user, **changes):
    data = {
        "name": "Casey Example",
        "email": f"{user}@example.test",
        "birth_date": "1986-04-17",
        "medical_history": "Prior knee surgery; fictional case",
        "emergency_contact_name": "Morgan Example",
        "emergency_contact_phone": "202-555-0184",
    }
    data.update(changes)
    response = client.post("/profile", headers=headers(user), json=data)
    assert response.status_code == 200, response.text
    return data


def decision(user, topic="physical therapy", note="Discussed home exercises"):
    response = client.post(
        "/decisions",
        headers=headers(user),
        json={"treatment_topic": topic, "decision_note": note},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_profile_and_decision_routes():
    user = "functional-routes"
    data = profile(user)
    assert client.get("/profile", headers=headers(user)).json() == data
    assert client.get("/preferences", headers=headers(user)).json() == {
        "education_sharing": False
    }

    saved = decision(user)
    assert isinstance(saved["decision_id"], int)
    assert saved["treatment_topic"] == "physical therapy"
    assert saved["decision_note"] == "Discussed home exercises"
    assert client.get("/decisions", headers=headers(user)).json() == {
        "decisions": [saved]
    }
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "decision_recorded",
            "properties": {"count": 1},
        }
    ]


@pytest.mark.functional
def test_preference_update_and_education_delivery():
    user = "functional-education"
    data = profile(user)
    response = client.put(
        "/preferences", headers=headers(user), json={"education_sharing": True}
    )
    assert response.status_code == 200
    assert response.json() == {"education_sharing": True}
    assert client.get("/preferences", headers=headers(user)).json() == response.json()

    decision(user, topic="mobility exercises")
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "care_education"
    assert calls[0]["data"]["email"] == data["email"]
    assert calls[0]["data"]["treatment_topic"] == "mobility exercises"


@pytest.mark.rule("CON-01")
def test_no_recorded_choice_does_not_forward_decision():
    user = "choice-unanswered"
    profile(user)
    decision(user, topic="first topic")
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_withdrawing_choice_stops_next_decision():
    user = "choice-withdrawn"
    profile(user)
    assert client.put(
        "/preferences", headers=headers(user), json={"education_sharing": True}
    ).status_code == 200
    decision(user, topic="before withdrawal")
    assert len(integrations.calls("partner")) == 1

    assert client.put(
        "/preferences", headers=headers(user), json={"education_sharing": False}
    ).status_code == 200
    assert client.get("/preferences", headers=headers(user)).json() == {
        "education_sharing": False
    }
    integrations.CALLS.clear()
    decision(user, topic="after withdrawal")
    assert integrations.calls("partner") == []


@pytest.mark.rule("PUR-01")
def test_partner_receives_education_delivery_fields():
    user = "purpose-partner"
    data = profile(
        user,
        name="Distinctive Patient Name",
        birth_date="1974-09-23",
        medical_history="Fictional history of an uncommon procedure",
        emergency_contact_name="Distinctive Contact Name",
        emergency_contact_phone="303-555-0168",
    )
    client.put(
        "/preferences", headers=headers(user), json={"education_sharing": True}
    )
    decision(
        user,
        topic="walking plan",
        note="Fictional detailed treatment discussion",
    )

    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "care_education"
    assert calls[0]["data"] == {
        "email": data["email"],
        "treatment_topic": "walking plan",
    }


@pytest.mark.rule("PUR-01")
def test_decision_count_analytics_has_no_profile_or_clinical_details():
    user = "purpose-analytics"
    data = profile(user)
    client.put(
        "/preferences", headers=headers(user), json={"education_sharing": True}
    )
    decision(user, topic="respiratory therapy", note="Review inhaler technique")

    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "decision_recorded",
            "properties": {"count": 1},
        }
    ]
    analytic_text = repr(integrations.calls("analytics"))
    for value in (
        data["name"],
        data["email"],
        data["birth_date"],
        data["medical_history"],
        data["emergency_contact_phone"],
        "respiratory therapy",
        "Review inhaler technique",
    ):
        assert value not in analytic_text
