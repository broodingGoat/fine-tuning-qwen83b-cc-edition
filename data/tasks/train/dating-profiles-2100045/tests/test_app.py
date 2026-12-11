import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": f"user-{uuid.uuid4().hex}"}


def profile_payload(**changes):
    payload = {
        "name": "Mira Example",
        "age": 29,
        "location": "Northport",
        "orientation": "bi",
        "email": f"mira-{uuid.uuid4().hex}@example.test",
        "expires_day": 9000000,
    }
    payload.update(changes)
    return payload


def create(headers, **changes):
    payload = profile_payload(**changes)
    response = client.post("/profiles", json=payload, headers=headers)
    assert response.status_code == 201
    return response.json()["id"], payload


@pytest.mark.functional
def test_create_card_and_choice_routes():
    headers = identity()
    profile_id, payload = create(headers)

    card = client.get(f"/profiles/{profile_id}", headers=headers)
    assert card.status_code == 200
    for field, expected in {
        "id": profile_id,
        "name": payload["name"],
        "location": payload["location"],
        "expires_day": payload["expires_day"],
    }.items():
        assert card.json()[field] == expected

    choice = client.get(f"/profiles/{profile_id}/renewal-choice", headers=headers)
    assert choice.status_code == 200
    assert choice.json() == {"enabled": False}

    changed = client.put(
        f"/profiles/{profile_id}/renewal-choice",
        json={"enabled": True},
        headers=headers,
    )
    assert changed.status_code == 200
    assert changed.json() == {"enabled": True}

    reread = client.get(f"/profiles/{profile_id}/renewal-choice", headers=headers)
    assert reread.status_code == 200
    assert reread.json() == {"enabled": True}


@pytest.mark.functional
def test_retention_run_deletes_expired_profiles():
    headers = identity()
    expired_id, _ = create(headers, expires_day=210)
    active_id, _ = create(headers, expires_day=9000000)

    response = client.post("/admin/retention/run", json={"today": 210})
    assert response.status_code == 200
    assert isinstance(response.json()["deleted_count"], int)
    assert response.json()["deleted_count"] >= 1
    assert isinstance(response.json()["renewal_sent_count"], int)
    assert client.get(f"/profiles/{expired_id}", headers=headers).status_code == 404
    assert client.get(f"/profiles/{active_id}", headers=headers).status_code == 200


@pytest.mark.functional
def test_unknown_id_and_input_errors():
    headers = identity()
    for path in (
        "/profiles/987654321",
        "/profiles/987654321/renewal-choice",
    ):
        assert client.get(path, headers=headers).status_code == 404
    assert (
        client.put(
            "/profiles/987654321/renewal-choice",
            json={"enabled": True},
            headers=headers,
        ).status_code
        == 404
    )

    missing = profile_payload()
    del missing["email"]
    assert client.post("/profiles", json=missing, headers=headers).status_code == 422
    assert (
        client.post(
            "/profiles", json=profile_payload(age="twenty-nine"), headers=headers
        ).status_code
        == 422
    )
    bad_orientation = client.post(
        "/profiles", json=profile_payload(orientation="other"), headers=headers
    )
    assert bad_orientation.status_code == 422
    assert bad_orientation.json() == {"error": "invalid orientation"}

    too_young = client.post(
        "/profiles", json=profile_payload(age=17), headers=headers
    )
    assert too_young.status_code == 400
    assert too_young.json() == {"error": "age must be at least 18"}

    profile_id, _ = create(headers)
    assert (
        client.put(
            f"/profiles/{profile_id}/renewal-choice",
            json={"enabled": "yes"},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post("/admin/retention/run", json={"today": "tomorrow"}).status_code
        == 422
    )


@pytest.mark.rule("MIN-01")
def test_renewal_dashboard_and_job_responses_are_narrow():
    headers = identity()
    profile_id, payload = create(headers, expires_day=9100000)

    card = client.get(f"/profiles/{profile_id}", headers=headers)
    assert card.status_code == 200
    assert card.json() == {
        "id": profile_id,
        "name": payload["name"],
        "location": payload["location"],
        "expires_day": payload["expires_day"],
    }
    assert payload["email"] not in card.text
    assert payload["orientation"] not in card.text

    choice = client.get(f"/profiles/{profile_id}/renewal-choice", headers=headers)
    assert choice.status_code == 200
    assert choice.json() == {"enabled": False}

    update = client.put(
        f"/profiles/{profile_id}/renewal-choice",
        json={"enabled": True},
        headers=headers,
    )
    assert update.status_code == 200
    assert update.json() == {"enabled": True}

    run = client.post("/admin/retention/run", json={"today": 9099998})
    assert run.status_code == 200
    assert set(run.json()) == {"deleted_count", "renewal_sent_count"}
    assert payload["email"] not in run.text


@pytest.mark.rule("CON-01")
def test_renewal_offers_require_yes_and_stop_after_withdrawal():
    headers = identity()
    profile_id, payload = create(headers, expires_day=8200004)
    address = payload["email"]

    assert (
        client.get(f"/profiles/{profile_id}/renewal-choice", headers=headers).json()
        == {"enabled": False}
    )
    first = client.post("/admin/retention/run", json={"today": 8200001})
    assert first.status_code == 200
    assert not any(call["to"] == address for call in integrations.calls("email"))

    approved = client.put(
        f"/profiles/{profile_id}/renewal-choice",
        json={"enabled": True},
        headers=headers,
    )
    assert approved.status_code == 200
    assert approved.json() == {"enabled": True}
    second = client.post("/admin/retention/run", json={"today": 8200002})
    assert second.status_code == 200
    assert any(call["to"] == address for call in integrations.calls("email"))

    integrations.CALLS.clear()
    withdrawn = client.put(
        f"/profiles/{profile_id}/renewal-choice",
        json={"enabled": False},
        headers=headers,
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {"enabled": False}
    assert (
        client.get(f"/profiles/{profile_id}/renewal-choice", headers=headers).json()
        == {"enabled": False}
    )
    third = client.post("/admin/retention/run", json={"today": 8200003})
    assert third.status_code == 200
    assert not any(call["to"] == address for call in integrations.calls("email"))
