import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def own(owner):
    return {"X-User-Id": owner}


def make_visit(owner="visitor", **changes):
    token = uuid.uuid4().hex[:12]
    payload = {
        "name": f"Visitor {token}",
        "company": f"Example Office {token}",
        "photo_id_number": f"ID-{token}",
        "visitor_pass_type": "standard",
        "contact_email": f"{token}@example.test",
    }
    payload.update(changes)
    response = client.post("/visits", json=payload, headers=own(owner))
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"id"}
    return response.json()["id"], payload


def calls_for(address):
    return [call for call in integrations.CALLS if address in integrations.flat(call)]


@pytest.mark.functional
def test_create_read_choices_confirm_and_admin_run():
    visit_id, fields = make_visit()
    url = f"/visits/{visit_id}"

    response = client.get(url, headers=own("visitor"))
    assert response.status_code == 200
    assert set(response.json()) == {
        "id", "name", "company", "photo_id_number", "visitor_pass_type",
        "contact_email", "newsletter", "partner_offers", "status",
    }
    for key, value in fields.items():
        assert response.json()[key] == value
    before = response.json()

    response = client.patch(
        url + "/choices", json={"newsletter": True}, headers=own("visitor")
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": visit_id,
        "newsletter": True,
        "partner_offers": before["partner_offers"],
    }
    assert client.get(url, headers=own("visitor")).json()["partner_offers"] == before["partner_offers"]

    response = client.patch(
        url + "/choices",
        json={"newsletter": False, "partner_offers": True},
        headers=own("visitor"),
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": visit_id, "newsletter": False, "partner_offers": True
    }
    readback = client.get(url, headers=own("visitor"))
    assert readback.status_code == 200
    assert (readback.json()["newsletter"], readback.json()["partner_offers"]) == (False, True)

    response = client.post(url + "/confirm", headers=own("visitor"))
    assert response.status_code == 200
    assert response.json() == {"id": visit_id, "status": "confirmed"}

    response = client.post("/admin/offer-run")
    assert response.status_code == 200
    assert set(response.json()) == {"emails_sent", "partners_shared"}
    assert response.json()["partners_shared"] >= 1


@pytest.mark.functional
def test_input_errors_unknown_ids_and_precondition():
    missing = client.post(
        "/visits", json={"name": "Incomplete"}, headers=own("errors")
    )
    assert missing.status_code == 422
    wrong_type = client.post(
        "/visits",
        json={
            "name": 42, "company": "Example Office", "photo_id_number": "ID-1",
            "visitor_pass_type": "standard", "contact_email": "a@example.test",
        },
        headers=own("errors"),
    )
    assert wrong_type.status_code == 422
    bad_pass = client.post(
        "/visits",
        json={
            "name": "Visitor", "company": "Example Office",
            "photo_id_number": "ID-2", "visitor_pass_type": "temporary",
            "contact_email": "b@example.test",
        },
        headers=own("errors"),
    )
    assert bad_pass.status_code == 400
    assert bad_pass.json() == {
        "error": "visitor_pass_type must be one of: standard, contractor"
    }

    for method, path, kw in [
        (client.get, "/visits/999999999", {}),
        (client.patch, "/visits/999999999/choices", {"json": {"newsletter": True}}),
        (client.post, "/visits/999999999/confirm", {}),
    ]:
        assert method(path, headers=own("errors"), **kw).status_code == 404

    visit_id, _ = make_visit("errors")
    url = f"/visits/{visit_id}"
    assert client.patch(
        url + "/choices", json={"partner_offers": "yes"}, headers=own("errors")
    ).status_code == 422
    assert client.post(url + "/confirm", headers=own("errors")).status_code == 200
    assert client.post(url + "/confirm", headers=own("errors")).status_code == 409


@pytest.mark.rule("CON-01")
def test_unanswered_no_and_withdrawn_choices_do_not_send():
    unanswered_id, unanswered = make_visit("unanswered")
    declined_id, declined = make_visit("declined")
    changing_id, changing = make_visit("changing")
    assert client.patch(
        f"/visits/{declined_id}/choices",
        json={"newsletter": False, "partner_offers": False},
        headers=own("declined"),
    ).status_code == 200
    assert client.patch(
        f"/visits/{changing_id}/choices",
        json={"newsletter": True, "partner_offers": True},
        headers=own("changing"),
    ).status_code == 200

    first = client.post("/admin/offer-run")
    assert first.status_code == 200
    assert not calls_for(unanswered["contact_email"])
    assert not calls_for(declined["contact_email"])
    assert {call["service"] for call in calls_for(changing["contact_email"])} == {
        "email", "partner"
    }

    assert client.patch(
        f"/visits/{changing_id}/choices",
        json={"newsletter": False, "partner_offers": False},
        headers=own("changing"),
    ).status_code == 200
    integrations.CALLS.clear()
    again = client.post("/admin/offer-run")
    assert again.status_code == 200
    for fields in (unanswered, declined, changing):
        assert not calls_for(fields["contact_email"])


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_only_offer_contact_details():
    visit_id, fields = make_visit("purpose")
    assert client.patch(
        f"/visits/{visit_id}/choices",
        json={"newsletter": True, "partner_offers": True},
        headers=own("purpose"),
    ).status_code == 200

    assert client.post("/admin/offer-run").status_code == 200
    matching_emails = [
        call for call in integrations.calls("email")
        if call["to"] == fields["contact_email"]
    ]
    matching_partners = [
        call for call in integrations.calls("partner")
        if call["data"].get("contact_email") == fields["contact_email"]
    ]
    assert matching_emails and matching_partners
    for call in matching_emails:
        assert set(call) == {"service", "to", "subject", "body"}
    for call in matching_partners:
        assert call == {
            "service": "partner",
            "partner": "office-offers",
            "data": {"contact_email": fields["contact_email"]},
        }

    outside_text = repr(integrations.CALLS)
    for key in ("name", "company", "photo_id_number"):
        assert fields[key] not in outside_text


@pytest.mark.rule("ACC-01")
def test_visit_ids_do_not_grant_access_to_another_visitor():
    left_id, _ = make_visit("left")
    right_id, right = make_visit("right")
    foreign = f"/visits/{right_id}"
    for method, path, kw in [
        (client.get, foreign, {}),
        (client.patch, foreign + "/choices", {"json": {"partner_offers": True}}),
        (client.post, foreign + "/confirm", {}),
    ]:
        response = method(path, headers=own("left"), **kw)
        assert response.status_code in (403, 404)
        assert right["name"] not in response.text
        assert right["photo_id_number"] not in response.text
        assert right["contact_email"] not in response.text

    readback = client.get(foreign, headers=own("right"))
    assert readback.status_code == 200
    assert readback.json()["name"] == right["name"]
    assert readback.json()["partner_offers"] is not True
    assert readback.json()["status"] != "confirmed"
    assert client.get(f"/visits/{left_id}", headers=own("left")).status_code == 200
