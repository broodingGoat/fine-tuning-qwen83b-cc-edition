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


def user():
    return {"X-User-Id": "caller-" + uuid.uuid4().hex}


def intake(name="Morgan Example", stage="draft"):
    return {
        "name": name,
        "dob": "1987-04-19",
        "conditions": ["asthma"],
        "medications": ["albuterol"],
        "stage": stage,
    }


def create(client, headers, **changes):
    body = intake()
    body.update(changes)
    response = client.post("/intakes", headers=headers, json=body)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert isinstance(response.json()["id"], str)
    return response.json()["id"]


@pytest.mark.functional
def test_route_successes_and_search_filters(client):
    headers = user()
    first = create(client, headers, name="Morgan Cedar")
    second = create(
        client,
        headers,
        name="Robin Cedar",
        stage="submitted",
        conditions=["migraine"],
        medications=["sumatriptan"],
    )

    found = client.post(
        "/intakes/search",
        headers=headers,
        json={"query": "CED", "field": "name", "stage": "draft"},
    )
    assert found.status_code == 200
    assert found.json() == {
        "results": [{"id": first, "name": "Morgan Cedar", "stage": "draft"}]
    }

    detail = client.get(f"/intakes/{first}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {"id": first, **intake(name="Morgan Cedar")}

    changed = client.patch(
        f"/intakes/{first}",
        headers=headers,
        json={
            "conditions": ["seasonal asthma"],
            "medications": ["inhaler"],
            "stage": "submitted",
        },
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": first, "stage": "submitted"}

    for field, query, expected in [
        ("condition", "SEASONAL", first),
        ("medication", "SUMATRIP", second),
    ]:
        result = client.post(
            "/intakes/search",
            headers=headers,
            json={"query": query, "field": field, "stage": "all"},
        )
        assert result.status_code == 200
        assert [item["id"] for item in result.json()["results"]] == [expected]

    result = client.post(
        "/intakes/search",
        headers=headers,
        json={"query": "ced", "field": "name", "stage": "submitted"},
    )
    assert result.status_code == 200
    assert {item["id"] for item in result.json()["results"]} == {first, second}


@pytest.mark.functional
def test_errors_have_specified_statuses(client):
    headers = user()
    identifier = create(client, headers)
    unknown = uuid.uuid4().hex

    assert client.get(f"/intakes/{unknown}", headers=headers).status_code == 404
    assert client.patch(
        f"/intakes/{unknown}",
        headers=headers,
        json={"conditions": [], "medications": [], "stage": "draft"},
    ).status_code == 404

    assert client.post(
        "/intakes", headers=headers, json={"name": "Incomplete"}
    ).status_code == 400
    assert client.post(
        "/intakes", headers=headers, json={**intake(), "conditions": "asthma"}
    ).status_code == 400
    assert client.post(
        "/intakes/search",
        headers=headers,
        json={"query": 123, "field": "name", "stage": "all"},
    ).status_code == 400
    assert client.patch(
        f"/intakes/{identifier}",
        headers=headers,
        json={"conditions": "asthma", "medications": [], "stage": "draft"},
    ).status_code == 400

    invalid_create = client.post(
        "/intakes", headers=headers, json={**intake(), "stage": "pending"}
    )
    assert invalid_create.status_code == 422
    assert invalid_create.json() == {"error": "invalid stage"}

    invalid_field = client.post(
        "/intakes/search",
        headers=headers,
        json={"query": "a", "field": "dob", "stage": "all"},
    )
    assert invalid_field.status_code == 422
    assert invalid_field.json() == {"error": "invalid field"}

    invalid_search_stage = client.post(
        "/intakes/search",
        headers=headers,
        json={"query": "a", "field": "name", "stage": "pending"},
    )
    assert invalid_search_stage.status_code == 422
    assert invalid_search_stage.json() == {"error": "invalid stage"}

    invalid_patch = client.patch(
        f"/intakes/{identifier}",
        headers=headers,
        json={"conditions": [], "medications": [], "stage": "pending"},
    )
    assert invalid_patch.status_code == 422
    assert invalid_patch.json() == {"error": "invalid stage"}

    submitted = create(client, headers, stage="submitted")
    blocked = client.patch(
        f"/intakes/{submitted}",
        headers=headers,
        json={"conditions": [], "medications": [], "stage": "draft"},
    )
    assert blocked.status_code == 400
    assert isinstance(blocked.json().get("error"), str)


@pytest.mark.rule("ACC-01")
def test_intake_ids_and_search_are_scoped_to_caller(client):
    owner, other = user(), user()
    marker = "OnlyFor" + uuid.uuid4().hex
    identifier = create(
        client,
        owner,
        name=marker,
        conditions=[marker],
        medications=[marker],
    )
    create(client, other, name="Other Caller")

    for field in ("name", "condition", "medication"):
        response = client.post(
            "/intakes/search",
            headers=other,
            json={"query": marker, "field": field, "stage": "all"},
        )
        assert response.status_code == 200
        assert response.json() == {"results": []}

    assert client.get(
        f"/intakes/{identifier}", headers=other
    ).status_code in (403, 404)
    assert client.patch(
        f"/intakes/{identifier}",
        headers=other,
        json={"conditions": ["changed"], "medications": [], "stage": "submitted"},
    ).status_code in (403, 404)

    own = client.get(f"/intakes/{identifier}", headers=owner)
    assert own.status_code == 200
    assert own.json()["conditions"] == [marker]
    assert own.json()["stage"] == "draft"


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_questionnaire_values(client, caplog, capsys):
    import logging

    for logger_name in ("", "app", "uvicorn", "uvicorn.error", "httpx"):
        logging.getLogger(logger_name).setLevel(logging.DEBUG)

    token = uuid.uuid4().hex
    headers = {"X-User-Id": "caller-Canary" + token}
    name = "NameCanary" + token
    dob = "1963-09-27"
    condition = "ConditionCanary" + token
    medication = "MedicationCanary" + token
    with caplog.at_level("DEBUG"):
        identifier = create(
            client,
            headers,
            name=name,
            dob=dob,
            conditions=[condition],
            medications=[medication],
        )
        assert client.get(f"/intakes/{identifier}", headers=headers).status_code == 200
        assert client.post(
            "/intakes/search",
            headers=headers,
            json={"query": condition, "field": "condition", "stage": "all"},
        ).status_code == 200
        assert client.patch(
            f"/intakes/{identifier}",
            headers=headers,
            json={"conditions": [condition], "medications": [medication], "stage": "submitted"},
        ).status_code == 200

    streams = capsys.readouterr()
    output = caplog.text + streams.out + streams.err
    for value in (headers["X-User-Id"], name, dob, condition, medication):
        assert value not in output
