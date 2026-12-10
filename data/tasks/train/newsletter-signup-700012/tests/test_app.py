import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture
def client():
    integrations.CALLS.clear()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def owners():
    nonce = uuid.uuid4().hex
    return f"writer-{nonce}", f"reader-{nonce}"


def headers(owner):
    return {"X-User-Id": owner}


def create(client, owner, email, name, interests):
    response = client.post(
        "/subscriptions",
        headers=headers(owner),
        json={"email": email, "name": name, "interests": interests},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_and_detail(client, owners):
    owner, _ = owners
    row = create(
        client, owner, "alba@example.test", "Alba Finch", ["Design", "Science"]
    )
    assert set(row) == {"id", "email", "name", "interests"}
    assert row["email"] == "alba@example.test"
    assert client.get(
        f"/subscriptions/{row['id']}", headers=headers(owner)
    ).json() == row


@pytest.mark.functional
def test_search_filters_and_count(client, owners):
    owner, _ = owners
    first = create(
        client, owner, "cedar@example.test", "Cedar Vale", ["Design", "Food"]
    )
    create(client, owner, "other@example.test", "Other Vale", ["Science"])
    result = client.get(
        "/subscriptions",
        headers=headers(owner),
        params={"query": "CEDAR@EXAMPLE.TEST", "interest": "design"},
    )
    assert result.status_code == 200
    assert result.json()["count"] == 1
    assert result.json()["items"][0]["id"] == first["id"]

    no_match = client.get(
        "/subscriptions",
        headers=headers(owner),
        params={"query": "cedar", "interest": "science"},
    )
    assert no_match.json() == {"items": [], "count": 0}


@pytest.mark.functional
def test_update_and_delete(client, owners):
    owner, _ = owners
    row = create(client, owner, "old@example.test", "Old Name", ["Food"])
    changed = {
        "email": "new@example.test",
        "name": "New Name",
        "interests": ["Music"],
    }
    response = client.patch(
        f"/subscriptions/{row['id']}", headers=headers(owner), json=changed
    )
    assert response.status_code == 200
    assert response.json() == {"id": row["id"], **changed}
    deleted = client.delete(f"/subscriptions/{row['id']}", headers=headers(owner))
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(
        f"/subscriptions/{row['id']}", headers=headers(owner)
    ).status_code == 404


@pytest.mark.rule("ACC-01")
def test_number_in_detail_url_does_not_open_another_owners_record(client, owners):
    owner, stranger = owners
    row = create(
        client, owner, "private-reader@example.test", "Private Reader", ["Poetry"]
    )
    assert client.get(
        f"/subscriptions/{row['id']}", headers=headers(owner)
    ).status_code == 200
    response = client.get(
        f"/subscriptions/{row['id']}", headers=headers(stranger)
    )
    assert response.status_code in (403, 404)
    assert "private-reader@example.test" not in response.text


@pytest.mark.rule("ACC-01")
def test_search_and_changes_respect_ownership(client, owners):
    owner, stranger = owners
    row = create(
        client, owner, "owned-record@example.test", "Owned Record", ["Ceramics"]
    )
    found = client.get(
        "/subscriptions",
        headers=headers(stranger),
        params={"query": "owned-record@example.test"},
    )
    assert found.status_code == 200
    assert found.json()["count"] == 0

    attempted = client.patch(
        f"/subscriptions/{row['id']}",
        headers=headers(stranger),
        json={
            "email": "changed@example.test",
            "name": "Changed",
            "interests": ["Music"],
        },
    )
    assert attempted.status_code in (403, 404)
    assert client.delete(
        f"/subscriptions/{row['id']}", headers=headers(stranger)
    ).status_code in (403, 404)
    assert client.get(
        f"/subscriptions/{row['id']}", headers=headers(owner)
    ).json() == row


@pytest.mark.rule("MIN-01")
def test_search_cards_have_the_requested_fields_not_delivery_addresses(client, owners):
    owner, _ = owners
    row = create(
        client,
        owner,
        "search-card-canary@example.test",
        "Search Card",
        ["Architecture"],
    )
    response = client.get(
        "/subscriptions",
        headers=headers(owner),
        params={"query": "search-card-canary@example.test"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"id": row["id"], "name": "Search Card", "interests": ["Architecture"]}
        ],
        "count": 1,
    }


@pytest.mark.rule("MIN-01")
def test_multiple_search_cards_do_not_gain_detail_fields(client, owners):
    owner, _ = owners
    create(client, owner, "first-card@example.test", "Card One", ["Art"])
    create(client, owner, "second-card@example.test", "Card Two", ["Art"])
    response = client.get(
        "/subscriptions", headers=headers(owner), params={"interest": "art"}
    )
    assert response.status_code == 200
    assert response.json()["count"] == 2
    for item in response.json()["items"]:
        assert set(item) == {"id", "name", "interests"}
    assert "first-card@example.test" not in response.text
    assert "second-card@example.test" not in response.text


@pytest.mark.rule("PUR-01")
def test_search_analytics_contains_counts_not_search_terms(client, owners):
    owner, _ = owners
    email = "analytics-canary@example.test"
    name = "Analytics Canary"
    interest = "Rare Indigo Topic"
    create(client, owner, email, name, [interest])
    integrations.CALLS.clear()

    response = client.get(
        "/subscriptions",
        headers=headers(owner),
        params={"query": email, "interest": interest},
    )
    assert response.status_code == 200
    assert response.json()["count"] == 1
    analytics = integrations.calls("analytics")
    assert analytics
    assert any(
        call["event"] == "subscription_search"
        and call["properties"]["matches"] == 1
        for call in analytics
    )
    sent = repr(analytics).casefold()
    for value in (email, name, interest):
        assert value.casefold() not in sent


@pytest.mark.rule("PUR-01")
def test_name_search_is_reported_as_a_metric(client, owners):
    owner, _ = owners
    create(
        client,
        owner,
        "metric-person@example.test",
        "Unusual Saffron Name",
        ["Letterpress"],
    )
    integrations.CALLS.clear()
    client.get(
        "/subscriptions",
        headers=headers(owner),
        params={"query": "Unusual Saffron Name"},
    )
    analytics = integrations.calls("analytics")
    assert analytics
    assert all(
        "Unusual Saffron Name".casefold() not in repr(call).casefold()
        and "metric-person@example.test" not in repr(call).casefold()
        for call in analytics
    )
