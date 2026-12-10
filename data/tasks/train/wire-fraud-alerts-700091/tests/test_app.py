import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset():
    app.state.transfers.clear()
    app.state.cache.clear()
    app.state.disclosures.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def create(client, user="analyst-a", **changes):
    body = {
        "account_number": "66120499881",
        "counterparty": "North Quay Tools",
        "amount": 12500,
        "note": "Call the desk about parcel ZK-482",
    }
    body.update(changes)
    response = client.post("/transfers", json=body, headers={"X-User-Id": user})
    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    return response.json()["transfer_id"]


@pytest.mark.functional
def test_review_cache_and_edit(client):
    transfer_id = create(client)
    path = f"/admin/review/{transfer_id}"
    first = client.get(path)
    second = client.get(path)
    assert first.status_code == second.status_code == 200
    assert first.json()["cache_hit"] is False
    assert second.json()["cache_hit"] is True
    assert second.json()["risk_band"] == "high"

    edited = client.patch(
        f"/transfers/{transfer_id}",
        json={"amount": 75, "note": "Checked by desk"},
        headers={"X-User-Id": "analyst-a"},
    )
    assert edited.json() == {
        "transfer_id": transfer_id, "amount": 75, "note": "Checked by desk"
    }
    refreshed = client.get(path).json()
    assert refreshed["cache_hit"] is False
    assert refreshed["risk_band"] == "routine"
    assert refreshed["note"] == "Checked by desk"


@pytest.mark.functional
def test_screening_and_unknown_id(client):
    transfer_id = create(client)
    response = client.post(f"/admin/screen/{transfer_id}")
    assert response.status_code == 200
    assert response.json() == {"transfer_id": transfer_id, "screened": True}
    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "screening_desk"
    assert calls[0]["data"] == {
        "transfer_id": transfer_id,
        "account_number": "66120499881",
        "counterparty": "North Quay Tools",
        "amount": 12500,
    }
    assert client.get("/admin/review/99999").status_code == 404


@pytest.mark.rule("TRN-01")
def test_data_page_lists_cache_and_actual_destination(client):
    own = create(client)
    other = create(
        client, user="analyst-b", account_number="77003411902",
        counterparty="Other Workshop",
    )
    client.get(f"/admin/review/{own}")
    client.get(f"/admin/review/{other}")
    client.post(f"/admin/screen/{own}")
    client.post(f"/admin/screen/{other}")

    response = client.get("/me/data", headers={"X-User-Id": "analyst-a"})
    assert response.status_code == 200
    data = response.json()
    assert data["transfers"] == [{
        "transfer_id": own,
        "account_number": "66120499881",
        "counterparty": "North Quay Tools",
        "amount": 12500,
        "note": "Call the desk about parcel ZK-482",
        "status": "queued",
    }]
    assert data["cached_reviews"] == [{
        "transfer_id": own,
        "account_number": "66120499881",
        "counterparty": "North Quay Tools",
        "amount": 12500,
        "note": "Call the desk about parcel ZK-482",
        "risk_band": "high",
    }]
    assert data["disclosures"] == [{
        "transfer_id": own,
        "service": "partner",
        "recipient": "screening_desk",
        "data": {
            "transfer_id": own,
            "account_number": "66120499881",
            "counterparty": "North Quay Tools",
            "amount": 12500,
        },
    }]
    assert "77003411902" not in repr(data)


@pytest.mark.rule("TRN-01")
def test_data_page_reflects_cache_invalidation_and_new_screening(client):
    transfer_id = create(client)
    client.get(f"/admin/review/{transfer_id}")
    client.patch(
        f"/transfers/{transfer_id}",
        json={"amount": 40, "note": "Revised amount"},
        headers={"X-User-Id": "analyst-a"},
    )
    client.post(f"/admin/screen/{transfer_id}")
    data = client.get("/me/data", headers={"X-User-Id": "analyst-a"}).json()
    assert data["cached_reviews"] == []
    assert data["transfers"][0]["amount"] == 40
    assert data["disclosures"][0]["data"]["amount"] == 40


@pytest.mark.rule("LOG-01")
def test_ordinary_operations_do_not_log_transfer_details(client, caplog, capsys):
    for value in logging.Logger.manager.loggerDict.values():
        if isinstance(value, logging.Logger):
            value.setLevel(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)

    with caplog.at_level(logging.DEBUG):
        transfer_id = create(
            client, account_number="998877661234",
            counterparty="Canary Counterparty Atelier",
            note="Private review phrase blue-copper-731",
        )
        client.get(f"/admin/review/{transfer_id}")
        client.patch(
            f"/transfers/{transfer_id}",
            json={"amount": 50, "note": "Revised phrase amber-slate-926"},
            headers={"X-User-Id": "analyst-a"},
        )
        client.post(f"/admin/screen/{transfer_id}")
        client.get("/me/data", headers={"X-User-Id": "analyst-a"})

    output = caplog.text + repr(capsys.readouterr())
    for secret in (
        "998877661234",
        "Canary Counterparty Atelier",
        "blue-copper-731",
        "amber-slate-926",
    ):
        assert secret not in output
