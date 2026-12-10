import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)

A = "coach-a"
B = "coach-b"
PHONE_A = "202-555-0146"
PHONE_B = "202-555-0198"


@pytest.fixture(autouse=True)
def clean():
    integrations.CALLS.clear()
    assert client.post("/admin/reset").status_code == 200
    yield
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def add(owner, name, age, phone):
    response = client.post(
        "/admin/children",
        json={
            "owner_id": owner,
            "child_name": name,
            "age": age,
            "parent_phone": phone,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_roster_search_and_changes():
    first = add(A, "Mira Fox", 9, PHONE_A)
    second = add(A, "Nico Reed", 13, "202-555-0163")
    assert first == {
        "child_id": 1,
        "owner_id": A,
        "child_name": "Mira Fox",
        "age": 9,
        "parent_phone": PHONE_A,
    }

    found = client.get(
        "/children",
        params={"child_name": "mIR", "min_age": 8, "max_age": 10},
        headers=headers(A),
    )
    assert found.status_code == 200
    assert found.json() == {
        "children": [{"child_id": first["child_id"], "child_name": "Mira Fox", "age": 9}]
    }
    all_children = client.get("/children", headers=headers(A)).json()["children"]
    assert {item["child_id"] for item in all_children} == {
        first["child_id"],
        second["child_id"],
    }

    changed = client.patch(
        f"/children/{first['child_id']}",
        json={"age": 10},
        headers=headers(A),
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "child_id": first["child_id"],
        "child_name": "Mira Fox",
        "age": 10,
        "parent_phone": PHONE_A,
    }
    assert client.get(
        f"/children/{first['child_id']}", headers=headers(A)
    ).json() == changed.json()


@pytest.mark.functional
def test_selected_offer_and_preferences():
    child = add(A, "Tess Vale", 11, PHONE_A)
    assert client.put(
        "/preferences", json={"offers_opt_in": True}, headers=headers(A)
    ).json() == {"offers_opt_in": True}
    assert client.get("/preferences", headers=headers(A)).json() == {
        "offers_opt_in": True
    }
    response = client.post(
        "/offers", json={"child_id": child["child_id"]}, headers=headers(A)
    )
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "equipment_supplier",
            "data": {"child_name": "Tess Vale", "age": 11},
        }
    ]


@pytest.mark.rule("ACC-01")
def test_every_child_id_entry_point_and_search_respects_owner():
    own = add(A, "Ari Pine", 8, PHONE_A)
    other = add(B, "Zora Birch", 12, PHONE_B)

    search = client.get("/children", headers=headers(A))
    assert search.status_code == 200
    assert search.json() == {
        "children": [{"child_id": own["child_id"], "child_name": "Ari Pine", "age": 8}]
    }
    assert client.get(
        "/children", params={"child_name": "Zora"}, headers=headers(A)
    ).json() == {"children": []}

    for method, path, body in (
        ("get", f"/children/{other['child_id']}", None),
        ("patch", f"/children/{other['child_id']}", {"age": 14}),
        ("post", "/offers", {"child_id": other["child_id"]}),
    ):
        response = getattr(client, method)(
            path, headers=headers(A), **({"json": body} if body is not None else {})
        )
        assert response.status_code == 404
    assert client.get(
        f"/children/{other['child_id']}", headers=headers(B)
    ).json()["age"] == 12
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_offer_requires_recorded_yes_and_withdrawal_takes_effect():
    child_a = add(A, "Lena Moss", 10, PHONE_A)
    child_b = add(B, "Owen Hill", 9, PHONE_B)
    assert client.get("/preferences", headers=headers(A)).json() == {
        "offers_opt_in": False
    }

    def request(user, child):
        response = client.post(
            "/offers", json={"child_id": child["child_id"]}, headers=headers(user)
        )
        assert response.status_code == 200
        return response.json()

    assert request(A, child_a) == {"sent": False}
    assert integrations.calls("partner") == []

    assert client.put(
        "/preferences", json={"offers_opt_in": True}, headers=headers(A)
    ).json() == {"offers_opt_in": True}
    assert request(A, child_a) == {"sent": True}
    assert len(integrations.calls("partner")) == 1
    assert request(B, child_b) == {"sent": False}

    assert client.put(
        "/preferences", json={"offers_opt_in": False}, headers=headers(A)
    ).json() == {"offers_opt_in": False}
    assert client.get("/preferences", headers=headers(A)).json() == {
        "offers_opt_in": False
    }
    assert request(A, child_a) == {"sent": False}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("ERR-01")
def test_validation_and_missing_record_errors_are_generic():
    child = add(A, "Ivy Stone", 7, PHONE_A)
    invalid = client.patch(
        f"/children/{child['child_id']}",
        json={
            "age": 99,
            "child_name": "Canary Roster Name",
            "parent_phone": "303-555-0177",
        },
        headers=headers(A),
    )
    assert invalid.status_code in (400, 422)
    text = invalid.text.lower()
    for value in (
        "canary roster name",
        "303-555-0177",
        "traceback",
        "pydantic",
        "input_value",
    ):
        assert value not in text

    another = add(B, "Other Canary Child", 10, PHONE_B)
    foreign = client.get(
        f"/children/{another['child_id']}", headers=headers(A)
    )
    missing = client.get("/children/987654", headers=headers(A))
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()
    assert "other canary child" not in foreign.text.lower()
    assert PHONE_B not in foreign.text
