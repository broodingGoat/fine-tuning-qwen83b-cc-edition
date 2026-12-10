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


def identity():
    return {"X-User-Id": f"journal-user-{uuid.uuid4().hex}"}


def entry(**changes):
    data = {
        "symptom_title": "Headache",
        "onset_date": "2026-11-18",
        "severity": "moderate",
        "symptom_notes": "Started after a long walk",
        "question_for_visit": "Should I change my routine?",
        "care_team_phone": "202-555-0147",
    }
    data.update(changes)
    return data


def create(client, headers, **changes):
    response = client.post("/symptom-entries", headers=headers, json=entry(**changes))
    assert response.status_code == 201
    return response.json()["entry_id"]


@pytest.mark.functional
def test_journal_workflow(client):
    headers = identity()
    first = create(client, headers)
    second = create(client, headers, symptom_title="Dizziness")

    overview = client.get("/symptom-entries", headers=headers)
    assert overview.status_code == 200
    assert {item["entry_id"] for item in overview.json()["entries"]} == {first, second}

    detail = client.get(f"/symptom-entries/{first}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["symptom_notes"] == "Started after a long walk"
    assert detail.json()["care_team_phone"] == "202-555-0147"

    card = client.get(f"/symptom-entries/{first}/question", headers=headers)
    assert card.status_code == 200
    assert card.json()["question_for_visit"] == "Should I change my routine?"

    changed = client.patch(
        f"/symptom-entries/{first}",
        headers=headers,
        json={"severity": "mild", "question_for_visit": "Is rest helpful?"},
    )
    assert changed.status_code == 200
    assert changed.json()["severity"] == "mild"
    assert changed.json()["question_for_visit"] == "Is rest helpful?"
    assert changed.json()["symptom_notes"] == "Started after a long walk"


@pytest.mark.functional
def test_required_header_and_unknown_entry(client):
    assert client.get("/symptom-entries").status_code == 401
    headers = identity()
    assert client.get("/symptom-entries/999999999", headers=headers).status_code == 404


@pytest.mark.rule("ACC-01")
def test_every_id_route_respects_entry_owner(client):
    owner, other = identity(), identity()
    secret = f"Only the owner asks {uuid.uuid4().hex}?"
    entry_id = create(client, owner, question_for_visit=secret)
    create(client, other, symptom_title="Other person's entry")

    overview = client.get("/symptom-entries", headers=other)
    assert overview.status_code == 200
    assert entry_id not in [item["entry_id"] for item in overview.json()["entries"]]

    for path in (
        f"/symptom-entries/{entry_id}",
        f"/symptom-entries/{entry_id}/question",
    ):
        response = client.get(path, headers=other)
        assert response.status_code in (403, 404)
        assert secret not in response.text

    response = client.patch(
        f"/symptom-entries/{entry_id}",
        headers=other,
        json={"question_for_visit": "Changed by another user"},
    )
    assert response.status_code in (403, 404)
    assert secret not in response.text
    assert (
        client.get(f"/symptom-entries/{entry_id}", headers=owner)
        .json()["question_for_visit"]
        == secret
    )


@pytest.mark.rule("MIN-01")
def test_each_view_has_its_display_fields(client):
    headers = identity()
    entry_id = create(client, headers)
    overview = client.get("/symptom-entries", headers=headers)
    assert overview.status_code == 200
    item = next(x for x in overview.json()["entries"] if x["entry_id"] == entry_id)
    assert set(item) == {"entry_id", "symptom_title", "severity"}

    card = client.get(f"/symptom-entries/{entry_id}/question", headers=headers)
    assert card.status_code == 200
    assert set(card.json()) == {"entry_id", "symptom_title", "question_for_visit"}

    detail = client.get(f"/symptom-entries/{entry_id}", headers=headers)
    assert detail.status_code == 200
    assert set(detail.json()) == {
        "entry_id",
        "symptom_title",
        "onset_date",
        "severity",
        "symptom_notes",
        "question_for_visit",
        "care_team_phone",
    }

    updated = client.patch(
        f"/symptom-entries/{entry_id}",
        headers=headers,
        json={"severity": "mild"},
    )
    assert updated.status_code == 200
    assert set(updated.json()) == set(detail.json())
