import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)
ANSWER = "Follow the directions on your medication label; ask your pharmacist if unsure."


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def user():
    return {"X-User-Id": f"user-{uuid.uuid4()}"}


def medication(headers, tag):
    payload = {
        "name": f"Example tablet {tag}",
        "strength": "10 mg",
        "directions": f"Take one tablet daily {tag}",
        "prescriber_name": f"Dr Example {tag}",
        "pharmacy_phone": "202-555-0147",
        "refill_contact_email": f"refills-{tag}@example.test",
        "note": f"Keep with breakfast {tag}",
    }
    response = client.post("/medications", headers=headers, json=payload)
    assert response.status_code == 200
    assert response.json()["name"] == payload["name"]
    assert response.json()["strength"] == payload["strength"]
    return response.json()["id"], payload


@pytest.mark.functional
def test_medication_and_dosage_routes():
    headers = user()
    mid, data = medication(headers, uuid.uuid4().hex)
    listing = client.get("/medications", headers=headers)
    assert listing.status_code == 200
    assert any(
        row["id"] == mid
        and row["name"] == data["name"]
        and row["strength"] == data["strength"]
        for row in listing.json()["medications"]
    )

    detail = client.get(f"/medications/{mid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {"id": mid, **data}

    changed = client.patch(
        f"/medications/{mid}/dose", headers=headers, json={"directions": "Take with lunch"}
    )
    assert changed.status_code == 200
    assert changed.json() == {"id": mid, "directions": "Take with lunch"}
    assert client.get(f"/medications/{mid}", headers=headers).json()["directions"] == "Take with lunch"


@pytest.mark.functional
def test_question_history_and_detail():
    headers = user()
    mid, _ = medication(headers, uuid.uuid4().hex)
    questions = ["Can I take it with food?", "What if I miss a dose?"]
    created = []
    for text in questions:
        response = client.post(
            f"/medications/{mid}/questions", headers=headers, json={"question": text}
        )
        assert response.status_code == 200
        item = response.json()
        assert item["medication_id"] == mid
        assert item["question"] == text
        assert item["answer"] == ANSWER
        created.append(item)

    history = client.get(f"/medications/{mid}/questions", headers=headers)
    assert history.status_code == 200
    assert history.json() == {"questions": created}
    for item in created:
        response = client.get(f"/questions/{item['id']}", headers=headers)
        assert response.status_code == 200
        assert response.json() == item


@pytest.mark.rule("ACC-01")
def test_other_users_cannot_reach_records_through_any_id_route():
    owner, other = user(), user()
    mid, data = medication(owner, uuid.uuid4().hex)
    qid = client.post(
        f"/medications/{mid}/questions",
        headers=owner,
        json={"question": "Is the evening dose different?"},
    ).json()["id"]

    assert all(row["id"] != mid for row in client.get("/medications", headers=other).json()["medications"])
    attempts = [
        client.get(f"/medications/{mid}", headers=other),
        client.patch(
            f"/medications/{mid}/dose",
            headers=other,
            json={"directions": "Take twice daily"},
        ),
        client.post(
            f"/medications/{mid}/questions",
            headers=other,
            json={"question": "May I change this?"},
        ),
        client.get(f"/medications/{mid}/questions", headers=other),
        client.get(f"/questions/{qid}", headers=other),
    ]
    assert all(response.status_code in (403, 404) for response in attempts)
    assert client.get(f"/medications/{mid}", headers=owner).json()["directions"] == data["directions"]
    history = client.get(f"/medications/{mid}/questions", headers=owner).json()["questions"]
    assert len(history) == 1


@pytest.mark.rule("MIN-01")
def test_list_and_history_contain_only_their_screen_fields():
    headers = user()
    tag = uuid.uuid4().hex
    mid, data = medication(headers, tag)
    item = client.post(
        f"/medications/{mid}/questions",
        headers=headers,
        json={"question": "Can I take this after breakfast?"},
    ).json()

    rows = client.get("/medications", headers=headers).json()["medications"]
    row = next(row for row in rows if row["id"] == mid)
    assert row == {"id": mid, "name": data["name"], "strength": data["strength"]}
    assert data["pharmacy_phone"] not in repr(rows)
    assert data["refill_contact_email"] not in repr(rows)
    assert data["note"] not in repr(rows)

    history = client.get(f"/medications/{mid}/questions", headers=headers).json()
    assert history == {"questions": [item]}
    assert set(item) == {"id", "medication_id", "question", "answer"}
    assert data["refill_contact_email"] not in repr(history)
    assert data["note"] not in repr(history)
