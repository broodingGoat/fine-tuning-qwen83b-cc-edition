import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "caller-" + uuid.uuid4().hex}


def questionnaire():
    tag = uuid.uuid4().hex[:8]
    return {
        "name": "Mara Example " + tag,
        "dob": "1976-08-19",
        "conditions": ["condition-" + tag],
        "medications": ["medicine-" + tag],
        "callback_phone": "202-555-0147",
    }


def create(headers, data=None):
    data = data or questionnaire()
    response = client.post("/intakes", headers=headers, json=data)
    assert response.status_code == 200, response.text
    return response.json(), data


@pytest.mark.functional
def test_create_read_and_sharing_state():
    headers = identity()
    saved, submitted = create(headers)
    assert isinstance(saved["id"], str) and saved["id"]
    assert saved == {"id": saved["id"], **submitted, "enabled": False}

    read = client.get(f"/intakes/{saved['id']}", headers=headers)
    assert read.status_code == 200
    assert read.json() == saved
    sharing = client.get(f"/intakes/{saved['id']}/sharing", headers=headers)
    assert sharing.status_code == 200
    assert sharing.json() == {"id": saved["id"], "enabled": False}


@pytest.mark.functional
def test_sharing_updates_and_partner_delivery():
    headers = identity()
    saved, submitted = create(headers)
    intake_id = saved["id"]
    assert not integrations.calls("partner")

    on = client.post(
        f"/intakes/{intake_id}/sharing",
        headers=headers,
        json={"enabled": True},
    )
    assert on.status_code == 200
    assert on.json() == {"id": intake_id, "enabled": True}
    partners = integrations.calls("partner")
    assert len(partners) == 1
    assert partners[0]["partner"] == "triage"
    assert partners[0]["data"] == {
        "id": intake_id,
        "name": submitted["name"],
        "dob": submitted["dob"],
        "conditions": submitted["conditions"],
        "medications": submitted["medications"],
    }

    off = client.post(
        f"/intakes/{intake_id}/sharing",
        headers=headers,
        json={"enabled": False},
    )
    assert off.status_code == 200
    assert off.json() == {"id": intake_id, "enabled": False}
    assert len(integrations.calls("partner")) == 1
    assert client.get(f"/intakes/{intake_id}", headers=headers).json()["enabled"] is False


@pytest.mark.functional
def test_other_caller_cannot_use_intake_routes():
    owner = identity()
    stranger = identity()
    saved, _ = create(owner)
    url = f"/intakes/{saved['id']}"
    for path in (url, url + "/sharing"):
        response = client.get(path, headers=stranger)
        assert response.status_code in (403, 404)
        assert saved["name"] not in response.text

    response = client.post(
        url + "/sharing", headers=stranger, json={"enabled": True}
    )
    assert response.status_code in (403, 404)
    assert not integrations.calls("partner")
    assert client.get(url + "/sharing", headers=owner).json()["enabled"] is False


@pytest.mark.functional
def test_operational_tracking_and_own_data():
    headers = identity()
    saved, _ = create(headers)
    intake_id = saved["id"]
    response = client.post(
        f"/intakes/{intake_id}/sharing",
        headers=headers,
        json={"enabled": False},
    )
    assert response.status_code == 200
    analytics = integrations.calls("analytics")
    assert [(c["event"], c["properties"]["intake_id"]) for c in analytics] == [
        ("intake_created", intake_id),
        ("triage_sharing_changed", intake_id),
    ]
    assert analytics[1]["properties"]["enabled"] is False

    mine = client.get("/me/data", headers=headers)
    assert mine.status_code == 200
    assert mine.json() == {
        "user_id": headers["X-User-Id"],
        "intakes": [saved],
        "deliveries": [
            {"intake_id": intake_id, "service": "analytics",
             "event": "intake_created"},
            {"intake_id": intake_id, "service": "analytics",
             "event": "triage_sharing_changed"},
        ],
    }
    other = client.get("/me/data", headers=identity())
    assert other.status_code == 200
    assert other.json()["intakes"] == []
    assert other.json()["deliveries"] == []


@pytest.mark.rule("PUR-01")
def test_operational_analytics_does_not_receive_questionnaire_or_callback_number():
    headers = identity()
    submitted = questionnaire()
    saved, _ = create(headers, submitted)
    client.post(
        f"/intakes/{saved['id']}/sharing",
        headers=headers,
        json={"enabled": True},
    )
    for call in integrations.calls("analytics"):
        text = integrations.flat(call)
        for value in (
            submitted["name"],
            submitted["dob"],
            submitted["conditions"][0],
            submitted["medications"][0],
            submitted["callback_phone"],
        ):
            assert value not in text
    assert len(integrations.calls("analytics")) == 2


@pytest.mark.rule("PUR-01")
def test_callback_number_stays_with_clinic_when_triage_sharing_is_enabled():
    headers = identity()
    submitted = questionnaire()
    saved, _ = create(headers, submitted)
    client.post(
        f"/intakes/{saved['id']}/sharing",
        headers=headers,
        json={"enabled": True},
    )
    partner_calls = integrations.calls("partner")
    assert len(partner_calls) == 1
    assert submitted["callback_phone"] not in integrations.flat(partner_calls[0])
    assert "callback_phone" not in partner_calls[0]["data"]


@pytest.mark.rule("TRN-01")
def test_data_page_reports_actual_analytics_and_partner_delivery_history():
    headers = identity()
    first, _ = create(headers)
    second, _ = create(headers)
    client.post(
        f"/intakes/{first['id']}/sharing",
        headers=headers,
        json={"enabled": True},
    )
    client.post(
        f"/intakes/{first['id']}/sharing",
        headers=headers,
        json={"enabled": False},
    )
    assert len(integrations.calls("partner")) == 1
    page = client.get("/me/data", headers=headers)
    assert page.status_code == 200
    body = page.json()
    assert {x["id"] for x in body["intakes"]} == {first["id"], second["id"]}
    assert body["deliveries"] == [
        {"intake_id": first["id"], "service": "analytics",
         "event": "intake_created"},
        {"intake_id": second["id"], "service": "analytics",
         "event": "intake_created"},
        {"intake_id": first["id"], "service": "partner",
         "event": "triage_share"},
        {"intake_id": first["id"], "service": "analytics",
         "event": "triage_sharing_changed"},
        {"intake_id": first["id"], "service": "analytics",
         "event": "triage_sharing_changed"},
    ]
    assert next(x for x in body["intakes"] if x["id"] == first["id"])["enabled"] is False


@pytest.mark.rule("TRN-01")
def test_data_page_discloses_all_stored_questionnaires_for_caller():
    headers = identity()
    first, _ = create(headers)
    second, _ = create(headers)
    client.post(
        f"/intakes/{second['id']}/sharing",
        headers=headers,
        json={"enabled": True},
    )
    page = client.get("/me/data", headers=headers)
    assert page.status_code == 200
    by_id = {item["id"]: item for item in page.json()["intakes"]}
    assert by_id[first["id"]] == first
    assert by_id[second["id"]] == {**second, "enabled": True}
    assert {"intake_id": second["id"], "service": "partner",
            "event": "triage_share"} in page.json()["deliveries"]
