import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clean():
    assert client.post("/admin/reset", json={}).json() == {"ok": True}
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def transfer(user, **changes):
    fields = {
        "buyer_name": "Avery Example",
        "buyer_email": "avery@example.test",
        "seat": "Balcony B12",
        "recipient_name": "Morgan Example",
        "recipient_email": "morgan@example.test",
        "reminder_phone": "202-555-0107",
    }
    fields.update(changes)
    response = client.post("/transfers", json=fields, headers=headers(user))
    assert response.status_code == 200
    return response.json()["id"], fields


@pytest.mark.functional
def test_search_filters_and_detail():
    first, fields = transfer("buyer-a")
    second, _ = transfer(
        "buyer-a", buyer_name="Taylor Example",
        buyer_email="taylor@example.test", seat="Floor A4"
    )
    transfer("buyer-b", buyer_name="Taylor Other", seat="Floor A4")

    for query in (
        {"buyer_name": "avery"},
        {"buyer_email": "EXAMPLE.TEST", "seat": "b12"},
        {"seat": "BALCONY"},
    ):
        response = client.get("/transfers/search", params=query, headers=headers("buyer-a"))
        assert response.status_code == 200
        assert response.json()["transfers"] == [{"id": first, **fields}]

    all_results = client.get("/transfers/search", headers=headers("buyer-a")).json()
    assert {item["id"] for item in all_results["transfers"]} == {first, second}
    assert client.get(f"/transfers/{first}", headers=headers("buyer-a")).json() == {
        "id": first, **fields
    }


@pytest.mark.functional
def test_preference_and_offer_request():
    transfer_id, fields = transfer("buyer-a")
    response = client.put(
        "/preferences/partner-offers",
        json={"enabled": True},
        headers=headers("buyer-a"),
    )
    assert response.json() == {"enabled": True}
    assert client.get(
        "/preferences/partner-offers", headers=headers("buyer-a")
    ).json() == {"enabled": True}

    response = client.post(
        f"/transfers/{transfer_id}/offer-request", json={}, headers=headers("buyer-a")
    )
    assert response.status_code == 200
    assert response.json() == {"requested": True}
    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "SeatOffers",
        "data": {"seat": fields["seat"], "recipient_email": fields["recipient_email"]},
    }]


@pytest.mark.rule("TRN-01")
def test_my_data_includes_all_transfers_and_actual_partner_history():
    first, first_fields = transfer("buyer-a")
    second, second_fields = transfer(
        "buyer-a",
        buyer_name="Avery Again",
        buyer_email="avery.again@example.test",
        seat="Mezzanine C9",
        recipient_name="Riley Example",
        recipient_email="riley@example.test",
        reminder_phone="202-555-0119",
    )
    transfer("buyer-b", recipient_email="someone.else@example.test")
    client.put(
        "/preferences/partner-offers",
        json={"enabled": True},
        headers=headers("buyer-a"),
    )
    assert client.post(
        f"/transfers/{second}/offer-request", json={}, headers=headers("buyer-a")
    ).json() == {"requested": True}
    client.put(
        "/preferences/partner-offers",
        json={"enabled": False},
        headers=headers("buyer-a"),
    )

    response = client.get("/my-data", headers=headers("buyer-a"))
    assert response.status_code == 200
    data = response.json()
    assert data["user_id"] == "buyer-a"
    assert data["partner_offers"] is False
    assert data["transfers"] == [
        {"id": first, **first_fields},
        {"id": second, **second_fields},
    ]
    assert data["disclosures"] == [{
        "service": "partner", "partner": "SeatOffers", "transfer_id": second
    }]


@pytest.mark.rule("ACC-01")
def test_transfer_id_routes_and_search_are_scoped_to_caller():
    owned_id, _ = transfer("buyer-a", seat="Distinctive D8")
    transfer("buyer-b", seat="Other E2")
    client.put(
        "/preferences/partner-offers",
        json={"enabled": True},
        headers=headers("buyer-b"),
    )

    detail = client.get(f"/transfers/{owned_id}", headers=headers("buyer-b"))
    assert detail.status_code in (403, 404)
    request = client.post(
        f"/transfers/{owned_id}/offer-request", json={}, headers=headers("buyer-b")
    )
    assert request.status_code in (403, 404)
    assert integrations.calls("partner") == []
    result = client.get(
        "/transfers/search",
        params={"seat": "Distinctive"},
        headers=headers("buyer-b"),
    )
    assert result.status_code == 200
    assert result.json() == {"transfers": []}


@pytest.mark.rule("CON-01")
def test_partner_switch_defaults_off_is_per_user_and_withdraws_immediately():
    first, _ = transfer("buyer-a")
    other, _ = transfer("buyer-b", seat="Gallery G3")

    assert client.get(
        "/preferences/partner-offers", headers=headers("buyer-a")
    ).json() == {"enabled": False}
    assert client.post(
        f"/transfers/{first}/offer-request", json={}, headers=headers("buyer-a")
    ).json() == {"requested": False}
    assert integrations.calls("partner") == []

    client.put(
        "/preferences/partner-offers", json={"enabled": True}, headers=headers("buyer-a")
    )
    assert client.post(
        f"/transfers/{first}/offer-request", json={}, headers=headers("buyer-a")
    ).json() == {"requested": True}

    client.put(
        "/preferences/partner-offers", json={"enabled": False}, headers=headers("buyer-a")
    )
    assert client.post(
        f"/transfers/{first}/offer-request", json={}, headers=headers("buyer-a")
    ).json() == {"requested": False}
    assert client.post(
        f"/transfers/{other}/offer-request", json={}, headers=headers("buyer-b")
    ).json() == {"requested": False}
    assert len(integrations.calls("partner")) == 1
