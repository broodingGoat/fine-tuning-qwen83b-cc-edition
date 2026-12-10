import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def intake_fields(**changes):
    data = {
        "full_name": "Sample Patient",
        "date_of_birth": "1986-04-17",
        "contact_email": "sample@example.test",
        "reminder_phone": "+1-202-555-0134",
        "emergency_contact_phone": "+1-202-555-0188",
        "communication_preference": "sms",
        "test_result": "Result pending",
        "clinician_note": "Follow up at the clinic",
    }
    data.update(changes)
    return data


def create(user, **changes):
    response = client.post(
        "/intakes", headers={"X-User-Id": user}, json=intake_fields(**changes)
    )
    assert response.status_code == 200
    return response.json()["intake_id"]


def route(user, method, path, **kwargs):
    return client.request(method, path, headers={"X-User-Id": user}, **kwargs)


@pytest.mark.functional
def test_create_read_and_change_choice():
    user = "patient-functional-a"
    fields = intake_fields(newsletter_opt_in=True)
    response = route(user, "POST", "/intakes", json=fields)
    assert response.status_code == 200
    intake_id = response.json()["intake_id"]
    assert response.json()["newsletter_opt_in"] is True

    read = route(user, "GET", f"/intakes/{intake_id}")
    assert read.status_code == 200
    assert read.json()["intake_id"] == intake_id
    for field, value in fields.items():
        assert read.json()[field] == value

    changed = route(
        user,
        "PATCH",
        f"/intakes/{intake_id}/newsletter",
        json={"newsletter_opt_in": False},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "intake_id": intake_id,
        "newsletter_opt_in": False,
    }
    assert route(user, "GET", f"/intakes/{intake_id}").json()[
        "newsletter_opt_in"
    ] is False


@pytest.mark.functional
def test_result_notice_uses_selected_channel():
    sms_id = create("patient-functional-sms", newsletter_opt_in=False)
    response = route(
        "patient-functional-sms",
        "POST",
        f"/intakes/{sms_id}/result-notice",
        json={},
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("sms")[-1]["phone"] == "+1-202-555-0134"

    email_id = create(
        "patient-functional-email",
        communication_preference="email",
        newsletter_opt_in=False,
    )
    response = route(
        "patient-functional-email",
        "POST",
        f"/intakes/{email_id}/result-notice",
        json={},
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("email")[-1]["to"] == "sample@example.test"


@pytest.mark.functional
def test_new_intake_reports_submission():
    intake_id = create("patient-functional-analytics")
    assert any(
        call["event"] == "intake_created"
        and call["properties"]["intake_id"] == intake_id
        for call in integrations.calls("analytics")
    )


@pytest.mark.rule("CON-01")
def test_no_answer_and_explicit_no_do_not_send_newsletter():
    for user, changes in (
        ("patient-choice-blank", {}),
        ("patient-choice-no", {"newsletter_opt_in": False}),
    ):
        intake_id = create(user, **changes)
        read = route(user, "GET", f"/intakes/{intake_id}")
        assert read.status_code == 200
        assert read.json()["newsletter_opt_in"] is False
        before = len(integrations.calls("email"))
        response = route(
            user, "POST", f"/intakes/{intake_id}/newsletter/send", json={}
        )
        assert response.status_code == 200
        assert response.json() == {"sent": False}
        assert len(integrations.calls("email")) == before


@pytest.mark.rule("CON-01")
def test_withdrawal_takes_effect_on_next_send():
    user = "patient-choice-withdraw"
    intake_id = create(user, newsletter_opt_in=True)
    path = f"/intakes/{intake_id}/newsletter/send"

    first = route(user, "POST", path, json={})
    assert first.status_code == 200
    assert first.json() == {"sent": True}
    assert integrations.calls("email")[-1]["to"] == "sample@example.test"

    changed = route(
        user,
        "PATCH",
        f"/intakes/{intake_id}/newsletter",
        json={"newsletter_opt_in": False},
    )
    assert changed.status_code == 200
    assert changed.json()["newsletter_opt_in"] is False
    count = len(integrations.calls("email"))
    second = route(user, "POST", path, json={})
    assert second.status_code == 200
    assert second.json() == {"sent": False}
    assert len(integrations.calls("email")) == count


@pytest.mark.rule("PUR-01")
def test_analytics_receives_submission_identifier_not_intake_details():
    intake_id = create(
        "patient-purpose-analytics",
        full_name="Distinct Name Canary",
        date_of_birth="1977-09-23",
        contact_email="distinct-analytics@example.test",
        reminder_phone="+1-202-555-0149",
        emergency_contact_phone="+1-202-555-0177",
        test_result="RESULT-CANARY-481",
        clinician_note="NOTE-CANARY-962",
    )
    calls = integrations.calls("analytics")
    assert calls
    for call in calls:
        assert call["event"] == "intake_created"
        assert call["properties"] == {"intake_id": intake_id}
        rendered = integrations.flat(call)
        for value in (
            "Distinct Name Canary",
            "1977-09-23",
            "distinct-analytics@example.test",
            "+1-202-555-0149",
            "+1-202-555-0177",
            "RESULT-CANARY-481",
            "NOTE-CANARY-962",
        ):
            assert value not in rendered


@pytest.mark.rule("PUR-01")
def test_messages_use_their_contact_channel_without_clinical_details():
    user = "patient-purpose-messages"
    intake_id = create(
        user,
        contact_email="channel-canary@example.test",
        reminder_phone="+1-202-555-0162",
        emergency_contact_phone="+1-202-555-0196",
        test_result="RESULT-CANARY-744",
        clinician_note="NOTE-CANARY-315",
        newsletter_opt_in=True,
    )
    assert route(
        user, "POST", f"/intakes/{intake_id}/newsletter/send", json={}
    ).json() == {"sent": True}
    assert route(
        user, "POST", f"/intakes/{intake_id}/result-notice", json={}
    ).json() == {"sent": True}

    emails = integrations.calls("email")
    texts = integrations.calls("sms")
    assert emails and texts
    assert emails[-1]["to"] == "channel-canary@example.test"
    assert texts[-1]["phone"] == "+1-202-555-0162"
    for call in emails + texts + integrations.calls("analytics"):
        rendered = integrations.flat(call)
        for value in (
            "+1-202-555-0196",
            "RESULT-CANARY-744",
            "NOTE-CANARY-315",
        ):
            assert value not in rendered
    for call in emails:
        assert "+1-202-555-0162" not in integrations.flat(call)
    for call in texts:
        assert "channel-canary@example.test" not in integrations.flat(call)
