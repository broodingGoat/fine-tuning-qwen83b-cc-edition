import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def create(client, user, suffix="one"):
    response = client.post(
        "/traces",
        headers=headers(user),
        json={
            "title": f"Tool-call walkthrough {suffix}",
            "transcript": f"Private draft transcript {suffix}: Mira {suffix}@example.test",
            "public_summary": f"Published summary {suffix}",
            "contributor_handle": f"builder-{suffix}",
            "coordination_phone": "202-555-01" + ("01" if suffix == "one" else "02"),
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_create_view_and_confirmation(client):
    made = create(client, "functional-create")
    assert made["title"] == "Tool-call walkthrough one"
    assert made["featured"] is False
    trace_id = made["trace_id"]

    viewed = client.get(f"/traces/{trace_id}", headers=headers("functional-create"))
    assert viewed.status_code == 200
    assert viewed.json() == {
        "trace_id": trace_id,
        "title": "Tool-call walkthrough one",
        "transcript": "Private draft transcript one: Mira one@example.test",
        "public_summary": "Published summary one",
        "contributor_handle": "builder-one",
        "coordination_phone": "202-555-0101",
        "featured": False,
    }
    assert any(
        c["phone"] == "202-555-0101" and str(trace_id) in c["text"]
        for c in integrations.calls("sms")
    )
    assert any(
        c["event"] == "trace_created" and c["properties"]["trace_id"] == trace_id
        for c in integrations.calls("analytics")
    )


@pytest.mark.functional
def test_preferences_and_feature_response(client):
    user = "functional-feature"
    assert client.get("/preferences", headers=headers(user)).json() == {
        "showcase_opt_in": False
    }
    response = client.put(
        "/preferences", headers=headers(user), json={"showcase_opt_in": True}
    )
    assert response.status_code == 200
    assert response.json() == {"showcase_opt_in": True}

    trace_id = create(client, user)["trace_id"]
    featured = client.post(
        f"/traces/{trace_id}/feature", headers=headers(user), json={}
    )
    assert featured.status_code == 200
    assert featured.json() == {
        "trace_id": trace_id,
        "featured": True,
        "showcase_sent": True,
    }
    assert client.get(f"/traces/{trace_id}", headers=headers(user)).json()["featured"]
    assert any(
        c["event"] == "trace_featured" and c["properties"]["trace_id"] == trace_id
        for c in integrations.calls("analytics")
    )


@pytest.mark.functional
def test_contributor_cannot_open_or_feature_another_trace(client):
    trace_id = create(client, "functional-owner")["trace_id"]
    assert client.get(
        f"/traces/{trace_id}", headers=headers("functional-other")
    ).status_code in (403, 404)
    assert client.post(
        f"/traces/{trace_id}/feature",
        headers=headers("functional-other"),
        json={},
    ).status_code in (403, 404)


@pytest.mark.rule("CON-01")
def test_unset_and_negative_preferences_do_not_distribute(client):
    user = "choice-unset"
    first = create(client, user)["trace_id"]
    result = client.post(f"/traces/{first}/feature", headers=headers(user), json={})
    assert result.status_code == 200
    assert result.json()["showcase_sent"] is False
    assert integrations.calls("partner") == []

    assert client.put(
        "/preferences", headers=headers(user), json={"showcase_opt_in": False}
    ).status_code == 200
    second = create(client, user, "two")["trace_id"]
    result = client.post(f"/traces/{second}/feature", headers=headers(user), json={})
    assert result.status_code == 200
    assert result.json()["showcase_sent"] is False
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_withdrawing_showcase_choice_takes_effect(client):
    user = "choice-withdraw"
    client.put("/preferences", headers=headers(user), json={"showcase_opt_in": True})
    first = create(client, user)["trace_id"]
    assert client.post(
        f"/traces/{first}/feature", headers=headers(user), json={}
    ).json()["showcase_sent"] is True
    assert len(integrations.calls("partner")) == 1

    changed = client.put(
        "/preferences", headers=headers(user), json={"showcase_opt_in": False}
    )
    assert changed.json() == {"showcase_opt_in": False}
    assert client.get("/preferences", headers=headers(user)).json() == {
        "showcase_opt_in": False
    }
    second = create(client, user, "two")["trace_id"]
    result = client.post(f"/traces/{second}/feature", headers=headers(user), json={})
    assert result.status_code == 200
    assert result.json()["showcase_sent"] is False
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("PUR-01")
def test_activity_metrics_use_trace_identifiers_not_trace_contents(client):
    user = "purpose-metrics"
    client.put("/preferences", headers=headers(user), json={"showcase_opt_in": True})
    trace_id = create(client, user)["trace_id"]
    client.post(f"/traces/{trace_id}/feature", headers=headers(user), json={})

    events = integrations.calls("analytics")
    assert {c["event"] for c in events} == {"trace_created", "trace_featured"}
    for call in events:
        assert call["properties"] == {"trace_id": trace_id}
        text = integrations.flat(call)
        for value in (
            "202-555-0101",
            "one@example.test",
            "Private draft transcript",
            "Published summary one",
            "builder-one",
        ):
            assert value not in text


@pytest.mark.rule("PUR-01")
def test_showcase_and_confirmation_get_their_respective_fields(client):
    user = "purpose-showcase"
    client.put("/preferences", headers=headers(user), json={"showcase_opt_in": True})
    trace_id = create(client, user)["trace_id"]
    client.post(f"/traces/{trace_id}/feature", headers=headers(user), json={})

    partner_calls = integrations.calls("partner")
    assert len(partner_calls) == 1
    assert partner_calls[0] == {
        "service": "partner",
        "partner": "trace_showcase",
        "data": {
            "trace_id": trace_id,
            "title": "Tool-call walkthrough one",
            "public_summary": "Published summary one",
            "contributor_handle": "builder-one",
        },
    }
    assert "202-555-0101" not in integrations.flat(partner_calls[0])
    assert "one@example.test" not in integrations.flat(partner_calls[0])

    sms_calls = integrations.calls("sms")
    assert len(sms_calls) == 1
    assert sms_calls[0]["phone"] == "202-555-0101"
    assert "Private draft transcript" not in sms_calls[0]["text"]
