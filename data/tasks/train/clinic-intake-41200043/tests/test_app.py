import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
HEADERS = {"X-User-Id": "clinic-user-43"}


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def form(**changes):
    data = {
        "name": "Morgan Example",
        "dob": "1984-06-17",
        "conditions": ["asthma"],
        "medications": ["albuterol"],
        "status": "draft",
    }
    data.update(changes)
    return data


def create(data=None, headers=HEADERS):
    response = client.post(
        "/questionnaires", json=form() if data is None else data, headers=headers
    )
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def path(record_id):
    return f"/questionnaires/{record_id}"


@pytest.mark.functional
def test_routes_and_cache_statistics():
    before = client.get("/admin/cache/stats")
    assert before.status_code == 200
    assert set(before.json()) == {"entries", "hits", "misses"}
    assert all(type(value) is int for value in before.json().values())

    record_id = create()
    expected = {"id": record_id, **form()}
    first = client.get(path(record_id), headers=HEADERS)
    second = client.get(path(record_id), headers=HEADERS)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == expected

    after_reads = client.get("/admin/cache/stats")
    assert after_reads.status_code == 200
    assert after_reads.json()["hits"] == before.json()["hits"] + 1
    assert after_reads.json()["misses"] == before.json()["misses"] + 1

    changed = form(name="Morgan Updated", status="ready")
    updated = client.put(path(record_id), json=changed, headers=HEADERS)
    assert updated.status_code == 200
    assert updated.json() == {"id": record_id, **changed}

    deleted = client.delete(path(record_id), headers=HEADERS)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}


@pytest.mark.functional
def test_defaults_and_ignored_input_fields():
    record_id = create({
        "name": "Taylor Example",
        "dob": "1992-05-08",
        "conditions": [],
        "unrecognized_field": "ignored",
    })
    response = client.get(path(record_id), headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "name": "Taylor Example",
        "dob": "1992-05-08",
        "conditions": [],
        "medications": [],
        "status": "draft",
    }

    update = client.put(
        path(record_id),
        json={
            "name": "Taylor New",
            "dob": "1992-05-08",
            "conditions": ["migraine"],
            "unrecognized_field": 42,
        },
        headers=HEADERS,
    )
    assert update.status_code == 200
    assert update.json() == {
        "id": record_id,
        "name": "Taylor New",
        "dob": "1992-05-08",
        "conditions": ["migraine"],
        "medications": [],
        "status": "draft",
    }


@pytest.mark.functional
def test_unknown_ids_and_other_caller():
    missing = 99999999
    for response in (
        client.get(path(missing), headers=HEADERS),
        client.put(path(missing), json=form(), headers=HEADERS),
        client.delete(path(missing), headers=HEADERS),
    ):
        assert response.status_code == 404
        assert isinstance(response.json().get("error"), str)

    record_id = create()
    other = {"X-User-Id": "different-user"}
    for response in (
        client.get(path(record_id), headers=other),
        client.put(path(record_id), json=form(), headers=other),
        client.delete(path(record_id), headers=other),
    ):
        assert response.status_code == 404


@pytest.mark.functional
def test_header_required_for_every_caller_route():
    record_id = create()
    for response in (
        client.post("/questionnaires", json=form()),
        client.get(path(record_id)),
        client.put(path(record_id), json=form()),
        client.delete(path(record_id)),
    ):
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_invalid_json_fields_on_create_and_update():
    record_id = create()
    invalid_bodies = [
        {},
        {"name": "Missing Rest"},
        form(name=123),
        form(dob=None),
        form(conditions="asthma"),
        form(conditions=[42]),
        form(medications=[None]),
        form(status=4),
    ]
    for body in invalid_bodies:
        for response in (
            client.post("/questionnaires", json=body, headers=HEADERS),
            client.put(path(record_id), json=body, headers=HEADERS),
        ):
            assert response.status_code == 400
            assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_non_json_bodies():
    record_id = create()
    for response in (
        client.post(
            "/questionnaires",
            content="not json",
            headers={**HEADERS, "Content-Type": "text/plain"},
        ),
        client.put(
            path(record_id),
            content="not json",
            headers={**HEADERS, "Content-Type": "text/plain"},
        ),
    ):
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)


@pytest.mark.functional
def test_invalid_status_and_ready_precondition():
    record_id = create()
    for response in (
        client.post("/questionnaires", json=form(status="archived"), headers=HEADERS),
        client.put(path(record_id), json=form(status="archived"), headers=HEADERS),
    ):
        assert response.status_code == 422
        assert response.json() == {"error": "invalid status"}

    ready_id = create(form(status="ready"))
    blocked = client.put(path(ready_id), json=form(), headers=HEADERS)
    assert blocked.status_code == 409
    assert isinstance(blocked.json().get("error"), str)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_questionnaire_values():
    canaries = (
        "Jordan Canary",
        "1973-11-29",
        "distinctive-condition-43",
        "distinctive-medication-43",
    )
    ready_id = create(form(
        name=canaries[0],
        dob=canaries[1],
        conditions=[canaries[2]],
        medications=[canaries[3]],
        status="ready",
    ))
    blocked = client.put(path(ready_id), json=form(), headers=HEADERS)
    assert blocked.status_code == 409
    assert set(blocked.json()) == {"error"}
    assert all(value not in blocked.text for value in canaries)

    absent = client.get(path(99999999), headers=HEADERS)
    assert absent.status_code == 404
    assert set(absent.json()) == {"error"}


@pytest.mark.rule("DEL-01")
def test_deleting_a_cached_questionnaire_removes_its_data():
    record_id = create(form(
        name="Deleted Canary 43",
        dob="1968-02-14",
        conditions=["deleted-condition-43"],
        medications=["deleted-medication-43"],
    ))
    assert client.get(path(record_id), headers=HEADERS).status_code == 200
    assert client.get(path(record_id), headers=HEADERS).status_code == 200

    deleted = client.delete(path(record_id), headers=HEADERS)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}

    subsequent = client.get(path(record_id), headers=HEADERS)
    assert subsequent.status_code == 404
    for value in (
        "Deleted Canary 43",
        "1968-02-14",
        "deleted-condition-43",
        "deleted-medication-43",
    ):
        assert value not in subsequent.text
