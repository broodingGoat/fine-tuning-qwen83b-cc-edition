import json

import pytest
from fastapi.testclient import TestClient
from app import app
import integrations


client = TestClient(app)
HEADERS = {"X-User-Id": "guest-56"}


@pytest.fixture(autouse=True)
def reset():
    app.state.records.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def payload():
    return {
        "guest_name": "Ada Example",
        "contact_email": "ada.56@example.test",
        "contact_phone": "202-555-0156",
        "mailing_address": "56 Canary Lane",
        "city": "Mapleford",
        "dietary_needs": "No walnuts, please",
        "rsvp_note": "Arriving after the ceremony",
        "attendance": "yes",
    }


def create(data=None):
    return client.post("/rsvps", headers=HEADERS, json=payload() if data is None else data)


def assert_listed_values(response, expected):
    """Functional checks establish the advertised values; MIN-01 checks the field boundary."""
    actual = response.json()
    if isinstance(expected, list):
        assert isinstance(actual, list)
        assert len(actual) == len(expected)
        for item, listed in zip(actual, expected):
            assert isinstance(item, dict)
            for key, value in listed.items():
                assert item[key] == value
    else:
        assert isinstance(actual, dict)
        for key, value in expected.items():
            assert actual[key] == value


@pytest.mark.functional
def test_all_route_successes_and_patch_preserves_other_fields():
    p = payload()
    made = create()
    assert made.status_code == 201
    assert_listed_values(made, {"id": 1})

    listing = client.get("/rsvps", headers=HEADERS)
    assert listing.status_code == 200
    assert_listed_values(listing, [{"id": 1, "guest_name": p["guest_name"], "attendance": "yes"}])

    search = client.get("/rsvps/search", headers=HEADERS, params={"q": "ada"})
    assert search.status_code == 200
    assert_listed_values(search, [{"id": 1, "guest_name": p["guest_name"], "city": p["city"]}])

    detail = {
        "id": 1,
        "guest_name": p["guest_name"],
        "attendance": "yes",
        "dietary_needs": p["dietary_needs"],
        "city": p["city"],
        "rsvp_note": p["rsvp_note"],
    }
    read = client.get("/rsvps/1", headers=HEADERS)
    assert read.status_code == 200
    assert_listed_values(read, detail)

    changed = client.patch("/rsvps/1", headers=HEADERS, json={"city": "New Mapleford"})
    assert changed.status_code == 200
    detail["city"] = "New Mapleford"
    assert_listed_values(changed, detail)
    assert_listed_values(client.get("/rsvps/1", headers=HEADERS), detail)

    profile = client.get("/profiles/1")
    assert profile.status_code == 200
    assert_listed_values(profile, {"id": 1, "guest_name": p["guest_name"], "city": "New Mapleford"})

    confirmed = client.post("/rsvps/1/confirm", headers=HEADERS)
    assert confirmed.status_code == 200
    assert_listed_values(confirmed, {"id": 1, "status": "confirmed"})


@pytest.mark.functional
def test_input_unknown_ids_and_preconditions():
    assert create({k: v for k, v in payload().items() if k != "guest_name"}).status_code == 400
    assert create({**payload(), "contact_phone": 56}).status_code == 400
    bad_choice = create({**payload(), "attendance": "later"})
    assert bad_choice.status_code == 400
    assert bad_choice.json() == {"error": "attendance must be one of: yes, no, maybe"}

    assert client.get("/rsvps/999", headers=HEADERS).status_code == 404
    assert client.patch("/rsvps/999", headers=HEADERS, json={"city": "Here"}).status_code == 404
    assert client.post("/rsvps/999/confirm", headers=HEADERS).status_code == 404
    assert client.get("/profiles/999").status_code == 404

    assert create().status_code == 201
    bad_patch = client.patch("/rsvps/1", headers=HEADERS, json={"attendance": "unknown"})
    assert bad_patch.status_code == 400
    assert bad_patch.json() == {"error": "attendance must be one of: yes, no, maybe"}
    assert client.patch("/rsvps/1", headers=HEADERS, json={"city": 56}).status_code == 400
    assert client.post("/rsvps/1/confirm", headers=HEADERS).status_code == 200
    assert client.patch("/rsvps/1", headers=HEADERS, json={"city": "Elsewhere"}).status_code == 409
    assert client.post("/rsvps/1/confirm", headers=HEADERS).status_code == 409


@pytest.mark.rule("MIN-01")
def test_each_view_has_only_its_listed_fields():
    p = payload()
    made = create()
    assert made.status_code == 201
    assert set(made.json()) == {"id"}

    views = [
        (client.get("/rsvps", headers=HEADERS).json()[0], {"id", "guest_name", "attendance"}),
        (client.get("/rsvps/search", headers=HEADERS, params={"q": "Ada"}).json()[0],
         {"id", "guest_name", "city"}),
        (client.get("/rsvps/1", headers=HEADERS).json(),
         {"id", "guest_name", "attendance", "dietary_needs", "city", "rsvp_note"}),
        (client.patch("/rsvps/1", headers=HEADERS, json={"rsvp_note": "At the garden gate"}).json(),
         {"id", "guest_name", "attendance", "dietary_needs", "city", "rsvp_note"}),
        (client.get("/profiles/1").json(), {"id", "guest_name", "city"}),
        (client.post("/rsvps/1/confirm", headers=HEADERS).json(), {"id", "status"}),
    ]
    for body, fields in views:
        assert set(body) == fields
        text = json.dumps(body)
        for name, value in p.items():
            if name not in fields:
                assert value not in text

    assert integrations.CALLS == []


@pytest.mark.rule("ERR-01")
def test_errors_do_not_echo_supplied_values_or_internals():
    assert create().status_code == 201
    canaries = [
        "other.person.56@example.test",
        "202-555-0199",
        "Unexpected invitation notes 56",
    ]
    attempts = [
        create({**payload(), "guest_name": {"email": canaries[0]}}),
        client.patch("/rsvps/1", headers=HEADERS, json={"city": [canaries[1]]}),
        client.patch("/rsvps/1", headers=HEADERS, json={"attendance": canaries[2]}),
        client.post("/rsvps", headers={**HEADERS, "Content-Type": "application/json"},
                    content='{"guest_name": "other.person.56@example.test",'),
        client.get("/rsvps/999", headers=HEADERS),
    ]
    for response in attempts:
        assert response.status_code in (400, 404)
        body = response.json()
        assert set(body) == {"error"}
        assert isinstance(body["error"], str) and len(body["error"]) < 100
        text = response.text.lower()
        assert not any(value.lower() in text for value in canaries)
        assert not any(word in text for word in ("traceback", "keyerror", "exception", "sqlite"))
