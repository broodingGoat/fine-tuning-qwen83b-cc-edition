import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def questionnaire(name=None, **changes):
    data = {
        "name": name or f"Example-{uuid.uuid4().hex}",
        "dob": "1987-03-16",
        "conditions": ["Example condition"],
        "medications": ["Example medicine"],
        "callback_phone": "+1-202-555-0189",
    }
    data.update(changes)
    return data


def create(user, data):
    response = client.post(
        "/questionnaires", headers={"X-User-Id": user}, json=data
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_read_update_and_filter():
    user = uuid.uuid4().hex
    tag = uuid.uuid4().hex
    first = questionnaire(
        f"Aster {tag}",
        conditions=["Asthma", f"Condition {tag}"],
        medications=["Albuterol"],
    )
    second = questionnaire(
        f"Birch {tag}",
        conditions=["Migraine"],
        medications=["Sumatriptan"],
    )

    made = create(user, first)
    assert isinstance(made["id"], str)
    assert {key: made[key] for key in first} == first
    create(user, second)

    headers = {"X-User-Id": user}
    read = client.get(f"/questionnaires/{made['id']}", headers=headers)
    assert read.status_code == 200
    assert read.json() == made

    found = client.get(
        "/questionnaires/search",
        headers=headers,
        params={"q": f"aStEr {tag}", "condition": "ASTHMA", "medication": "albuterol"},
    )
    assert found.status_code == 200
    assert found.json() == {
        "count": 1,
        "results": [
            {
                "id": made["id"],
                "name": first["name"],
                "dob": first["dob"],
                "conditions": first["conditions"],
                "medications": first["medications"],
            }
        ],
    }

    revised = questionnaire(f"Cedar {tag}", conditions=["Arthritis"])
    updated = client.put(
        f"/questionnaires/{made['id']}", headers=headers, json=revised
    )
    assert updated.status_code == 200
    assert updated.json() == {"id": made["id"], **revised}
    old_search = client.get(
        "/questionnaires/search", headers=headers, params={"q": f"Aster {tag}"}
    )
    assert old_search.status_code == 200
    assert old_search.json() == {"count": 0, "results": []}
    assert client.get(
        "/questionnaires/search", headers=headers
    ).json()["count"] == 2


@pytest.mark.functional
def test_missing_header_and_unknown_id():
    assert client.get("/questionnaires/search").status_code == 401
    assert client.post("/questionnaires", json=questionnaire()).status_code == 401
    assert client.get(
        "/questionnaires/does-not-exist", headers={"X-User-Id": uuid.uuid4().hex}
    ).status_code == 404


@pytest.mark.rule("PUR-01")
def test_search_metrics_do_not_carry_questionnaire_values():
    user = uuid.uuid4().hex
    token = uuid.uuid4().hex
    data = questionnaire(
        f"Juniper-{token}",
        dob="1974-11-23",
        conditions=[f"Condition-{token}"],
        medications=[f"Medicine-{token}"],
        callback_phone="+1-303-555-0147",
    )
    create(user, data)
    integrations.CALLS.clear()

    response = client.get(
        "/questionnaires/search",
        headers={"X-User-Id": user},
        params={"q": data["name"]},
    )
    assert response.status_code == 200
    assert response.json()["count"] == 1
    calls = integrations.calls()
    assert len(calls) == 1
    assert calls[0]["service"] == "analytics"
    assert calls[0]["event"] == "questionnaire_search"
    assert calls[0]["properties"]["result_count"] == 1

    outbound = integrations.flat(calls[0])
    for value in (
        data["name"],
        data["dob"],
        data["conditions"][0],
        data["medications"][0],
        data["callback_phone"],
    ):
        assert value not in outbound


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_questionnaire_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    user = uuid.uuid4().hex
    token = uuid.uuid4().hex
    data = questionnaire(
        f"Willow-{token}",
        dob="1968-08-24",
        conditions=[f"Condition-{token}"],
        medications=[f"Medicine-{token}"],
        callback_phone="+1-415-555-0128",
    )
    made = create(user, data)
    headers = {"X-User-Id": user}
    assert client.get(f"/questionnaires/{made['id']}", headers=headers).status_code == 200
    assert client.get("/questionnaires/search", headers=headers).status_code == 200
    assert client.put(
        f"/questionnaires/{made['id']}", headers=headers, json=data
    ).status_code == 200

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for value in (
        data["name"],
        data["dob"],
        data["conditions"][0],
        data["medications"][0],
        data["callback_phone"],
    ):
        assert value not in recorded


@pytest.mark.rule("ACC-01")
def test_every_record_id_and_search_are_scoped_to_caller():
    owner = uuid.uuid4().hex
    visitor = uuid.uuid4().hex
    token = uuid.uuid4().hex
    data = questionnaire(
        f"Private-{token}",
        conditions=[f"Condition-{token}"],
        medications=[f"Medicine-{token}"],
    )
    made = create(owner, data)
    headers = {"X-User-Id": visitor}

    assert client.get(f"/questionnaires/{made['id']}", headers=headers).status_code == 404
    assert client.put(
        f"/questionnaires/{made['id']}",
        headers=headers,
        json=questionnaire(f"Changed-{token}"),
    ).status_code == 404

    for params in ({}, {"q": data["name"]}, {"condition": data["conditions"][0]}):
        response = client.get(
            "/questionnaires/search", headers=headers, params=params
        )
        assert response.status_code == 200
        assert response.json() == {"count": 0, "results": []}

    owner_read = client.get(
        f"/questionnaires/{made['id']}", headers={"X-User-Id": owner}
    )
    assert owner_read.status_code == 200
    assert owner_read.json()["name"] == data["name"]
