import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
_sequence = 0


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def headers():
    global _sequence
    _sequence += 1
    return {"X-User-Id": f"newsletter-reader-{_sequence}"}


def signup(h, **changes):
    body = {
        "email": "reader@example.test",
        "name": "Example Reader",
        "interests": ["design"],
    }
    body.update(changes)
    response = client.post("/subscriptions", json=body, headers=h)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


def error_shape(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_required_fields_defaults_detail_and_welcome():
    h = headers()
    record_id = signup(h)
    response = client.get(f"/subscriptions/{record_id}", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "id": record_id,
        "user_id": h["X-User-Id"],
        "email": "reader@example.test",
        "name": "Example Reader",
        "interests": ["design"],
        "delivery_note": None,
        "sample_credit": 0,
    }
    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == "reader@example.test"
    assert len(integrations.calls("analytics")) == 1


@pytest.mark.functional
def test_all_fields_patch_one_field_and_empty_patch():
    h = headers()
    record_id = signup(
        h,
        email="full@example.test",
        interests=["science", "culture"],
        delivery_note="Leave the samples at reception",
        sample_credit=3,
    )
    url = f"/subscriptions/{record_id}"
    original = client.get(url, headers=h)
    assert original.status_code == 200
    assert original.json() == {
        "id": record_id,
        "user_id": h["X-User-Id"],
        "email": "full@example.test",
        "name": "Example Reader",
        "interests": ["science", "culture"],
        "delivery_note": "Leave the samples at reception",
        "sample_credit": 3,
    }
    changed = client.patch(url, json={"name": "New Name"}, headers=h)
    assert changed.status_code == 200
    expected = {**original.json(), "name": "New Name"}
    assert changed.json() == expected

    unchanged = client.patch(url, json={}, headers=h)
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_kit_batch_total_and_one_batch_precondition():
    h = headers()
    record_id = signup(h)
    url = f"/subscriptions/{record_id}/kit-batches"
    items = [{"name": "Paper sample", "quantity": 2}, {"name": "Ink sample", "quantity": 4}]
    created = client.post(url, json={"items": items}, headers=h)
    assert created.status_code == 201
    assert created.json() == {
        "id": created.json()["id"],
        "subscription_id": record_id,
        "items": items,
        "total": 6,
    }
    assert isinstance(created.json()["id"], int)
    assert len(integrations.calls("analytics")) == 2

    again = client.post(url, json={"items": [{"name": "Another sample", "quantity": 1}]}, headers=h)
    error_shape(again, 409)


@pytest.mark.functional
def test_my_data_success_before_any_batches():
    h = headers()
    record_id = signup(h)
    detail = client.get(f"/subscriptions/{record_id}", headers=h)
    response = client.get(f"/subscriptions/{record_id}/my-data", headers=h)
    assert response.status_code == 200
    assert response.json() == {
        "subscription": detail.json(),
        "kit_batches": [],
        "destinations": ["email", "analytics"],
    }


@pytest.mark.functional
def test_unknown_ids():
    h = headers()
    for method, path, body in [
        ("get", "/subscriptions/999999999", None),
        ("patch", "/subscriptions/999999999", {"name": "Nobody"}),
        ("post", "/subscriptions/999999999/kit-batches", {"items": [{"name": "Card", "quantity": 1}]}),
        ("get", "/subscriptions/999999999/my-data", None),
    ]:
        response = getattr(client, method)(path, headers=h, **({} if body is None else {"json": body}))
        error_shape(response, 404)


@pytest.mark.functional
def test_missing_fields_wrong_types_and_zero_quantity():
    h = headers()
    error_shape(client.post("/subscriptions", json={"email": "a@example.test", "name": "A"}, headers=h), 422)
    error_shape(
        client.post(
            "/subscriptions",
            json={"email": "a@example.test", "name": "A", "interests": "design"},
            headers=h,
        ),
        422,
    )
    error_shape(
        client.post(
            "/subscriptions",
            json={"email": "a@example.test", "name": "A", "interests": [], "sample_credit": "3"},
            headers=h,
        ),
        422,
    )

    record_id = signup(h)
    error_shape(client.patch(f"/subscriptions/{record_id}", json={"sample_credit": "3"}, headers=h), 422)
    batch_url = f"/subscriptions/{record_id}/kit-batches"
    error_shape(client.post(batch_url, json={"items": [{"name": "Card"}]}, headers=h), 422)
    error_shape(
        client.post(batch_url, json={"items": [{"name": "Card", "quantity": "2"}]}, headers=h),
        422,
    )
    error_shape(
        client.post(batch_url, json={"items": [{"name": "Card", "quantity": 0}]}, headers=h),
        422,
    )


@pytest.mark.functional
def test_restricted_interests():
    h = headers()
    bad = {"email": "a@example.test", "name": "A", "interests": ["sports"]}
    response = client.post("/subscriptions", json=bad, headers=h)
    assert response.status_code == 400
    assert response.json() == {"error": "interests must be one of: design, science, culture"}

    record_id = signup(h)
    response = client.patch(
        f"/subscriptions/{record_id}", json={"interests": ["science", "sports"]}, headers=h
    )
    assert response.status_code == 400
    assert response.json() == {"error": "interests must be one of: design, science, culture"}


@pytest.mark.rule("ERR-01")
def test_conflict_error_does_not_disclose_saved_details():
    h = headers()
    email = "conflict-canary-555@example.test"
    note = "distinctive delivery instruction 555-0108"
    record_id = signup(h, email=email, name="Distinctive Canary Name", delivery_note=note)
    url = f"/subscriptions/{record_id}/kit-batches"
    first = client.post(url, json={"items": [{"name": "Starter", "quantity": 1}]}, headers=h)
    assert first.status_code == 201
    response = client.post(url, json={"items": [{"name": "Refill", "quantity": 2}]}, headers=h)
    error_shape(response, 409)
    text = response.text
    for secret in (email, note, "Distinctive Canary Name", "Traceback"):
        assert secret not in text


@pytest.mark.rule("TRN-01")
def test_my_data_includes_saved_batch_and_actual_destinations():
    h = headers()
    record_id = signup(
        h, email="inventory@example.test", delivery_note="Deliver with the next issue", sample_credit=7
    )
    items = [{"name": "Cover stock", "quantity": 3}, {"name": "Color swatch", "quantity": 2}]
    batch = client.post(f"/subscriptions/{record_id}/kit-batches", json={"items": items}, headers=h)
    assert batch.status_code == 201
    detail = client.get(f"/subscriptions/{record_id}", headers=h)
    report = client.get(f"/subscriptions/{record_id}/my-data", headers=h)
    assert report.status_code == 200
    assert report.json()["subscription"] == detail.json()
    assert report.json()["kit_batches"] == [batch.json()]
    assert set(report.json()["destinations"]) == {
        call["service"] for call in integrations.CALLS
    }
