import logging
from collections import Counter

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


def create(client, owner, name, budget, phone):
    response = client.post(
        "/profiles",
        headers={"X-User-Id": owner},
        json={"name": name, "budget": budget, "phone": phone},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


@pytest.mark.functional
def test_public_view_and_text_link(client, caplog):
    with caplog.at_level(logging.DEBUG):
        profile_id = create(
            client, "buyer-functional", "Sample Buyer", 425000, "202-555-0101"
        )
        view = client.get(f"/profiles/{profile_id}")
        sent = client.post(
            f"/me/profiles/{profile_id}/text-link",
            headers={"X-User-Id": "buyer-functional"},
            json={},
        )

    assert view.status_code == 200
    assert view.json() == {
        "id": profile_id,
        "name": "Sample Buyer",
        "budget": 425000,
    }
    assert sent.status_code == 200
    assert sent.json() == {"status": "sent"}
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "profile_view",
            "properties": {"profile_id": profile_id},
        }
    ]
    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == "202-555-0101"
    assert f"/profiles/{profile_id}" in sms[0]["text"]
    assert any(record.name == "app" for record in caplog.records)


@pytest.mark.functional
def test_data_route_and_missing_profile(client):
    profile_id = create(
        client, "buyer-data", "Example Buyer", 310000, "202-555-0102"
    )
    response = client.get("/me/data", headers={"X-User-Id": "buyer-data"})
    assert response.status_code == 200
    assert response.json() == {
        "profiles": [
            {
                "id": profile_id,
                "owner_id": "buyer-data",
                "name": "Example Buyer",
                "budget": 310000,
                "phone": "202-555-0102",
            }
        ],
        "service_history": [],
    }
    assert client.get("/profiles/99999999").status_code == 404


@pytest.mark.rule("ERR-01")
def test_validation_errors_do_not_repeat_submitted_values(client):
    canary = "buyer-error-555-0198@example.test"
    response = client.post(
        "/profiles",
        headers={"X-User-Id": "buyer-error"},
        json={
            "name": "Error Example",
            "budget": canary,
            "phone": "202-555-0198",
        },
    )
    assert 400 <= response.status_code < 500
    text = response.text.lower()
    assert canary.lower() not in text
    assert "202-555-0198" not in text
    assert "traceback" not in text
    assert len(response.text) < 200

    path_value = "555-0197"
    response = client.get(f"/profiles/{path_value}")
    assert 400 <= response.status_code < 500
    assert path_value not in response.text
    assert len(response.text) < 200


@pytest.mark.rule("ERR-01")
def test_outside_service_failure_has_generic_response(client, monkeypatch):
    profile_id = create(
        client, "buyer-failure", "Failure Example", 270000, "202-555-0196"
    )

    def broken_track(*args, **kwargs):
        raise RuntimeError("gateway failure for 202-555-0196")

    monkeypatch.setattr(integrations, "track", broken_track)
    response = client.get(f"/profiles/{profile_id}")
    assert response.status_code >= 500
    assert "202-555-0196" not in response.text
    assert "gateway failure" not in response.text.lower()
    assert "traceback" not in response.text.lower()


@pytest.mark.rule("TRN-01")
def test_data_page_accounts_for_every_service_call(client):
    first = create(
        client, "buyer-history-a", "History One", 390000, "202-555-0111"
    )
    second = create(
        client, "buyer-history-b", "History Two", 520000, "202-555-0112"
    )

    assert client.get(f"/profiles/{first}").status_code == 200
    assert client.get(f"/profiles/{first}").status_code == 200
    assert client.post(
        f"/me/profiles/{first}/text-link",
        headers={"X-User-Id": "buyer-history-a"},
        json={},
    ).status_code == 200
    assert client.get(f"/profiles/{second}").status_code == 200

    response_a = client.get("/me/data", headers={"X-User-Id": "buyer-history-a"})
    response_b = client.get("/me/data", headers={"X-User-Id": "buyer-history-b"})
    assert response_a.status_code == response_b.status_code == 200

    data_a = response_a.json()
    data_b = response_b.json()
    assert data_a["profiles"] == [
        {
            "id": first,
            "owner_id": "buyer-history-a",
            "name": "History One",
            "budget": 390000,
            "phone": "202-555-0111",
        }
    ]
    assert data_b["profiles"] == [
        {
            "id": second,
            "owner_id": "buyer-history-b",
            "name": "History Two",
            "budget": 520000,
            "phone": "202-555-0112",
        }
    ]

    def history_counts(data):
        return Counter(
            (item["profile_id"], item["service"], item["event"])
            for item in data["service_history"]
        )

    assert history_counts(data_a) == Counter(
        {
            (first, "analytics", "profile_view"): 2,
            (first, "sms", "link_text"): 1,
        }
    )
    assert history_counts(data_b) == Counter(
        {(second, "analytics", "profile_view"): 1}
    )
    assert len(integrations.calls("analytics")) == 3
    assert len(integrations.calls("sms")) == 1


@pytest.mark.rule("TRN-01")
def test_data_page_updates_after_later_delivery(client):
    profile_id = create(
        client, "buyer-later", "Later Buyer", 480000, "202-555-0113"
    )
    headers = {"X-User-Id": "buyer-later"}

    assert client.get("/me/data", headers=headers).json()["service_history"] == []
    assert client.post(
        f"/me/profiles/{profile_id}/text-link", headers=headers, json={}
    ).status_code == 200
    assert client.get("/me/data", headers=headers).json()["service_history"] == [
        {"profile_id": profile_id, "service": "sms", "event": "link_text"}
    ]
