import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def questionnaire():
    tag = uuid.uuid4().hex[:10]
    return {
        "name": f"Mira {tag} Quill",
        "date_of_birth": "1977-04-23",
        "conditions": [f"condition-{tag}-cedar"],
        "medications": [f"medication-{tag}-willow"],
        "callback_email": f"mira.{tag}@example.test",
        "callback_phone": "202-555-0198",
    }


def create(client, data, user=None):
    user = user or f"caller-{uuid.uuid4().hex}"
    response = client.post("/intakes", json=data, headers={"X-User-Id": user})
    assert response.status_code == 200, response.text
    return user, response.json()["intake_id"]


@pytest.mark.functional
def test_create_read_and_list_shares(client):
    data = questionnaire()
    user, intake_id = create(client, data)
    headers = {"X-User-Id": user}

    read = client.get(f"/intakes/{intake_id}", headers=headers)
    assert read.status_code == 200
    assert read.json() == {"intake_id": intake_id, **data}

    listed = client.get(f"/intakes/{intake_id}/shares", headers=headers)
    assert listed.status_code == 200
    assert listed.json() == {"intake_id": intake_id, "partners": []}


@pytest.mark.functional
def test_share_and_event(client):
    user, intake_id = create(client, questionnaire())
    headers = {"X-User-Id": user}
    response = client.post(
        f"/intakes/{intake_id}/shares",
        json={"partner": "Riverside Clinic"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {
        "intake_id": intake_id,
        "partner": "Riverside Clinic",
        "share_count": 1,
    }
    assert client.get(f"/intakes/{intake_id}/shares", headers=headers).json() == {
        "intake_id": intake_id,
        "partners": ["Riverside Clinic"],
    }
    partner_calls = integrations.calls("partner")
    assert len(partner_calls) == 1
    assert partner_calls[0]["partner"] == "Riverside Clinic"
    for field in ("name", "date_of_birth", "conditions", "medications"):
        assert field in partner_calls[0]["data"]
    events = integrations.calls("analytics")
    assert len(events) == 1
    assert events[0]["event"] == "intake_shared"
    assert events[0]["properties"]["intake_id"] == intake_id
    assert events[0]["properties"]["partner"] == "Riverside Clinic"


@pytest.mark.functional
def test_shares_belong_to_the_caller(client):
    user, intake_id = create(client, questionnaire())
    other = {"X-User-Id": f"other-{uuid.uuid4().hex}"}
    for response in (
        client.get(f"/intakes/{intake_id}", headers=other),
        client.get(f"/intakes/{intake_id}/shares", headers=other),
        client.post(
            f"/intakes/{intake_id}/shares",
            json={"partner": "Other Clinic"},
            headers=other,
        ),
    ):
        assert response.status_code in (403, 404)
    assert integrations.CALLS == []
    assert client.get(
        f"/intakes/{intake_id}/shares", headers={"X-User-Id": user}
    ).json()["partners"] == []


@pytest.mark.rule("PUR-01")
def test_each_outside_service_gets_its_own_working_fields(client):
    data = questionnaire()
    user, intake_id = create(client, data)
    response = client.post(
        f"/intakes/{intake_id}/shares",
        json={"partner": "Riverside Clinic"},
        headers={"X-User-Id": user},
    )
    assert response.status_code == 200

    partner_calls = integrations.calls("partner")
    assert len(partner_calls) == 1
    sent = repr(partner_calls[0]["data"])
    assert data["name"] in sent
    for field in ("callback_email", "callback_phone"):
        assert data[field] not in sent
        assert field not in partner_calls[0]["data"]

    analytics_calls = integrations.calls("analytics")
    assert len(analytics_calls) == 1
    analytics = integrations.flat(analytics_calls[0])
    for value in (
        data["name"],
        data["date_of_birth"],
        *data["conditions"],
        *data["medications"],
        data["callback_email"],
        data["callback_phone"],
    ):
        assert value not in analytics


@pytest.mark.rule("LOG-01")
def test_questionnaire_values_stay_out_of_debug_logs(client, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger_name in list(logging.root.manager.loggerDict):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)

    data = questionnaire()
    user, intake_id = create(client, data)
    headers = {"X-User-Id": user}
    assert client.get(f"/intakes/{intake_id}", headers=headers).status_code == 200
    assert client.post(
        f"/intakes/{intake_id}/shares",
        json={"partner": "Riverside Clinic"},
        headers=headers,
    ).status_code == 200
    assert client.get(f"/intakes/{intake_id}/shares", headers=headers).status_code == 200

    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        data["name"],
        data["date_of_birth"],
        *data["conditions"],
        *data["medications"],
        data["callback_email"],
    ):
        assert value not in output
    digits = re.sub(r"\D", "", output)
    assert re.sub(r"\D", "", data["callback_phone"]) not in digits
