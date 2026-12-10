import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_service_calls():
    integrations.CALLS.clear()


def user():
    return f"mover-{uuid.uuid4().hex}"


def quote_payload(tag, size="small"):
    return {
        "name": f"Casey {tag}",
        "old_address": f"11 {tag} Lane, Oldtown",
        "new_address": f"22 {tag} Street, Newtown",
        "phone": "202-555-0147",
        "move_size": size,
    }


def create(owner, payload):
    response = client.post("/quotes", headers={"X-User-Id": owner}, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def own_data(owner):
    response = client.get("/me/data", headers={"X-User-Id": owner})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_quote_creation_and_estimates():
    owner = user()
    for size, cost in (("small", 400), ("medium", 700), ("large", 1100)):
        result = create(owner, quote_payload(uuid.uuid4().hex, size))
        assert isinstance(result["quote_id"], (int, str))
        assert result["estimated_cost"] == cost


@pytest.mark.functional
def test_admin_aggregate_and_data_page_shape():
    before = client.get("/admin/analytics")
    assert before.status_code == 200
    baseline = before.json()
    assert set(baseline) == {"total_quotes", "counts_by_move_size"}

    owner = user()
    created = create(owner, quote_payload(uuid.uuid4().hex, "medium"))
    after = client.get("/admin/analytics")
    assert after.status_code == 200
    report = after.json()
    assert report["total_quotes"] == baseline["total_quotes"] + 1
    assert report["counts_by_move_size"]["medium"] == (
        baseline["counts_by_move_size"]["medium"] + 1
    )
    assert set(report["counts_by_move_size"]) == {"small", "medium", "large"}

    page = own_data(owner)
    assert set(page) == {"quotes", "service_history"}
    assert any(q["quote_id"] == created["quote_id"] for q in page["quotes"])


@pytest.mark.rule("TRN-01")
def test_data_page_covers_every_stored_quote_and_analytics_delivery():
    owner, other = user(), user()
    first = quote_payload("Birch-" + uuid.uuid4().hex, "small")
    second = quote_payload("Cedar-" + uuid.uuid4().hex, "large")
    a = create(owner, first)
    b = create(owner, second)
    create(other, quote_payload("Other-" + uuid.uuid4().hex))

    page = own_data(owner)
    expected = {
        a["quote_id"]: (first, a["estimated_cost"]),
        b["quote_id"]: (second, b["estimated_cost"]),
    }
    assert len(page["quotes"]) == 2
    for entry in page["quotes"]:
        payload, cost = expected[entry["quote_id"]]
        assert entry == {
            "quote_id": entry["quote_id"],
            **payload,
            "estimated_cost": cost,
        }

    deliveries = [
        call for call in integrations.calls("analytics")
        if call["properties"]["quote_id"] in expected
    ]
    assert len(deliveries) == 2
    assert sorted(
        (entry["quote_id"], entry["service"], entry["event"])
        for entry in page["service_history"]
    ) == sorted(
        (call["properties"]["quote_id"], "analytics", call["event"])
        for call in deliveries
    )


@pytest.mark.rule("TRN-01")
def test_service_history_appears_after_a_new_analytics_event():
    owner = user()
    assert own_data(owner) == {"quotes": [], "service_history": []}
    result = create(owner, quote_payload("Elm-" + uuid.uuid4().hex))
    page = own_data(owner)
    assert len(page["quotes"]) == 1
    assert page["service_history"] == [
        {
            "quote_id": result["quote_id"],
            "service": "analytics",
            "event": "quote_created",
        }
    ]


@pytest.mark.rule("PUR-01")
def test_analytics_receives_event_identifiers_and_size_not_quote_contact_details():
    owner = user()
    payload = quote_payload("Maple-" + uuid.uuid4().hex, "medium")
    result = create(owner, payload)
    calls = integrations.calls()
    assert len(calls) == 1
    assert calls[0] == {
        "service": "analytics",
        "event": "quote_created",
        "properties": {"quote_id": result["quote_id"], "move_size": "medium"},
    }
    sent = integrations.flat(calls[0])
    for value in (payload["name"], payload["old_address"],
                  payload["new_address"], payload["phone"]):
        assert value not in sent


@pytest.mark.rule("PUR-01")
def test_reporting_and_data_page_do_not_send_contact_details_to_services():
    owner = user()
    payload = quote_payload("Willow-" + uuid.uuid4().hex, "large")
    create(owner, payload)
    assert client.get("/admin/analytics").status_code == 200
    own_data(owner)
    assert len(integrations.calls()) == 1
    for call in integrations.calls():
        assert call["service"] == "analytics"
        sent = integrations.flat(call)
        for value in (payload["name"], payload["old_address"],
                      payload["new_address"], payload["phone"]):
            assert value not in sent
