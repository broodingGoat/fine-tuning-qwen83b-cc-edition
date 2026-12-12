import json
import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": "renter-" + uuid.uuid4().hex}


def details(tag, visits=3):
    return {
        "name": "Renter " + tag,
        "email": tag + "@example.test",
        "phone": "202-555-0134",
        "income": 749321,
        "prior_addresses": ["17 " + tag + " Lane"],
        "stage": "draft",
        "past_visits": visits,
    }


def error_shape(response, status):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str)
    assert body["detail"]


@pytest.mark.functional
def test_all_routes_and_retained_visit_count():
    before = client.get("/admin/visit-counts")
    assert before.status_code == 200
    baseline = before.json()["total_past_visits"]

    owner, other = identity(), identity()
    first = details("functional-" + uuid.uuid4().hex, 4)
    second = details("other-" + uuid.uuid4().hex, 2)

    created = client.post("/me/profile", headers=owner, json=first)
    assert created.status_code == 200
    assert set(created.json()) == {"id"}
    record_id = created.json()["id"]
    assert isinstance(record_id, int)

    created_other = client.post("/me/profile", headers=other, json=second)
    assert created_other.status_code == 200
    other_id = created_other.json()["id"]

    own = client.get("/me/profile", headers=owner)
    assert own.status_code == 200
    assert own.json() == {"id": record_id, **first}

    mailing = client.get("/admin/mailing-list")
    assert mailing.status_code == 200
    assert {"id": record_id, "name": first["name"], "email": first["email"]} in mailing.json()["entries"]

    search = client.get("/admin/search", params={"q": first["prior_addresses"][0].upper()})
    assert search.status_code == 200
    assert {"id": record_id, "name": first["name"], "prior_addresses": first["prior_addresses"]} in search.json()["hits"]

    exported = client.get("/admin/export")
    assert exported.status_code == 200
    assert own.json() in exported.json()["profiles"]

    counts = client.get("/admin/visit-counts")
    assert counts.status_code == 200
    assert counts.json() == {"total_past_visits": baseline + 6}

    closed = client.post("/me/close-account", headers=owner)
    assert closed.status_code == 204
    assert closed.content == b""
    error_shape(client.get("/me/profile", headers=owner), 404)

    assert client.get("/me/profile", headers=other).json() == {"id": other_id, **second}
    assert client.get("/admin/visit-counts").json() == {"total_past_visits": baseline + 6}


@pytest.mark.functional
def test_input_statuses_and_business_precondition():
    owner = identity()
    error_shape(client.get("/me/profile", headers=owner), 404)
    error_shape(client.post("/me/close-account", headers=owner), 404)
    error_shape(client.post("/me/profile", headers=owner, json={"name": "Incomplete"}), 422)

    payload = details("validation-" + uuid.uuid4().hex)
    bad_type = {**payload, "prior_addresses": "not an array"}
    error_shape(client.post("/me/profile", headers=owner, json=bad_type), 422)
    error_shape(client.post("/me/profile", headers=owner, json={**payload, "stage": "approved"}), 422)
    error_shape(client.post("/me/profile", headers=owner, json={**payload, "past_visits": -1}), 422)

    assert client.post("/me/profile", headers=owner, json=payload).status_code == 200
    error_shape(client.post("/me/profile", headers=owner, json=payload), 409)


@pytest.mark.rule("DEL-01")
def test_closure_across_every_listing_and_reregistration():
    baseline = client.get("/admin/visit-counts").json()["total_past_visits"]
    owner, neighbor = identity(), identity()
    tag = "closure-" + uuid.uuid4().hex
    payload = {
        **details(tag, 7),
        "name": "CanaryName-" + tag,
        "phone": "202-555-0198",
        "income": 867543,
        "prior_addresses": ["89 CanaryAddress-" + tag + " Road"],
    }
    neighbor_payload = details("neighbor-" + uuid.uuid4().hex, 5)
    old_id = client.post("/me/profile", headers=owner, json=payload).json()["id"]
    neighbor_id = client.post("/me/profile", headers=neighbor, json=neighbor_payload).json()["id"]

    def reads():
        return [
            client.get("/admin/mailing-list"),
            client.get("/admin/search", params={"q": ""}),
            client.get("/admin/search", params={"q": tag}),
            client.get("/admin/export"),
            client.get("/admin/visit-counts"),
        ]

    assert client.post("/me/close-account", headers=owner).status_code == 204
    error_shape(client.get("/me/profile", headers=owner), 404)
    assert client.get("/me/profile", headers=neighbor).json() == {
        "id": neighbor_id, **neighbor_payload
    }

    responses = reads()
    assert all(r.status_code == 200 for r in responses)
    visible = json.dumps([r.json() for r in responses])
    for canary in (tag, payload["name"], payload["email"], payload["phone"],
                   payload["prior_addresses"][0], str(payload["income"])):
        assert canary not in visible
    assert responses[-1].json() == {"total_past_visits": baseline + 12}

    recreated = client.post("/me/profile", headers=owner, json=payload)
    assert recreated.status_code == 200
    new_id = recreated.json()["id"]
    assert new_id != old_id
    assert client.get("/me/profile", headers=owner).json() == {"id": new_id, **payload}

    mailing, all_hits, matching_hits, exported, counts = [r.json() for r in reads()]
    assert [e["id"] for e in mailing["entries"]].count(new_id) == 1
    assert [h["id"] for h in all_hits["hits"]].count(new_id) == 1
    assert [h["id"] for h in matching_hits["hits"]] == [new_id]
    assert [p["id"] for p in exported["profiles"]].count(new_id) == 1
    for rows in (mailing["entries"], all_hits["hits"], matching_hits["hits"], exported["profiles"]):
        assert old_id not in [row["id"] for row in rows]
    assert counts == {"total_past_visits": baseline + 19}
    assert neighbor_id in [p["id"] for p in exported["profiles"]]


@pytest.mark.rule("ERR-01")
def test_error_messages_do_not_echo_values_or_internals():
    marker = uuid.uuid4().hex
    owner = {"X-User-Id": "unknown-" + marker + "@example.test"}
    payload = details("errors-" + marker)
    errors = [
        client.get("/me/profile", headers=owner),
        client.post("/me/close-account", headers=owner),
        client.post("/me/profile", headers=identity(),
                    json={**payload, "stage": "CanaryStage-" + marker}),
        client.post("/me/profile", headers=identity(),
                    json={**payload, "name": ["CanaryName-" + marker]}),
    ]
    assert [r.status_code for r in errors] == [404, 404, 422, 422]

    assert client.post("/me/profile", headers=owner, json=payload).status_code == 200
    errors.append(client.post("/me/profile", headers=owner, json=payload))
    assert errors[-1].status_code == 409

    for response in errors:
        error_shape(response, response.status_code)
        message = response.json()["detail"]
        assert len(message) < 100
        for value in (marker, payload["email"], payload["phone"],
                      payload["prior_addresses"][0], "CanaryStage-", "CanaryName-"):
            assert value not in message
        assert "Traceback" not in message
        assert "Exception" not in message
