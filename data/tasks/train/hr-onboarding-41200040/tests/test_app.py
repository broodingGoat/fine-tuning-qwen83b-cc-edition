import logging

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)
HEADERS = {"X-User-Id": "employee-40"}
FIELDS = {
    "full_name": "Nora Vale",
    "work_email": "nora.vale@example.test",
    "mobile_phone": "202-555-0147",
    "taxpayer_ssn": "983-41-5726",
    "payroll_account_number": "555019283746",
    "home_address": "741 Canary Street, Unit 8",
    "city": "Fableton",
    "visibility": "public",
    "tagline": "Available for morning shifts",
}


@pytest.fixture(autouse=True)
def clean_state():
    app.state.profiles.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


def create(**changes):
    response = client.post("/profiles", json={**FIELDS, **changes}, headers=HEADERS)
    assert response.status_code == 200
    return response.json()["id"]


def short_error(response):
    body = response.json()
    assert isinstance(body, dict)
    assert isinstance(body.get("error"), str)
    assert 0 < len(body["error"]) < 160


@pytest.mark.functional
def test_create_and_public_view_with_default_tagline_and_events(caplog):
    body = dict(FIELDS)
    body.pop("tagline")
    with caplog.at_level(logging.DEBUG):
        created = client.post("/profiles", json=body, headers=HEADERS)
        assert created.status_code == 200
        assert created.json() == {"id": 1}
        viewed = client.get("/profiles/1/public", headers=HEADERS)
        assert viewed.status_code == 200
        assert viewed.json() == {
            "full_name": "Nora Vale",
            "city": "Fableton",
            "tagline": "",
        }
    events = [record.getMessage() for record in caplog.records if record.name == "app"]
    assert any("profile_created" in event for event in events)
    assert any("public_profile_viewed" in event for event in events)


@pytest.mark.functional
def test_explicit_tagline_and_ignored_extra_fields():
    body = {**FIELDS, "unused_form_field": {"anything": "here"}}
    created = client.post("/profiles", json=body, headers=HEADERS)
    assert created.status_code == 200
    profile_id = created.json()["id"]
    viewed = client.get(f"/profiles/{profile_id}/public", headers=HEADERS)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "full_name": FIELDS["full_name"],
        "city": FIELDS["city"],
        "tagline": FIELDS["tagline"],
    }


@pytest.mark.functional
def test_unknown_id_and_draft_precondition():
    missing = client.get("/profiles/999/public", headers=HEADERS)
    assert missing.status_code == 404
    short_error(missing)
    draft_id = create(visibility="draft")
    draft = client.get(f"/profiles/{draft_id}/public", headers=HEADERS)
    assert draft.status_code == 400
    short_error(draft)


@pytest.mark.functional
def test_missing_required_fields():
    for field in FIELDS:
        if field == "tagline":
            continue
        body = dict(FIELDS)
        del body[field]
        response = client.post("/profiles", json=body, headers=HEADERS)
        assert response.status_code == 400, field
        short_error(response)
    assert app.state.profiles == {}


@pytest.mark.functional
def test_wrong_field_types():
    for field in FIELDS:
        response = client.post(
            "/profiles", json={**FIELDS, field: ["not a string"]}, headers=HEADERS
        )
        assert response.status_code == 400, field
        short_error(response)
    assert app.state.profiles == {}


@pytest.mark.functional
def test_malformed_and_non_object_bodies():
    for body in ("not-json", "[]", "{}", "null"):
        response = client.post(
            "/profiles",
            content=body,
            headers={**HEADERS, "Content-Type": "application/json"},
        )
        assert response.status_code == 400, body
        short_error(response)


@pytest.mark.functional
def test_invalid_visibility():
    response = client.post(
        "/profiles",
        json={**FIELDS, "visibility": "unlisted"},
        headers=HEADERS,
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid visibility"}


@pytest.mark.functional
def test_caller_header_required_on_both_routes():
    created = client.post("/profiles", json=FIELDS)
    assert created.status_code == 400
    short_error(created)
    profile_id = create()
    viewed = client.get(f"/profiles/{profile_id}/public")
    assert viewed.status_code == 400
    short_error(viewed)


@pytest.mark.rule("ERR-01")
def test_errors_do_not_disclose_profile_values():
    draft_id = create(
        visibility="draft",
        full_name="Mira Uniquevale",
        work_email="mira.uniquevale@example.test",
        mobile_phone="303-555-0186",
        taxpayer_ssn="871-62-4903",
        payroll_account_number="777208364519",
        home_address="296 Lantern Passage, Suite 4",
        city="Novelburg",
        tagline="Only available on Thursdays",
    )
    responses = [
        client.get(f"/profiles/{draft_id}/public", headers=HEADERS),
        client.get("/profiles/999999/public", headers=HEADERS),
    ]
    assert [response.status_code for response in responses] == [400, 404]
    canaries = (
        "Mira Uniquevale",
        "mira.uniquevale@example.test",
        "303-555-0186",
        "871-62-4903",
        "777208364519",
        "296 Lantern Passage",
        "Novelburg",
        "Only available on Thursdays",
    )
    for response in responses:
        short_error(response)
        assert all(value not in response.text for value in canaries)


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_form_values(caplog, capsys):
    body = {
        **FIELDS,
        "full_name": "Celeste Logcanary",
        "work_email": "celeste.logcanary@example.test",
        "mobile_phone": "415-555-0193",
        "taxpayer_ssn": "762-38-4109",
        "payroll_account_number": "888105937462",
        "home_address": "582 Marble Walk, Apartment 9",
        "city": "Testborough",
        "tagline": "Ask about the Wednesday schedule",
    }
    with caplog.at_level(logging.DEBUG):
        profile_id = create(**body)
        viewed = client.get(f"/profiles/{profile_id}/public", headers=HEADERS)
        assert viewed.status_code == 200

    output = capsys.readouterr()
    logged = "\n".join(record.getMessage() for record in caplog.records)
    logged += output.out + output.err
    assert any(
        record.name == "app" and "profile_created" in record.getMessage()
        for record in caplog.records
    )
    canaries = (
        "Celeste Logcanary",
        "celeste.logcanary@example.test",
        "415-555-0193",
        "4155550193",
        "762-38-4109",
        "762384109",
        "888105937462",
        "582 Marble Walk",
        "Testborough",
        "Ask about the Wednesday schedule",
    )
    assert all(value not in logged for value in canaries)
