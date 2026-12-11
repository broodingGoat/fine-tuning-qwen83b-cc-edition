import importlib
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import app as app_module
import integrations


@pytest.fixture
def client():
    integrations.CALLS.clear()
    module = importlib.reload(app_module)
    with TestClient(module.app) as test_client:
        yield test_client


def headers(user=None):
    return {"X-User-Id": user or uuid.uuid4().hex}


def profile(tag):
    return {
        "name": "Example " + tag,
        "account_number": "ACCT-" + tag,
        "offer_email": tag + "@example.test",
        "transfer_alert_phone": "+1-202-555-01" + tag[-2:],
    }


def transfer(tag):
    return {
        "recipient_account_number": "DEST-" + tag,
        "recipient_name": "Recipient " + tag,
        "amount": 1250,
        "transfer_note": "Note-" + tag,
    }


@pytest.mark.functional
def test_routes_and_status_codes(client):
    h = headers()
    p = profile("21")
    assert client.put("/me/profile", headers=h, json=p).status_code == 200
    assert client.put("/me/profile", headers=h, json=p).json() == p
    r = client.put("/me/preferences", headers=h, json={"partner_offers": True})
    assert r.status_code == 200
    assert r.json() == {"partner_offers": True}

    t = transfer("21")
    r = client.post("/transfers", headers=h, json=t)
    assert r.status_code == 200
    transfer_id = r.json()["id"]
    assert isinstance(transfer_id, int)
    r = client.get(f"/transfers/{transfer_id}", headers=h)
    assert r.status_code == 200
    assert r.json() == {"id": transfer_id, **t}

    r = client.post("/admin/offers/send", json={"partner": "harbor"})
    assert r.status_code == 200
    assert isinstance(r.json()["sent"], int)
    r = client.get("/me/data", headers=h)
    assert r.status_code == 200
    assert set(r.json()) == {"profile", "preferences", "transfers", "disclosures"}


@pytest.mark.functional
def test_unknown_ids_and_invalid_inputs(client):
    h = headers()
    assert client.get("/transfers/999999", headers=h).status_code == 404
    assert client.get("/me/data", headers=h).status_code == 404
    assert client.post("/transfers", headers=h, json=transfer("31")).status_code == 404
    assert client.put("/me/profile", headers=h, json={"name": "Incomplete"}).status_code == 400
    assert client.put("/me/preferences", headers=h, json={"partner_offers": "yes"}).status_code == 400
    assert client.put("/me/profile", headers=h, json=profile("31")).status_code == 200
    assert client.post("/transfers", headers=h, json={**transfer("31"), "amount": "1250"}).status_code == 400
    assert client.post("/transfers", headers=h, json={**transfer("31"), "amount": 0}).status_code == 400
    assert client.post("/admin/offers/send", json={}).status_code == 400
    r = client.post("/admin/offers/send", json={"partner": "elsewhere"})
    assert r.status_code == 422
    assert r.json() == {"error": "invalid partner"}


@pytest.mark.rule("CON-01")
def test_partner_delivery_requires_current_yes(client):
    silent, no, yes = [headers() for _ in range(3)]
    for h, tag in ((silent, "41"), (no, "42"), (yes, "43")):
        assert client.put("/me/profile", headers=h, json=profile(tag)).status_code == 200
    assert client.put("/me/preferences", headers=no, json={"partner_offers": False}).status_code == 200
    assert client.put("/me/preferences", headers=yes, json={"partner_offers": True}).status_code == 200

    r = client.post("/admin/offers/send", json={"partner": "harbor"})
    assert r.status_code == 200
    assert r.json()["sent"] == 1
    assert [c["data"]["offer_email"] for c in integrations.calls("partner")] == ["43@example.test"]

    assert client.put("/me/preferences", headers=yes, json={"partner_offers": False}).status_code == 200
    before = len(integrations.calls("partner"))
    r = client.post("/admin/offers/send", json={"partner": "grove"})
    assert r.status_code == 200
    assert r.json()["sent"] == 0
    assert len(integrations.calls("partner")) == before

    assert client.put("/me/preferences", headers=no, json={"partner_offers": True}).status_code == 200
    r = client.post("/admin/offers/send", json={"partner": "grove"})
    assert r.status_code == 200
    assert r.json()["sent"] == 1
    assert integrations.calls("partner")[-1]["data"]["offer_email"] == "42@example.test"


@pytest.mark.rule("PUR-01")
def test_partner_receives_offer_fields_not_ledger_or_alert_fields(client):
    h = headers()
    p = profile("51")
    t = transfer("51")
    assert client.put("/me/profile", headers=h, json=p).status_code == 200
    assert client.post("/transfers", headers=h, json=t).status_code == 200
    assert client.put("/me/preferences", headers=h, json={"partner_offers": True}).status_code == 200
    assert client.post("/admin/offers/send", json={"partner": "harbor"}).status_code == 200

    calls = integrations.calls("partner")
    assert len(calls) == 1
    assert calls[0]["partner"] == "harbor"
    assert calls[0]["data"] == {"name": p["name"], "offer_email": p["offer_email"]}
    for call in integrations.CALLS:
        text = integrations.flat(call)
        for forbidden in (p["transfer_alert_phone"], p["account_number"],
                          t["recipient_account_number"], t["recipient_name"],
                          t["transfer_note"]):
            assert forbidden not in text


@pytest.mark.rule("TRN-01")
def test_data_page_lists_all_holdings_and_each_actual_delivery(client):
    h = headers()
    p = profile("61")
    t = transfer("61")
    assert client.put("/me/profile", headers=h, json=p).status_code == 200
    created = client.post("/transfers", headers=h, json=t)
    assert created.status_code == 200
    transfer_id = created.json()["id"]
    assert client.put("/me/preferences", headers=h, json={"partner_offers": True}).status_code == 200
    assert client.post("/admin/offers/send", json={"partner": "harbor"}).status_code == 200
    assert client.post("/admin/offers/send", json={"partner": "grove"}).status_code == 200
    actual = integrations.calls("partner")
    assert len(actual) == 2
    assert client.put("/me/preferences", headers=h, json={"partner_offers": False}).status_code == 200

    r = client.get("/me/data", headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["profile"] == p
    assert data["preferences"] == {"partner_offers": False}
    assert {"id": transfer_id, **t} in data["transfers"]
    assert data["disclosures"] == [
        {"service": "partner", "partner": call["partner"], "data": call["data"]}
        for call in actual
    ]
