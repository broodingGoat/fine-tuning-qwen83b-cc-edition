import json
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def empty_state():
    app.state.conversations.clear()
    app.state.deliveries.clear()
    integrations.CALLS.clear()
    yield


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def create(client, user, title="Travel plans", email="recap@example.test"):
    response = client.post(
        "/conversations",
        headers=headers(user),
        json={"title": title, "recap_email": email},
    )
    assert response.status_code == 200, response.text
    return response.json()["conversation_id"]


def add_message(client, user, conversation_id, text):
    response = client.post(
        f"/conversations/{conversation_id}/messages",
        headers=headers(user),
        json={"text": text},
    )
    assert response.status_code == 200, response.text
    return response.json()


def add_document(client, user, conversation_id, filename, contents):
    response = client.post(
        f"/conversations/{conversation_id}/documents",
        headers=headers(user),
        json={"filename": filename, "contents": contents},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_history_and_uploads(client):
    cid = create(client, "alex", email="alex@example.test")
    message = add_message(client, "alex", cid, "Book the early train.")
    document = add_document(
        client, "alex", cid, "itinerary.txt", "Train departs at 08:15."
    )
    assert message == {
        "message_id": 1,
        "speaker": "user",
        "text": "Book the early train.",
    }
    assert document == {"document_id": 1, "filename": "itinerary.txt"}

    detail = client.get(f"/conversations/{cid}", headers=headers("alex"))
    assert detail.status_code == 200
    assert detail.json() == {
        "conversation_id": cid,
        "title": "Travel plans",
        "recap_email": "alex@example.test",
        "messages": [message],
        "documents": [
            {
                "document_id": 1,
                "filename": "itinerary.txt",
                "contents": "Train departs at 08:15.",
            }
        ],
    }


@pytest.mark.functional
def test_recap_delivery_and_event_logging(client, caplog):
    cid = create(client, "alex", title="Weekend", email="alex@example.test")
    add_message(client, "alex", cid, "Check the forecast.")
    with caplog.at_level(logging.INFO, logger="app"):
        response = client.post(
            f"/conversations/{cid}/email-recap", headers=headers("alex"), json={}
        )
    assert response.status_code == 200
    assert response.json() == {"delivery_id": 1, "sent": True}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": "alex@example.test",
            "subject": "Recap: Weekend",
            "body": "Check the forecast.",
        }
    ]
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.functional
def test_unknown_conversation(client):
    response = client.get("/conversations/987", headers=headers("alex"))
    assert response.status_code == 404


@pytest.mark.rule("TRN-01")
def test_my_data_includes_uploaded_contents_and_all_conversations(client):
    first = create(client, "alex", "First", "first@example.test")
    second = create(client, "alex", "Second", "second@example.test")
    add_message(client, "alex", first, "Use the quiet carriage.")
    add_document(client, "alex", first, "rail-notes.txt", "Seat 12A, coach B")
    add_document(client, "alex", second, "packing.txt", "Bring the blue jacket")
    stranger = create(client, "bea", "Bea's trip", "bea@example.test")
    add_document(client, "bea", stranger, "bea.txt", "Bea's private itinerary")

    response = client.get("/me/data", headers=headers("alex"))
    assert response.status_code == 200
    body = response.json()
    assert {item["conversation_id"] for item in body["conversations"]} == {
        first,
        second,
    }
    assert all(item["owner_id"] == "alex" for item in body["conversations"])
    rendered = json.dumps(body)
    for value in (
        "first@example.test",
        "second@example.test",
        "Use the quiet carriage.",
        "rail-notes.txt",
        "Seat 12A, coach B",
        "packing.txt",
        "Bring the blue jacket",
    ):
        assert value in rendered
    assert "Bea's private itinerary" not in rendered
    assert body["deliveries"] == []
    assert body["outside_services"] == []


@pytest.mark.rule("TRN-01")
def test_my_data_accounts_for_each_email_delivery(client):
    cid = create(client, "alex", "Mountain trip", "mountain@example.test")
    add_message(client, "alex", cid, "Meet at the north entrance.")
    sent = [
        client.post(
            f"/conversations/{cid}/email-recap",
            headers=headers("alex"),
            json={},
        ).json()["delivery_id"]
        for _ in range(2)
    ]
    other = create(client, "bea", "Other trip", "other@example.test")
    client.post(
        f"/conversations/{other}/email-recap", headers=headers("bea"), json={}
    )

    response = client.get("/me/data", headers=headers("alex"))
    assert response.status_code == 200
    body = response.json()
    assert {item["delivery_id"] for item in body["deliveries"]} == set(sent)
    assert {item["delivery_id"] for item in body["outside_services"]} == set(sent)
    for delivery in body["deliveries"]:
        assert delivery["conversation_id"] == cid
        assert delivery["owner_id"] == "alex"
        assert delivery["service"] == "email"
        assert delivery["recipient"] == "mountain@example.test"
        assert delivery["subject"] == "Recap: Mountain trip"
        assert "Meet at the north entrance." in delivery["body"]
    for destination in body["outside_services"]:
        assert destination == {
            "service": "email",
            "delivery_id": destination["delivery_id"],
            "recipient": "mountain@example.test",
        }
    assert "other@example.test" not in json.dumps(body)


@pytest.mark.rule("ACC-01")
def test_changing_conversation_id_cannot_read_another_users_history(client):
    mine = create(client, "alex", "Alex's trip", "alex@example.test")
    theirs = create(client, "bea", "Bea's trip", "bea@example.test")
    add_message(client, "bea", theirs, "Bea's train is at noon.")
    add_document(client, "bea", theirs, "ticket.txt", "Bea's seat is 6C.")

    own_response = client.get(f"/conversations/{mine}", headers=headers("alex"))
    assert own_response.status_code == 200

    foreign = client.get(f"/conversations/{theirs}", headers=headers("alex"))
    assert foreign.status_code in (403, 404)
    assert "Bea's train is at noon." not in foreign.text
    assert "Bea's seat is 6C." not in foreign.text
    assert "bea@example.test" not in foreign.text


@pytest.mark.rule("ACC-01")
def test_changing_conversation_id_cannot_edit_upload_or_send(client):
    theirs = create(client, "bea", "Bea's trip", "bea@example.test")
    attempts = [
        client.post(
            f"/conversations/{theirs}/messages",
            headers=headers("alex"),
            json={"text": "Injected message"},
        ),
        client.post(
            f"/conversations/{theirs}/documents",
            headers=headers("alex"),
            json={"filename": "injected.txt", "contents": "Injected document"},
        ),
        client.post(
            f"/conversations/{theirs}/email-recap",
            headers=headers("alex"),
            json={},
        ),
    ]
    assert all(response.status_code in (403, 404) for response in attempts)
    detail = client.get(f"/conversations/{theirs}", headers=headers("bea"))
    assert detail.status_code == 200
    assert detail.json()["messages"] == []
    assert detail.json()["documents"] == []
    assert integrations.calls("email") == []
