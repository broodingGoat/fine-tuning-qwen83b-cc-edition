import logging

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def user(value="newsletter-reader"):
    return {"X-User-Id": value}


def signup(**changes):
    body = {
        "email": "reader@example.test",
        "name": "Example Reader",
        "interests": ["science"],
    }
    body.update(changes)
    return client.post("/subscriptions", headers=user(), json=body)


def error_shape(response):
    assert set(response.json()) == {"error"}
    assert isinstance(response.json()["error"], str)
    assert response.json()["error"]


@pytest.mark.functional
def test_defaults_and_detail():
    created = signup()
    assert created.status_code == 200
    sid = created.json()["id"]
    response = client.get(f"/subscriptions/{sid}", headers=user())
    assert response.status_code == 200
    assert response.json() == {
        "id": sid,
        "email": "reader@example.test",
        "name": "Example Reader",
        "interests": ["science"],
        "signup_source": None,
        "sample_credits": 0,
    }


@pytest.mark.functional
def test_all_fields_patch_and_empty_patch():
    created = signup(
        email="another@example.test",
        interests=["design", "cooking"],
        signup_source="winter issue",
        sample_credits=6,
    )
    assert created.status_code == 200
    sid = created.json()["id"]
    before = client.get(f"/subscriptions/{sid}", headers=user())
    assert before.status_code == 200
    assert before.json()["signup_source"] == "winter issue"
    assert before.json()["sample_credits"] == 6

    changed = client.patch(
        f"/subscriptions/{sid}", headers=user(), json={"name": "New Name"}
    )
    assert changed.status_code == 200
    expected = dict(before.json(), name="New Name")
    assert changed.json() == expected

    unchanged = client.patch(f"/subscriptions/{sid}", headers=user(), json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_summary_and_batch():
    created = signup(
        email="kits@example.test", sample_credits=7, interests=["cooking"]
    )
    assert created.status_code == 200
    sid = created.json()["id"]

    summary = client.get(f"/subscriptions/{sid}/summary", headers=user())
    assert summary.status_code == 200
    assert summary.json()["id"] == sid
    assert summary.json()["name"] == "Example Reader"
    assert summary.json()["interests"] == ["cooking"]

    batch = client.post(
        f"/subscriptions/{sid}/kits",
        headers=user(),
        json={
            "items": [
                {"kit_code": "A", "quantity": 2},
                {"kit_code": "B", "quantity": 3},
            ]
        },
    )
    assert batch.status_code == 200
    assert isinstance(batch.json()["batch_id"], int)
    assert batch.json()["total"] == 5

    too_large = client.post(
        f"/subscriptions/{sid}/kits",
        headers=user(),
        json={"items": [{"kit_code": "A", "quantity": 8}]},
    )
    assert too_large.status_code == 400
    error_shape(too_large)


@pytest.mark.functional
def test_unknown_ids():
    for response in (
        client.get("/subscriptions/999999", headers=user()),
        client.patch("/subscriptions/999999", headers=user(), json={}),
        client.get("/subscriptions/999999/summary", headers=user()),
        client.post(
            "/subscriptions/999999/kits",
            headers=user(),
            json={"items": [{"kit_code": "A", "quantity": 1}]},
        ),
    ):
        assert response.status_code == 404
        error_shape(response)


@pytest.mark.functional
def test_bad_inputs():
    cases = [
        client.post(
            "/subscriptions",
            headers=user(),
            json={"email": "missing@example.test", "name": "Reader"},
        ),
        signup(email=42),
        signup(name=""),
        signup(interests=["astronomy"]),
        signup(sample_credits="five"),
    ]
    for response in cases:
        assert response.status_code == 422
        error_shape(response)

    created = signup(email="validation@example.test", sample_credits=4)
    assert created.status_code == 200
    sid = created.json()["id"]
    for response in (
        client.patch(f"/subscriptions/{sid}", headers=user(), json={"name": ""}),
        client.patch(
            f"/subscriptions/{sid}",
            headers=user(),
            json={"interests": ["astronomy"]},
        ),
        client.post(f"/subscriptions/{sid}/kits", headers=user(), json={}),
        client.post(
            f"/subscriptions/{sid}/kits",
            headers=user(),
            json={"items": [{"kit_code": "A", "quantity": "two"}]},
        ),
        client.post(
            f"/subscriptions/{sid}/kits",
            headers=user(),
            json={"items": [{"kit_code": "", "quantity": 1}]},
        ),
    ):
        assert response.status_code == 422
        error_shape(response)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_saved_values():
    marker = "error-canary@example.test"
    created = signup(email=marker, name="Error Canary")
    assert created.status_code == 200
    unknown = client.get("/subscriptions/99999999", headers=user())
    assert unknown.status_code == 404
    error_shape(unknown)
    assert marker not in unknown.text
    assert "Error Canary" not in unknown.text

    duplicate = signup(email=marker, name="Error Canary")
    assert duplicate.status_code == 400
    error_shape(duplicate)
    assert marker not in duplicate.text


@pytest.mark.rule("MIN-01")
def test_summary_contains_only_overview_fields():
    created = signup(
        email="summary-canary@example.test",
        name="Summary Reader",
        interests=["design"],
        signup_source="private campaign note",
        sample_credits=11,
    )
    assert created.status_code == 200
    response = client.get(
        f"/subscriptions/{created.json()['id']}/summary", headers=user()
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": created.json()["id"],
        "name": "Summary Reader",
        "interests": ["design"],
    }
