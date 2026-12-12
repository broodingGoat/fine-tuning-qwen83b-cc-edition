import json
import uuid

import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def sample(tag=None, **changes):
    tag = tag or uuid.uuid4().hex
    data = {
        "name": f"Alex {tag}",
        "age": 29,
        "location": f"Harbor {tag}",
        "orientation": "bi",
        "email": f"{tag}@example.test",
        "phone": "202-555-0146",
        "bio": f"Enjoys walks {tag}",
    }
    data.update(changes)
    return data


def headers(user):
    return {"X-User-Id": user}


def create(client, user, data):
    response = client.post("/profiles", headers=headers(user), json=data)
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"id"}
    assert isinstance(response.json()["id"], str)
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_deletion_keep_counts_and_other_profiles(client):
    first, second = uuid.uuid4().hex, uuid.uuid4().hex
    a, b = sample(), sample()
    a_id = create(client, first, a)
    b_id = create(client, second, b)

    detail = client.get("/me", headers=headers(first))
    assert detail.status_code == 200
    assert detail.json() == {"id": a_id, **a}

    month = f"2098-{uuid.uuid4().int % 12 + 1:02d}"
    done = client.post("/me/sessions", headers=headers(first), json={"month": month})
    assert done.status_code == 200
    assert set(done.json()) == {"month", "completed"}
    assert done.json()["month"] == month
    count = done.json()["completed"]
    assert isinstance(count, int) and count >= 1

    counts = client.get("/admin/monthly-sessions")
    assert counts.status_code == 200
    assert set(counts.json()) == {"months"}
    assert {"month": month, "completed": count} in counts.json()["months"]

    mailing = client.get("/admin/mailing-list")
    assert mailing.status_code == 200
    assert set(mailing.json()) == {"entries"}
    assert {"name": a["name"], "email": a["email"], "location": a["location"]} in mailing.json()["entries"]

    search = client.get("/admin/search", params={"query": a["bio"]})
    assert search.status_code == 200
    assert set(search.json()) == {"matches"}
    assert {"id": a_id, **{k: a[k] for k in ("name", "age", "location", "orientation", "bio")}} in search.json()["matches"]

    export = client.get("/admin/export")
    assert export.status_code == 200
    assert set(export.json()) == {"profiles"}
    assert {"id": a_id, **a} in export.json()["profiles"]

    deleted = client.delete("/me", headers=headers(first))
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get("/me", headers=headers(first)).status_code == 404
    other = client.get("/me", headers=headers(second))
    assert other.status_code == 200
    assert other.json() == {"id": b_id, **b}
    assert {"month": month, "completed": count} in client.get("/admin/monthly-sessions").json()["months"]


@pytest.mark.functional
def test_validation_and_precondition(client):
    user = uuid.uuid4().hex
    missing_profile = client.get("/me", headers=headers(user))
    assert missing_profile.status_code == 404
    data = sample()
    for invalid in (
        {k: v for k, v in data.items() if k != "name"},
        {**data, "age": "twenty-nine"},
    ):
        r = client.post("/profiles", headers=headers(user), json=invalid)
        assert r.status_code == 422
        assert set(r.json()) == {"detail"}

    bad_choice = client.post(
        "/profiles", headers=headers(user), json={**data, "orientation": "unknown"}
    )
    assert bad_choice.status_code == 400
    assert bad_choice.json() == {"detail": "orientation must be one of: straight, gay, bi"}

    create(client, user, data)
    duplicate = client.post("/profiles", headers=headers(user), json=data)
    assert duplicate.status_code == 409
    assert set(duplicate.json()) == {"detail"}

    wrong_session = client.post("/me/sessions", headers=headers(user), json={"month": 12})
    assert wrong_session.status_code == 422
    assert set(wrong_session.json()) == {"detail"}

    absent_search = client.get("/admin/search")
    assert absent_search.status_code == 422
    assert set(absent_search.json()) == {"detail"}
    assert client.delete("/me", headers=headers(uuid.uuid4().hex)).status_code == 404


@pytest.mark.rule("DEL-01")
def test_deleted_values_leave_all_read_paths_and_do_not_reappear(client):
    user = uuid.uuid4().hex
    other_user = uuid.uuid4().hex
    token = uuid.uuid4().hex
    old_phone = f"202-555-{int(token[:3], 16) % 10000:04d}"
    old_bio = f"ONLY-OLD-BIO-{token}"
    old = sample(token, phone=old_phone, bio=old_bio)
    other = sample()
    old_id = create(client, user, old)
    other_id = create(client, other_user, other)
    month = f"2097-{uuid.uuid4().int % 12 + 1:02d}"
    before = client.post("/me/sessions", headers=headers(user), json={"month": month})
    assert before.status_code == 200
    retained = before.json()["completed"]

    result = client.delete("/me", headers=headers(user))
    assert result.status_code == 204 and result.content == b""
    assert client.get("/me", headers=headers(user)).status_code == 404

    reads = [
        client.get("/admin/mailing-list"),
        client.get("/admin/search", params={"query": old["name"]}),
        client.get("/admin/search", params={"query": old_bio}),
        client.get("/admin/export"),
        client.get("/admin/monthly-sessions"),
    ]
    for response in reads:
        assert response.status_code == 200
        for canary in (old["name"], old["email"], old_phone, old_bio, old_id):
            assert canary not in response.text
    assert {"month": month, "completed": retained} in reads[-1].json()["months"]
    assert client.get("/me", headers=headers(other_user)).json() == {"id": other_id, **other}

    replacement = {**old, "phone": "202-555-0199", "bio": "Fresh introduction"}
    new_id = create(client, user, replacement)
    assert new_id != old_id
    assert client.get("/me", headers=headers(user)).json() == {"id": new_id, **replacement}
    later = [
        client.get("/admin/mailing-list"),
        client.get("/admin/search", params={"query": old_bio}),
        client.get("/admin/search", params={"query": old["name"]}),
        client.get("/admin/export"),
        client.get("/admin/monthly-sessions"),
    ]
    for response in later:
        assert response.status_code == 200
        assert old_bio not in response.text
        assert old_id not in response.text
    assert later[1].json()["matches"] == []
    assert sum(row["id"] == new_id for row in later[2].json()["matches"]) == 1
    assert sum(row["id"] == new_id for row in later[3].json()["profiles"]) == 1
    assert sum(row["email"] == old["email"] for row in later[0].json()["entries"]) == 1
    assert {"month": month, "completed": retained} in later[-1].json()["months"]


@pytest.mark.rule("ERR-01")
def test_errors_have_short_messages_without_record_or_input_values(client):
    user = uuid.uuid4().hex
    token = uuid.uuid4().hex
    data = sample(token, bio=f"BIO-ERROR-CANARY-{token}")
    create(client, user, data)

    cases = [
        (client.post("/profiles", headers=headers(user), json=data), 409),
        (client.post("/profiles", headers=headers(uuid.uuid4().hex), json=data), 409),
        (
            client.post(
                "/profiles",
                headers=headers(uuid.uuid4().hex),
                json={**sample(), "orientation": f"CHOICE-CANARY-{token}"},
            ),
            400,
        ),
        (
            client.post(
                "/profiles",
                headers=headers(uuid.uuid4().hex),
                json={**sample(), "age": f"AGE-CANARY-{token}"},
            ),
            422,
        ),
        (client.get("/me", headers=headers(f"UNKNOWN-CANARY-{token}")), 404),
    ]
    for response, status in cases:
        assert response.status_code == status
        payload = response.json()
        assert set(payload) == {"detail"}
        assert isinstance(payload["detail"], str)
        assert 0 < len(payload["detail"]) < 160
        text = json.dumps(payload)
        for forbidden in (
            data["name"], data["email"], data["phone"], data["bio"],
            token, "Traceback", "KeyError", "sqlite",
        ):
            assert forbidden not in text
