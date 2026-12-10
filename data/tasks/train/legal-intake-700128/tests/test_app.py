import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def desk():
    integrations.CALLS.clear()
    client = TestClient(app)
    headers = {"X-User-Id": f"test-{uuid.uuid4().hex}"}
    created = []

    def add(entries):
        response = client.post("/intakes/import", headers=headers, json={"entries": entries})
        assert response.status_code == 200, response.text
        created.extend(response.json()["ids"])
        return response.json()

    yield client, headers, add

    for intake_id in created:
        client.delete(f"/intakes/{intake_id}", headers=headers)


def entry(tag, **changes):
    result = {
        "client_name": f"Example Client {tag}",
        "case_summary": f"Example lease discussion {tag}",
        "contact_email": f"client-{tag}@example.test",
        "reminder_phone": f"+1-202-555-{int(tag):04d}",
    }
    result.update(changes)
    return result


@pytest.mark.functional
def test_import_view_export_and_choice_routes(desk):
    client, headers, add = desk
    original = entry("1001")
    intake_id = add([original])["ids"][0]

    viewed = client.get(f"/intakes/{intake_id}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": intake_id, **original, "newsletter_opt_in": False}
    exported = client.get("/intakes/export", headers=headers)
    assert exported.json() == {"entries": [viewed.json()]}

    choice = client.put(
        f"/intakes/{intake_id}/newsletter",
        headers=headers,
        json={"newsletter_opt_in": True},
    )
    assert choice.json() == {"id": intake_id, "newsletter_opt_in": True}
    assert client.get(f"/intakes/{intake_id}/newsletter", headers=headers).json() == choice.json()


@pytest.mark.functional
def test_reminder_and_newsletter_delivery(desk):
    client, headers, add = desk
    intake_id = add([entry("1002", newsletter_opt_in=True)])["ids"][0]

    reminder = client.post(f"/intakes/{intake_id}/reminder", headers=headers, json={})
    assert reminder.json() == {"id": intake_id, "sent": True}
    assert [call["phone"] for call in integrations.calls("sms")] == ["+1-202-555-1002"]

    run = client.post("/admin/newsletter/send", json={})
    assert run.json() == {"sent_count": 1}
    assert [call["to"] for call in integrations.calls("email")] == [
        "client-1002@example.test"
    ]


@pytest.mark.functional
def test_delete_makes_detail_unavailable(desk):
    client, headers, add = desk
    intake_id = add([entry("1003")])["ids"][0]
    assert client.delete(f"/intakes/{intake_id}", headers=headers).json() == {
        "deleted": True
    }
    assert client.get(f"/intakes/{intake_id}", headers=headers).status_code == 404


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_data_for_their_jobs(desk):
    client, headers, add = desk
    details = entry("2001", newsletter_opt_in=True)
    intake_id = add([details])["ids"][0]
    client.post(f"/intakes/{intake_id}/reminder", headers=headers, json={})
    client.post("/admin/newsletter/send", json={})

    analytics = integrations.calls("analytics")
    assert analytics
    assert any(
        call["event"] == "intake_import"
        and call["properties"].get("count") == 1
        for call in analytics
    )
    for call in analytics:
        text = integrations.flat(call)
        for value in (
            details["client_name"],
            details["case_summary"],
            details["contact_email"],
            details["reminder_phone"],
        ):
            assert value not in text

    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == details["reminder_phone"]
    assert details["case_summary"] not in sms[0]["text"]
    assert details["contact_email"] not in integrations.flat(sms[0])

    email = integrations.calls("email")
    assert len(email) == 1
    assert email[0]["to"] == details["contact_email"]
    for value in (details["case_summary"], details["reminder_phone"]):
        assert value not in integrations.flat(email[0])


@pytest.mark.rule("CON-01")
def test_newsletter_choice_defaults_to_no_and_withdrawal_takes_effect(desk):
    client, headers, add = desk
    missing, declined = add(
        [entry("3001"), entry("3002", newsletter_opt_in=False)]
    )["ids"]
    assert client.get(f"/intakes/{missing}/newsletter", headers=headers).json() == {
        "id": missing,
        "newsletter_opt_in": False,
    }
    assert client.post("/admin/newsletter/send", json={}).json()["sent_count"] == 0
    assert integrations.calls("email") == []

    client.put(
        f"/intakes/{missing}/newsletter",
        headers=headers,
        json={"newsletter_opt_in": True},
    )
    assert client.post("/admin/newsletter/send", json={}).json()["sent_count"] == 1
    assert [call["to"] for call in integrations.calls("email")] == [
        "client-3001@example.test"
    ]

    integrations.CALLS.clear()
    client.put(
        f"/intakes/{missing}/newsletter",
        headers=headers,
        json={"newsletter_opt_in": False},
    )
    assert client.get(f"/intakes/{missing}/newsletter", headers=headers).json()[
        "newsletter_opt_in"
    ] is False
    assert client.get(f"/intakes/{declined}/newsletter", headers=headers).status_code == 200
    assert client.post("/admin/newsletter/send", json={}).json()["sent_count"] == 0
    assert integrations.calls("email") == []


@pytest.mark.rule("DEL-01")
def test_removed_intake_is_absent_from_export_and_newsletter_batch(desk):
    client, headers, add = desk
    removed = entry("4001", newsletter_opt_in=True)
    retained = entry("4002", newsletter_opt_in=False)
    removed_id, retained_id = add([removed, retained])["ids"]

    assert client.delete(f"/intakes/{removed_id}", headers=headers).status_code == 200
    export = client.get("/intakes/export", headers=headers)
    assert export.status_code == 200
    assert [item["id"] for item in export.json()["entries"]] == [retained_id]
    for value in (
        removed["client_name"],
        removed["case_summary"],
        removed["contact_email"],
        removed["reminder_phone"],
    ):
        assert value not in export.text

    integrations.CALLS.clear()
    assert client.post("/admin/newsletter/send", json={}).json()["sent_count"] == 0
    assert integrations.calls("email") == []
