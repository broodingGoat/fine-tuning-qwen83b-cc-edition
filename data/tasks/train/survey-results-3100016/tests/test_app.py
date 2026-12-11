import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    return TestClient(app)


def owner():
    return {"X-User-Id": "survey-" + uuid.uuid4().hex}


def make(client, headers=None, **changes):
    headers = headers or owner()
    data = {
        "respondent_email": f"respondent-{uuid.uuid4().hex}@example.test",
        "reminder_phone": "202-555-0142",
        "answers": "I prefer short surveys",
        "age": 37,
        "survey_channel": "web",
    }
    data.update(changes)
    response = client.post("/responses", headers=headers, json=data)
    assert response.status_code == 200
    return response.json()["id"], headers, data


@pytest.mark.functional
def test_routes_and_partial_choices(client):
    number, headers, data = make(client)
    assert isinstance(number, int)
    result = client.get(f"/responses/{number}", headers=headers)
    assert result.status_code == 200
    assert result.json()["respondent_email"] == data["respondent_email"]
    assert set(result.json()) == {
        "id", "respondent_email", "reminder_phone", "answers", "age",
        "survey_channel", "partner_offers", "newsletter", "closed",
    }

    first = client.patch(
        f"/responses/{number}/choices",
        headers=headers,
        json={"partner_offers": True},
    )
    assert first.status_code == 200
    before = client.get(f"/responses/{number}", headers=headers).json()
    assert before["partner_offers"] is True
    other_before = before["newsletter"]

    second = client.patch(
        f"/responses/{number}/choices",
        headers=headers,
        json={"newsletter": True},
    )
    assert second.status_code == 200
    after = client.get(f"/responses/{number}", headers=headers).json()
    assert after["partner_offers"] is True
    assert after["newsletter"] is True
    assert second.json() == {
        "id": number, "partner_offers": True, "newsletter": True
    }
    assert before["newsletter"] == other_before

    both = client.patch(
        f"/responses/{number}/choices",
        headers=headers,
        json={"partner_offers": False, "newsletter": False},
    )
    assert both.status_code == 200
    assert both.json()["partner_offers"] is False
    assert both.json()["newsletter"] is False

    closed = client.post(f"/responses/{number}/close", headers=headers)
    assert closed.status_code == 200
    assert closed.json() == {"id": number, "closed": True}
    assert client.post(f"/responses/{number}/close", headers=headers).status_code == 400

    exported = client.get("/admin/responses/export")
    assert exported.status_code == 200
    assert any(r["id"] == number for r in exported.json()["records"])

    dispatched = client.post("/admin/offers/send")
    assert dispatched.status_code == 200
    assert set(dispatched.json()) == {"newsletter_sent", "partner_shared"}
    assert all(isinstance(v, int) for v in dispatched.json().values())

    deleted = client.delete(f"/responses/{number}", headers=headers)
    assert deleted.status_code == 204
    assert deleted.content == b""


@pytest.mark.functional
def test_input_and_missing_records(client):
    headers = owner()
    bad = {
        "respondent_email": "a@example.test",
        "reminder_phone": "202-555-0199",
        "answers": "yes",
        "age": 29,
        "survey_channel": "web",
    }
    assert client.post("/responses", headers=headers, json={
        k: v for k, v in bad.items() if k != "age"
    }).status_code == 422
    assert client.post("/responses", headers=headers, json={
        **bad, "age": "twenty-nine"
    }).status_code == 422
    invalid = client.post("/responses", headers=headers, json={
        **bad, "survey_channel": "telephone"
    })
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid survey_channel"}

    number, headers, _ = make(client, headers)
    assert client.patch(
        f"/responses/{number}/choices",
        headers=headers,
        json={"newsletter": "yes"},
    ).status_code == 422
    assert client.patch(
        f"/responses/{number}/choices", headers=headers, json={}
    ).status_code == 422
    assert client.get(f"/responses/{number}").status_code == 422

    unknown = 1000000000
    assert client.get(f"/responses/{unknown}", headers=headers).status_code == 404
    assert client.patch(
        f"/responses/{unknown}/choices",
        headers=headers,
        json={"newsletter": True},
    ).status_code == 404
    assert client.post(
        f"/responses/{unknown}/close", headers=headers
    ).status_code == 404
    assert client.delete(
        f"/responses/{unknown}", headers=headers
    ).status_code == 404


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_dispatch(client):
    untouched, _, _ = make(client)
    declined, declined_headers, _ = make(client)
    willing, willing_headers, willing_data = make(client)

    assert client.patch(
        f"/responses/{declined}/choices",
        headers=declined_headers,
        json={"newsletter": False, "partner_offers": False},
    ).status_code == 200
    assert client.patch(
        f"/responses/{willing}/choices",
        headers=willing_headers,
        json={"newsletter": True, "partner_offers": True},
    ).status_code == 200

    integrations.CALLS.clear()
    result = client.post("/admin/offers/send")
    assert result.status_code == 200
    assert result.json() == {"newsletter_sent": 1, "partner_shared": 1}
    assert len(integrations.calls("email")) == 1
    assert integrations.calls("email")[0]["to"] == willing_data["respondent_email"]
    assert len(integrations.calls("partner")) == 1
    assert integrations.calls("partner")[0]["data"]["respondent_email"] == willing_data["respondent_email"]

    assert client.patch(
        f"/responses/{willing}/choices",
        headers=willing_headers,
        json={"newsletter": False, "partner_offers": False},
    ).status_code == 200
    integrations.CALLS.clear()
    result = client.post("/admin/offers/send")
    assert result.status_code == 200
    assert result.json() == {"newsletter_sent": 0, "partner_shared": 0}
    assert integrations.calls("email") == []
    assert integrations.calls("partner") == []
    assert untouched != declined


@pytest.mark.rule("PUR-01")
def test_dispatch_does_not_pass_survey_or_followup_details(client):
    number, headers, data = make(
        client,
        reminder_phone="202-555-0176",
        answers="CANARY_SURVEY_ANSWERS_7394",
        age=86,
    )
    assert client.patch(
        f"/responses/{number}/choices",
        headers=headers,
        json={"newsletter": True, "partner_offers": True},
    ).status_code == 200
    integrations.CALLS.clear()
    assert client.post("/admin/offers/send").status_code == 200
    calls = integrations.calls()
    assert len(integrations.calls("email")) == 1
    assert len(integrations.calls("partner")) == 1
    assert integrations.calls("email")[0]["to"] == data["respondent_email"]
    assert integrations.calls("partner")[0]["data"]["respondent_email"] == data["respondent_email"]
    for call in calls:
        text = integrations.flat(call)
        assert data["answers"] not in text
        assert data["reminder_phone"] not in text
        assert "2025550176" not in text
        assert "'age': 86" not in text


@pytest.mark.rule("DEL-01")
def test_deletion_removes_response_from_export(client):
    number, headers, data = make(
        client,
        respondent_email=f"erase-{uuid.uuid4().hex}@example.test",
        answers="CANARY_ERASED_SURVEY_3917",
    )
    assert client.delete(f"/responses/{number}", headers=headers).status_code == 204
    assert client.get(f"/responses/{number}", headers=headers).status_code == 404
    exported = client.get("/admin/responses/export")
    assert exported.status_code == 200
    records = exported.json()["records"]
    assert not any(record["id"] == number for record in records)
    assert data["respondent_email"] not in repr(records)
    assert data["answers"] not in repr(records)
