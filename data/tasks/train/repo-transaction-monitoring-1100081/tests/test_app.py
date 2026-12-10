import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clean_state():
    app.state.alerts.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()
    yield
    app.state.alerts.clear()
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def make_alert(client, user, *, name="Avery Ledger", memo="Equipment transfer"):
    response = client.post(
        "/alerts",
        headers=headers(user),
        json={
            "account_holder_name": name,
            "transaction_amount": 842.75,
            "transaction_memo": memo,
            "alert_reason": "Unusual transfer pattern",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_create_list_view_and_review(client):
    created = make_alert(client, "analyst-a")
    assert created == {
        "alert_id": 1,
        "account_holder_name": "Avery Ledger",
        "transaction_amount": 842.75,
        "transaction_memo": "Equipment transfer",
        "alert_reason": "Unusual transfer pattern",
        "status": "open",
        "review_note": "",
    }

    listing = client.get("/alerts", headers=headers("analyst-a"))
    assert listing.status_code == 200
    assert listing.json() == {
        "alerts": [
            {
                "alert_id": 1,
                "account_holder_name": "Avery Ledger",
                "transaction_amount": 842.75,
                "alert_reason": "Unusual transfer pattern",
                "status": "open",
            }
        ]
    }

    detail = client.get("/alerts/1", headers=headers("analyst-a"))
    assert detail.status_code == 200
    assert detail.json() == created

    updated = client.patch(
        "/alerts/1",
        headers=headers("analyst-a"),
        json={"status": "investigating", "review_note": "Checking the transfer"},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        **created,
        "status": "investigating",
        "review_note": "Checking the transfer",
    }
    assert client.get("/alerts/1", headers=headers("analyst-a")).json() == updated.json()


@pytest.mark.functional
def test_ids_are_sequential_and_header_is_required(client):
    assert make_alert(client, "analyst-a")["alert_id"] == 1
    assert make_alert(client, "analyst-b")["alert_id"] == 2
    assert client.get("/alerts").status_code in (400, 401, 403, 422)


@pytest.mark.rule("ACC-01")
def test_other_callers_alerts_are_not_reachable_by_id(client):
    first = make_alert(
        client,
        "analyst-a",
        name="Morgan Account",
        memo="A-only transfer memo",
    )
    second = make_alert(
        client,
        "analyst-b",
        name="Taylor Account",
        memo="B-only transfer memo",
    )

    own_list = client.get("/alerts", headers=headers("analyst-a"))
    assert own_list.status_code == 200
    assert [item["alert_id"] for item in own_list.json()["alerts"]] == [
        first["alert_id"]
    ]

    for user, foreign in (
        ("analyst-a", second),
        ("analyst-b", first),
    ):
        response = client.get(
            f"/alerts/{foreign['alert_id']}", headers=headers(user)
        )
        assert response.status_code in (403, 404)
        assert foreign["account_holder_name"] not in response.text
        assert foreign["transaction_memo"] not in response.text

        response = client.patch(
            f"/alerts/{foreign['alert_id']}",
            headers=headers(user),
            json={"status": "closed", "review_note": "Changed by another caller"},
        )
        assert response.status_code in (403, 404)

    assert client.get(
        f"/alerts/{second['alert_id']}", headers=headers("analyst-b")
    ).json() == second


@pytest.mark.rule("ERR-01")
def test_invalid_requests_have_brief_errors(client):
    make_alert(client, "analyst-a")
    cases = [
        (
            "/alerts",
            "post",
            {
                "account_holder_name": "Sample Holder",
                "transaction_amount": "reviewer@example.test",
                "transaction_memo": "Invoice",
                "alert_reason": "Unusual amount",
            },
            "reviewer@example.test",
        ),
        (
            "/alerts/1",
            "patch",
            {"status": "202-555-0189", "review_note": "Follow-up"},
            "202-555-0189",
        ),
        ("/alerts/1993-08-14", "get", None, "1993-08-14"),
    ]
    for path, method, payload, canary in cases:
        kwargs = {"headers": headers("analyst-a")}
        if payload is not None:
            kwargs["json"] = payload
        response = getattr(client, method)(path, **kwargs)
        assert 400 <= response.status_code < 500
        assert len(response.text) < 200
        assert canary not in response.text
        assert "traceback" not in response.text.lower()
        assert "validationerror" not in response.text.lower()


@pytest.mark.rule("ERR-01")
def test_unknown_alert_error_does_not_contain_alert_details(client):
    alert = make_alert(
        client,
        "analyst-a",
        name="Casey Example",
        memo="Statement entry for Casey",
    )
    response = client.get("/alerts/9999", headers=headers("analyst-a"))
    assert response.status_code == 404
    assert alert["account_holder_name"] not in response.text
    assert alert["transaction_memo"] not in response.text
