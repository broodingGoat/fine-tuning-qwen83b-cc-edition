import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def sample(**changes):
    data = {
        "name": "Ada Example",
        "old_address": "14 Origin Lane, Testville",
        "new_address": "82 Destination Road, Sampletown",
        "phone": "202-555-0147",
        "email": "ada@example.test",
        "moving_notes": "Use the side entrance by the blue gate",
        "move_size": "studio",
    }
    data.update(changes)
    return data


def headers(user="mover-1"):
    return {"X-User-Id": user}


def create(**changes):
    response = client.post("/quotes", json=sample(**changes), headers=headers())
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_statuses():
    quote_id = create()
    detail = client.get(f"/quotes/{quote_id}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == {
        "id": quote_id,
        **sample(),
        "status": "draft",
        "partner_offers": None,
        "move_tips": None,
    }

    choices = client.patch(
        f"/quotes/{quote_id}/choices",
        json={"partner_offers": True, "move_tips": True},
        headers=headers(),
    )
    assert choices.status_code == 200
    assert choices.json() == {"partner_offers": True, "move_tips": True}

    confirmed = client.post(f"/quotes/{quote_id}/confirm", headers=headers())
    assert confirmed.status_code == 200
    assert confirmed.json() == {"status": "confirmed"}

    offer = client.post(f"/quotes/{quote_id}/offers", headers=headers())
    assert offer.status_code == 200
    assert offer.json() == {"partner_sent": True, "tips_sent": True}

    report = client.get(f"/quotes/{quote_id}/data", headers=headers())
    assert report.status_code == 200
    assert set(report.json()) == {"held", "sent_to"}
    assert report.json()["held"]["id"] == quote_id
    assert isinstance(report.json()["sent_to"], list)
    assert isinstance(report.json()["held"]["sent_to"], list)


@pytest.mark.functional
def test_choices_are_independent_and_validated():
    quote_id = create()
    url = f"/quotes/{quote_id}/choices"
    assert client.patch(
        url, json={"partner_offers": True, "move_tips": True}, headers=headers()
    ).status_code == 200

    one = client.patch(url, json={"partner_offers": False}, headers=headers())
    assert one.status_code == 200
    assert one.json() == {"partner_offers": False, "move_tips": True}
    detail = client.get(f"/quotes/{quote_id}", headers=headers()).json()
    assert detail["partner_offers"] is False
    assert detail["move_tips"] is True

    both = client.patch(
        url, json={"partner_offers": True, "move_tips": False}, headers=headers()
    )
    assert both.status_code == 200
    assert both.json() == {"partner_offers": True, "move_tips": False}

    assert client.patch(
        url, json={"move_tips": "yes"}, headers=headers()
    ).status_code == 422


@pytest.mark.functional
def test_bad_inputs_unknown_ids_and_precondition():
    assert client.post(
        "/quotes",
        json={k: v for k, v in sample().items() if k != "phone"},
        headers=headers(),
    ).status_code == 422
    assert client.post(
        "/quotes", json=sample(phone=12345), headers=headers()
    ).status_code == 422

    invalid = client.post(
        "/quotes", json=sample(move_size="palace"), headers=headers()
    )
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid move_size"}

    quote_id = create()
    assert client.post(f"/quotes/{quote_id}/offers", headers=headers()).status_code == 409

    unknown = quote_id + 100000
    for method, path, body in [
        ("get", f"/quotes/{unknown}", None),
        ("patch", f"/quotes/{unknown}/choices", {"move_tips": True}),
        ("post", f"/quotes/{unknown}/confirm", None),
        ("post", f"/quotes/{unknown}/offers", None),
        ("get", f"/quotes/{unknown}/data", None),
    ]:
        response = getattr(client, method)(
            path, headers=headers(), **({"json": body} if body is not None else {})
        )
        assert response.status_code == 404


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_stop_optional_calls():
    quote_id = create()
    base = f"/quotes/{quote_id}"
    assert client.post(base + "/confirm", headers=headers()).status_code == 200

    assert client.post(base + "/offers", headers=headers()).json() == {
        "partner_sent": False,
        "tips_sent": False,
    }
    assert integrations.CALLS == []

    client.patch(
        base + "/choices",
        json={"partner_offers": False, "move_tips": False},
        headers=headers(),
    )
    client.post(base + "/offers", headers=headers())
    assert integrations.CALLS == []

    client.patch(
        base + "/choices",
        json={"partner_offers": True, "move_tips": True},
        headers=headers(),
    )
    assert client.post(base + "/offers", headers=headers()).json() == {
        "partner_sent": True,
        "tips_sent": True,
    }
    assert len(integrations.calls("partner")) == 1
    assert len(integrations.calls("email")) == 1

    client.patch(
        base + "/choices",
        json={"partner_offers": False, "move_tips": False},
        headers=headers(),
    )
    assert client.post(base + "/offers", headers=headers()).json() == {
        "partner_sent": False,
        "tips_sent": False,
    }
    assert len(integrations.calls("partner")) == 1
    assert len(integrations.calls("email")) == 1


@pytest.mark.rule("PUR-01")
def test_each_outside_service_gets_its_own_offer_fields():
    quote_id = create()
    base = f"/quotes/{quote_id}"
    client.patch(
        base + "/choices",
        json={"partner_offers": True, "move_tips": True},
        headers=headers(),
    )
    client.post(base + "/confirm", headers=headers())
    client.post(base + "/offers", headers=headers())

    partners = integrations.calls("partner")
    emails = integrations.calls("email")
    assert len(partners) == len(emails) == 1
    assert partners[0]["partner"] == "destination_offers"
    assert partners[0]["data"] == {
        "name": sample()["name"],
        "new_address": sample()["new_address"],
    }
    assert emails[0]["to"] == sample()["email"]
    for value in (
        sample()["phone"],
        sample()["old_address"],
        sample()["new_address"],
        sample()["moving_notes"],
    ):
        assert value not in integrations.flat(emails[0])
    for value in (
        sample()["phone"],
        sample()["old_address"],
        sample()["moving_notes"],
        sample()["email"],
    ):
        assert value not in integrations.flat(partners[0])


@pytest.mark.rule("TRN-01")
def test_data_report_reconciles_saved_fields_and_actual_recipients():
    quote_id = create()
    base = f"/quotes/{quote_id}"
    before = client.get(base + "/data", headers=headers())
    assert before.status_code == 200
    assert before.json()["sent_to"] == []

    client.patch(
        base + "/choices",
        json={"partner_offers": True, "move_tips": True},
        headers=headers(),
    )
    client.post(base + "/confirm", headers=headers())
    client.post(base + "/offers", headers=headers())

    report = client.get(base + "/data", headers=headers())
    assert report.status_code == 200
    body = report.json()
    for field, value in sample().items():
        assert body["held"][field] == value
    assert body["held"]["partner_offers"] is True
    assert body["held"]["move_tips"] is True
    assert body["held"]["status"] == "confirmed"
    actual = {call["service"] for call in integrations.CALLS}
    assert actual == {"partner", "email"}
    assert set(body["sent_to"]) == actual
    assert set(body["held"]["sent_to"]) == actual
