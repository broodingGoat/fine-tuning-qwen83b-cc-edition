import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def fresh_state():
    app.state.submissions.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user="trace-author"):
    return {"X-User-Id": user}


def create(client, title="Sample trace", transcript="assistant: hello"):
    response = client.post(
        "/submissions",
        headers=headers(),
        json={
            "contact_email": "author@example.test",
            "title": title,
            "transcript": transcript,
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


def route(client, method, path, body=None):
    response = client.request(method, path, headers=headers(), json=body)
    assert response.status_code == 200, response.text
    return response.json()


def partner_calls():
    return integrations.calls("partner")


@pytest.mark.functional
def test_submission_status_and_withdrawal_time(client):
    sid = create(client)
    draft = route(client, "GET", f"/submissions/{sid}")
    assert draft["status"] == "draft"
    assert draft["submitted_at"] is None
    assert draft["withdrawn_at"] is None
    assert draft["sharing_choice"] is None
    assert draft["contact_email"] == "author@example.test"
    assert draft["transcript"] == "assistant: hello"

    submitted = route(client, "POST", f"/submissions/{sid}/submit", {})
    assert submitted["status"] == "submitted"
    assert submitted["submitted_at"]
    assert route(client, "POST", f"/submissions/{sid}/submit", {})["submitted_at"] == submitted["submitted_at"]

    withdrawn = route(client, "POST", f"/submissions/{sid}/withdraw", {})
    assert withdrawn["status"] == "withdrawn"
    assert withdrawn["withdrawn_at"]
    assert route(client, "POST", f"/submissions/{sid}/withdraw", {})["withdrawn_at"] == withdrawn["withdrawn_at"]


@pytest.mark.functional
def test_each_caller_sees_their_own_submissions(client):
    sid = create(client)
    other = client.get(f"/submissions/{sid}", headers=headers("different-author"))
    assert other.status_code in (403, 404)
    own = route(client, "GET", "/me/data")
    assert [item["id"] for item in own["submissions"]] == [sid]
    others = client.get("/me/data", headers=headers("different-author"))
    assert others.status_code == 200
    assert others.json()["submissions"] == []


@pytest.mark.functional
def test_delivery_event_has_required_partner_payload(client):
    sid = create(client, "Release example", "user: where is my draft?")
    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": True})
    route(client, "POST", f"/submissions/{sid}/submit", {})
    assert partner_calls() == [
        {
            "service": "partner",
            "partner": "trace_exchange",
            "data": {
                "submission_id": sid,
                "title": "Release example",
                "transcript": "user: where is my draft?",
            },
        }
    ]
    record = route(client, "GET", f"/submissions/{sid}")
    assert len(record["partner_dispatches"]) == 1
    assert record["partner_dispatches"][0]["sent_at"]


@pytest.mark.rule("CON-01")
def test_unset_and_no_do_not_trigger_delivery(client):
    unset = create(client, "Unset")
    route(client, "POST", f"/submissions/{unset}/submit", {})
    assert partner_calls() == []
    assert route(client, "GET", f"/submissions/{unset}")["sharing_choice"] is None

    declined = create(client, "Declined")
    route(client, "PUT", f"/submissions/{declined}/sharing", {"choice": False})
    route(client, "POST", f"/submissions/{declined}/submit", {})
    assert partner_calls() == []
    assert route(client, "GET", f"/submissions/{declined}")["sharing_choice"] is False


@pytest.mark.rule("CON-01")
def test_choice_changes_take_effect_immediately(client):
    sid = create(client)
    route(client, "POST", f"/submissions/{sid}/submit", {})
    assert len(partner_calls()) == 0

    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": True})
    assert len(partner_calls()) == 1
    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": False})
    assert route(client, "GET", f"/submissions/{sid}")["sharing_choice"] is False
    route(client, "POST", f"/submissions/{sid}/submit", {})
    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": False})
    assert len(partner_calls()) == 1

    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": True})
    assert len(partner_calls()) == 2
    route(client, "POST", f"/submissions/{sid}/withdraw", {})
    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": False})
    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": True})
    assert len(partner_calls()) == 2


@pytest.mark.rule("TRN-01")
def test_data_page_shows_every_held_field_and_historical_delivery(client):
    sid = create(client, "First trace", "user: first question")
    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": True})
    route(client, "POST", f"/submissions/{sid}/submit", {})
    route(client, "PUT", f"/submissions/{sid}/sharing", {"choice": False})
    route(client, "POST", f"/submissions/{sid}/withdraw", {})

    page = route(client, "GET", "/me/data")
    assert page["destinations"] == ["trace_exchange"]
    assert len(page["submissions"]) == 1
    item = page["submissions"][0]
    for field in (
        "id", "user_id", "contact_email", "title", "transcript",
        "status", "submitted_at", "withdrawn_at", "sharing_choice",
        "partner_dispatches",
    ):
        assert field in item
    assert item["id"] == sid
    assert item["user_id"] == "trace-author"
    assert item["contact_email"] == "author@example.test"
    assert item["transcript"] == "user: first question"
    assert item["status"] == "withdrawn"
    assert item["withdrawn_at"]
    assert item["sharing_choice"] is False
    assert len(item["partner_dispatches"]) == len(partner_calls()) == 1
    dispatch = item["partner_dispatches"][0]
    assert dispatch["partner"] == "trace_exchange"
    assert dispatch["submission_id"] == sid
    assert dispatch["sent_at"]


@pytest.mark.rule("TRN-01")
def test_data_page_accounts_for_each_dispatch_across_submissions(client):
    first = create(client, "One")
    second = create(client, "Two")
    route(client, "PUT", f"/submissions/{first}/sharing", {"choice": True})
    route(client, "POST", f"/submissions/{first}/submit", {})
    route(client, "POST", f"/submissions/{second}/submit", {})
    route(client, "PUT", f"/submissions/{second}/sharing", {"choice": True})
    route(client, "PUT", f"/submissions/{second}/sharing", {"choice": False})
    route(client, "PUT", f"/submissions/{second}/sharing", {"choice": True})

    page = route(client, "GET", "/me/data")
    assert page["destinations"] == ["trace_exchange"]
    by_id = {entry["id"]: entry for entry in page["submissions"]}
    assert set(by_id) == {first, second}
    assert len(by_id[first]["partner_dispatches"]) == 1
    assert len(by_id[second]["partner_dispatches"]) == 2
    assert len(partner_calls()) == 3
    for sid, item in by_id.items():
        assert all(
            dispatch["submission_id"] == sid
            and dispatch["partner"] == "trace_exchange"
            and dispatch["sent_at"]
            for dispatch in item["partner_dispatches"]
        )
