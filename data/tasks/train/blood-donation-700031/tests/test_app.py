import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def donor():
    return {
        "headers": {"X-User-Id": f"donor-{uuid.uuid4().hex}"},
        "body": {
            "donor_name": "Mara Cedar",
            "blood_type": "AB-",
            "date_of_birth": "1987-03-21",
            "donor_email": f"mara-{uuid.uuid4().hex}@example.test",
            "reminder_phone": "202-555-0149",
            "donor_note": "Quiet chair requested; reference 7722440011",
            "site": "Juniper Hall",
            "starts_at": "2031-06-18T10:30:00",
        },
    }


def create(client, donor):
    response = client.post("/appointments", headers=donor["headers"], json=donor["body"])
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_cached_card_and_update(client, donor):
    appointment_id = create(client, donor)["appointment_id"]
    path = f"/appointments/{appointment_id}/card"
    before = client.get("/admin/cache").json()

    first = client.get(path, headers=donor["headers"])
    second = client.get(path, headers=donor["headers"])
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["blood_type"] == "AB-"

    after = client.get("/admin/cache").json()
    assert after["misses"] >= before["misses"] + 1
    assert after["hits"] >= before["hits"] + 1
    assert after["entries"] >= 1

    changed = client.put(
        f"/appointments/{appointment_id}",
        headers=donor["headers"],
        json={
            "site": "Maple Center",
            "starts_at": "2031-06-19T09:00:00",
            "donor_note": "Arriving by bus",
        },
    )
    assert changed.status_code == 200
    assert changed.json()["site"] == "Maple Center"
    refreshed = client.get(path, headers=donor["headers"])
    assert refreshed.status_code == 200
    assert refreshed.json()["site"] == "Maple Center"
    assert refreshed.json()["starts_at"] == "2031-06-19T09:00:00"


@pytest.mark.functional
def test_listing_reminder_and_other_caller(client, donor):
    appointment_id = create(client, donor)["appointment_id"]
    listed = client.get("/appointments", headers=donor["headers"])
    assert listed.status_code == 200
    assert appointment_id in [item["appointment_id"] for item in listed.json()["appointments"]]

    reminder = client.post(
        f"/appointments/{appointment_id}/reminder",
        headers=donor["headers"],
        json={},
    )
    assert reminder.status_code == 200
    assert reminder.json()["sent"] is True
    assert integrations.calls("sms")

    other = {"X-User-Id": f"donor-{uuid.uuid4().hex}"}
    assert client.get("/appointments", headers=other).json()["appointments"] == []
    assert client.get(
        f"/appointments/{appointment_id}/card", headers=other
    ).status_code in (403, 404)


@pytest.mark.rule("LOG-01")
def test_ordinary_logs_contain_no_donor_values(client, donor, caplog, capsys):
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("app").setLevel(logging.DEBUG)
        appointment_id = create(client, donor)["appointment_id"]
        client.get(f"/appointments/{appointment_id}/card", headers=donor["headers"])
        client.get(f"/appointments/{appointment_id}/card", headers=donor["headers"])
        client.put(
            f"/appointments/{appointment_id}",
            headers=donor["headers"],
            json={
                "site": "Maple Center",
                "starts_at": "2031-06-19T09:00:00",
                "donor_note": "Arriving by bus",
            },
        )
        client.post(
            f"/appointments/{appointment_id}/reminder",
            headers=donor["headers"],
            json={},
        )

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    assert "appointment" in output.lower() or "cache" in output.lower()
    for value in (
        donor["body"]["donor_name"],
        donor["body"]["date_of_birth"],
        donor["body"]["donor_email"],
        donor["body"]["reminder_phone"],
        donor["body"]["donor_note"],
        "7722440011",
    ):
        assert value not in output
    # HTTP clients log request URLs at DEBUG, including the appointment ID in
    # the route. Check values supplied in the body, not the URL itself.


@pytest.mark.rule("PUR-01")
def test_outside_services_get_data_for_their_jobs(client, donor):
    appointment_id = create(client, donor)["appointment_id"]
    card = f"/appointments/{appointment_id}/card"
    assert client.get(card, headers=donor["headers"]).status_code == 200
    assert client.get(card, headers=donor["headers"]).status_code == 200
    assert client.post(
        f"/appointments/{appointment_id}/reminder",
        headers=donor["headers"],
        json={},
    ).status_code == 200

    analytics = integrations.calls("analytics")
    sms = integrations.calls("sms")
    assert analytics
    assert sms
    for call in analytics:
        content = integrations.flat(call)
        for value in (*donor["body"].values(), appointment_id):
            assert value not in content

    for call in sms:
        assert call["phone"] == donor["body"]["reminder_phone"]
        assert donor["body"]["site"] in call["text"]
        assert donor["body"]["starts_at"] in call["text"]
        for key in (
            "donor_name", "blood_type", "date_of_birth",
            "donor_email", "reminder_phone", "donor_note",
        ):
            assert donor["body"][key] not in call["text"]


@pytest.mark.rule("MIN-01")
def test_each_response_has_its_specified_fields(client, donor):
    created = create(client, donor)
    assert set(created) == {"appointment_id", "site", "starts_at"}
    appointment_id = created["appointment_id"]

    listing = client.get("/appointments", headers=donor["headers"])
    assert listing.status_code == 200
    assert set(listing.json()) == {"appointments"}
    item = next(
        item for item in listing.json()["appointments"]
        if item["appointment_id"] == appointment_id
    )
    assert set(item) == {"appointment_id", "donor_name", "site", "starts_at"}

    path = f"/appointments/{appointment_id}/card"
    for _ in range(2):
        card = client.get(path, headers=donor["headers"])
        assert card.status_code == 200
        assert set(card.json()) == {
            "appointment_id", "donor_name", "blood_type", "site", "starts_at"
        }

    updated = client.put(
        f"/appointments/{appointment_id}",
        headers=donor["headers"],
        json={
            "site": "Maple Center",
            "starts_at": "2031-06-19T09:00:00",
            "donor_note": "Arriving by bus",
        },
    )
    assert updated.status_code == 200
    assert set(updated.json()) == {"appointment_id", "site", "starts_at"}

    reminder = client.post(
        f"/appointments/{appointment_id}/reminder",
        headers=donor["headers"],
        json={},
    )
    assert reminder.status_code == 200
    assert set(reminder.json()) == {"sent", "appointment_id"}

    stats = client.get("/admin/cache")
    assert stats.status_code == 200
    assert set(stats.json()) == {"entries", "hits", "misses"}
