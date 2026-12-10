import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def identity():
    return f"customer-{uuid.uuid4().hex}"


def headers(user):
    return {"X-User-Id": user}


def import_order(user, *, name="Alex Example", vin="1FAFP404X1F123456",
                 phone="202-555-0142", note="Replace front brake pads"):
    row = {
        "user_id": user,
        "owner_name": name,
        "vin": vin,
        "phone": phone,
        "job_note": note,
    }
    response = client.post("/admin/import", json={"orders": [row]})
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 1
    return response.json()["order_ids"][0], row


@pytest.mark.functional
def test_import_and_customer_views():
    user, other = identity(), identity()
    order_id, row = import_order(user)
    import_order(other, name="Blair Example", phone="202-555-0168")

    listing = client.get("/orders", headers=headers(user))
    assert listing.status_code == 200
    assert listing.json() == {
        "orders": [{
            "id": order_id,
            "owner_name": row["owner_name"],
            "vin": row["vin"],
            "job_note": row["job_note"],
        }]
    }

    summary = client.get("/me/data", headers=headers(user))
    assert summary.status_code == 200
    assert summary.json() == {
        "orders": [{"id": order_id, "owner_name": row["owner_name"],
                    "vin": row["vin"], "phone": row["phone"],
                    "job_note": row["job_note"]}],
        "partner_offers": False,
        "sent_to": [],
    }


@pytest.mark.functional
def test_enabled_quote_request():
    user = identity()
    order_id, row = import_order(user)
    assert client.put("/orders/preferences", headers=headers(user),
                      json={"partner_offers": True}).json() == {
                          "partner_offers": True
                      }
    assert client.get("/orders/preferences", headers=headers(user)).json() == {
        "partner_offers": True
    }
    response = client.post("/orders/offers", headers=headers(user),
                           json={"order_id": order_id})
    assert response.status_code == 200
    assert response.json() == {"shared": True}
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "parts_offers",
        "data": {"owner_name": row["owner_name"], "vin": row["vin"]},
    }]


@pytest.mark.rule("CON-01")
def test_no_answer_and_withdrawal_stop_quote_requests():
    user = identity()
    order_id, _ = import_order(user)
    assert client.get("/orders/preferences", headers=headers(user)).json() == {
        "partner_offers": False
    }
    assert client.post("/orders/offers", headers=headers(user),
                       json={"order_id": order_id}).json() == {"shared": False}
    assert integrations.calls("partner") == []

    client.put("/orders/preferences", headers=headers(user),
               json={"partner_offers": True})
    assert client.post("/orders/offers", headers=headers(user),
                       json={"order_id": order_id}).json() == {"shared": True}
    assert len(integrations.calls("partner")) == 1

    assert client.put("/orders/preferences", headers=headers(user),
                      json={"partner_offers": False}).json() == {
                          "partner_offers": False
                      }
    assert client.get("/orders/preferences", headers=headers(user)).json() == {
        "partner_offers": False
    }
    assert client.post("/orders/offers", headers=headers(user),
                       json={"order_id": order_id}).json() == {"shared": False}
    assert len(integrations.calls("partner")) == 1


@pytest.mark.rule("TRN-01")
def test_summary_accounts_for_details_and_actual_partner_requests():
    user, other = identity(), identity()
    first, first_row = import_order(
        user, name="Casey Example", phone="202-555-0133",
        note="Check intermittent starter")
    second, second_row = import_order(
        user, name="Casey Example", vin="2T1BR32E54C123456",
        phone="202-555-0177", note="Replace cabin filter")
    import_order(other, name="Drew Example", phone="202-555-0192")

    client.put("/orders/preferences", headers=headers(user),
               json={"partner_offers": True})
    assert client.post("/orders/offers", headers=headers(user),
                       json={"order_id": second}).json() == {"shared": True}
    assert client.post("/orders/offers", headers=headers(user),
                       json={"order_id": first}).json() == {"shared": True}

    summary = client.get("/me/data", headers=headers(user))
    assert summary.status_code == 200
    data = summary.json()
    assert data["partner_offers"] is True
    assert data["orders"] == [
        {"id": order_id, "owner_name": row["owner_name"],
         "vin": row["vin"], "phone": row["phone"],
         "job_note": row["job_note"]}
        for order_id, row in ((first, first_row), (second, second_row))
    ]
    assert data["sent_to"] == ["parts_offers"]
    assert client.get("/me/data", headers=headers(other)).json()["sent_to"] == []


@pytest.mark.rule("ERR-01")
def test_bad_import_and_unknown_order_have_unrevealing_errors():
    marker = "Morgan-202-555-0189-1HGCM82633A654321"
    bad = client.post("/admin/import", json={"orders": [{
        "user_id": identity(),
        "owner_name": marker,
        "vin": "",
        "phone": "202-555-0189",
        "job_note": "Inspect transmission",
    }]})
    assert 400 <= bad.status_code < 500
    text = bad.text.lower()
    assert marker.lower() not in text
    assert "202-555-0189" not in text
    assert "traceback" not in text
    assert "exception" not in text

    unknown = client.post("/orders/offers", headers=headers(identity()),
                          json={"order_id": 999999999})
    assert 400 <= unknown.status_code < 500
    assert marker not in unknown.text
    assert "traceback" not in unknown.text.lower()
