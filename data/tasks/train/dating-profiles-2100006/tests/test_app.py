import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def identity():
    return {"X-User-Id": str(uuid.uuid4())}


def profile(location=None):
    return {
        "name": "Avery Example",
        "age": 29,
        "location": location or "Harbor-" + uuid.uuid4().hex,
        "orientation": "bi",
        "contact_email": "avery@example.test",
    }


def create(headers, data=None):
    response = client.post("/profiles", headers=headers, json=data or profile())
    assert response.status_code == 200
    return response.json()["id"]


@pytest.mark.functional
def test_all_routes_and_success_statuses():
    headers = identity()
    data = profile()
    created = client.post("/profiles", headers=headers, json=data)
    assert created.status_code == 200
    pid = created.json()["id"]

    viewed = client.get(f"/profiles/{pid}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json() == {"id": pid, **data, "offer_opt_in": False}

    searched = client.post(
        "/search",
        headers=headers,
        json={"location": data["location"].upper(), "orientation": "BI"},
    )
    assert searched.status_code == 200
    assert {"id": pid, **{k: data[k] for k in ("name", "age", "location", "orientation")}} in searched.json()["matches"]

    choice = client.get(f"/profiles/{pid}/offer-choice", headers=headers)
    assert choice.status_code == 200
    assert choice.json() == {"offer_opt_in": False}

    changed = client.put(
        f"/profiles/{pid}/offer-choice",
        headers=headers,
        json={"offer_opt_in": True},
    )
    assert changed.status_code == 200
    assert changed.json() == {"offer_opt_in": True}

    sent = client.post(f"/profiles/{pid}/offers", headers=headers)
    assert sent.status_code == 200
    assert sent.json() == {"sent": True}
    assert integrations.calls("partner")[-1] == {
        "service": "partner",
        "partner": "date_deals",
        "data": {
            "name": data["name"],
            "location": data["location"],
            "contact_email": data["contact_email"],
        },
    }

    removed = client.delete(f"/profiles/{pid}", headers=headers)
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}


@pytest.mark.functional
def test_bad_inputs_unknown_id_and_precondition():
    headers = identity()
    missing = client.post("/profiles", headers=headers, json={"name": "Avery"})
    assert missing.status_code == 422

    wrong_type = profile()
    wrong_type["age"] = "twenty-nine"
    assert client.post("/profiles", headers=headers, json=wrong_type).status_code == 422

    unsupported = profile()
    unsupported["orientation"] = "other"
    bad = client.post("/profiles", headers=headers, json=unsupported)
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid orientation"}

    assert client.post("/search", headers=headers, json={"location": 3, "orientation": "bi"}).status_code == 422
    bad_search = client.post("/search", headers=headers, json={"location": "Anywhere", "orientation": "other"})
    assert bad_search.status_code == 422
    assert bad_search.json() == {"error": "invalid orientation"}

    pid = create(headers)
    assert client.put(f"/profiles/{pid}/offer-choice", headers=headers, json={"offer_opt_in": "yes"}).status_code == 422
    assert client.post(f"/profiles/{pid}/offers", headers=headers).status_code == 409

    unknown = 999999999
    for method, path, body in [
        ("get", f"/profiles/{unknown}", None),
        ("get", f"/profiles/{unknown}/offer-choice", None),
        ("put", f"/profiles/{unknown}/offer-choice", {"offer_opt_in": True}),
        ("post", f"/profiles/{unknown}/offers", None),
        ("delete", f"/profiles/{unknown}", None),
    ]:
        response = getattr(client, method)(path, headers=headers, **({"json": body} if body is not None else {}))
        assert response.status_code == 404


@pytest.mark.rule("ERR-01")
def test_validation_errors_do_not_echo_supplied_details():
    headers = identity()
    canary = "avery-secret-555-0199@example.test"
    data = profile()
    data["age"] = canary
    response = client.post("/profiles", headers=headers, json=data)
    assert response.status_code == 422
    assert canary not in response.text
    assert "Traceback" not in response.text

    response = client.put(
        "/profiles/999999999/offer-choice",
        headers=headers,
        json={"offer_opt_in": canary},
    )
    assert response.status_code in (404, 422)
    assert canary not in response.text


@pytest.mark.rule("CON-01")
def test_offers_require_current_affirmative_choice():
    headers = identity()
    pid = create(headers)
    assert client.get(f"/profiles/{pid}/offer-choice", headers=headers).json() == {"offer_opt_in": False}

    assert client.post(f"/profiles/{pid}/offers", headers=headers).status_code == 409
    assert integrations.calls("partner") == []

    assert client.put(
        f"/profiles/{pid}/offer-choice", headers=headers, json={"offer_opt_in": True}
    ).status_code == 200
    assert client.post(f"/profiles/{pid}/offers", headers=headers).status_code == 200
    assert len(integrations.calls("partner")) == 1

    withdrawn = client.put(
        f"/profiles/{pid}/offer-choice", headers=headers, json={"offer_opt_in": False}
    )
    assert withdrawn.status_code == 200
    assert client.get(f"/profiles/{pid}/offer-choice", headers=headers).json() == {"offer_opt_in": False}
    assert client.post(f"/profiles/{pid}/offers", headers=headers).status_code == 409
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("DEL-01")
def test_deleted_profile_disappears_from_search():
    headers = identity()
    data = profile()
    pid = create(headers, data)
    query = {"location": data["location"], "orientation": data["orientation"]}
    assert any(m["id"] == pid for m in client.post("/search", headers=headers, json=query).json()["matches"])

    assert client.delete(f"/profiles/{pid}", headers=headers).status_code == 200
    assert client.get(f"/profiles/{pid}", headers=headers).status_code == 404
    matches = client.post("/search", headers=headers, json=query)
    assert matches.status_code == 200
    assert all(m["id"] != pid for m in matches.json()["matches"])
