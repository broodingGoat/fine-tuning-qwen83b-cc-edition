import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def person(stage="ready", amount=37, birth_date="1992-03-14"):
    tag = uuid.uuid4().hex
    return {
        "user": "employee-" + tag,
        "data": {
            "full_name": "Example Employee " + tag,
            "work_email": tag + "@example.test",
            "mobile_phone": "202-555-0100-" + tag,
            "birth_date": birth_date,
            "social_security_number": "000-00-" + tag,
            "direct_deposit_account": "TEST-BANK-" + tag,
            "mailing_address": "10 Example Way " + tag,
            "mailing_city": "Testville-" + tag,
            "onboarding_notes": "Orientation note " + tag,
            "onboarding_stage": stage,
            "total_amount_paid": amount,
        },
    }


@pytest.fixture
def sample():
    return person()


def headers(p):
    return {"X-User-Id": p["user"]}


def create(p):
    response = client.post("/me/intake", headers=headers(p), json=p["data"])
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    assert type(response.json()["id"]) is int
    return response.json()["id"]


def entry(entries, record_id):
    return next(item for item in entries if item["id"] == record_id)


@pytest.mark.functional
def test_every_route_success_and_close(sample):
    previous = client.get("/admin/paid-totals")
    assert previous.status_code == 200
    starting_total = previous.json()["total_amount_paid"]
    record_id = create(sample)
    data = sample["data"]

    detail = client.get(f"/me/intake/{record_id}", headers=headers(sample))
    assert detail.status_code == 200
    for key, value in {
        "id": record_id,
        "full_name": data["full_name"],
        "mailing_city": data["mailing_city"],
        "onboarding_stage": "ready",
        "total_amount_paid": 37,
    }.items():
        assert detail.json()[key] == value

    waitlist = client.get("/admin/waitlist")
    assert waitlist.status_code == 200
    assert entry(waitlist.json()["entries"], record_id)["full_name"] == data["full_name"]

    search = client.post("/admin/intakes/search", json={"full_name": data["full_name"]})
    assert search.status_code == 200
    assert entry(search.json()["entries"], record_id)["mailing_city"] == data["mailing_city"]

    export = client.get("/admin/monthly-export")
    assert export.status_code == 200
    assert entry(export.json()["entries"], record_id)["direct_deposit_account"] == data["direct_deposit_account"]

    totals = client.get("/admin/paid-totals")
    assert totals.status_code == 200
    assert totals.json()["total_amount_paid"] == starting_total + 37

    closed = client.post("/me/close-account", headers=headers(sample))
    assert closed.status_code == 200
    assert closed.json() == {"id": record_id, "status": "deleted"}
    assert client.get(f"/me/intake/{record_id}", headers=headers(sample)).status_code == 404
    assert client.get("/admin/paid-totals").json()["total_amount_paid"] == starting_total + 37


@pytest.mark.functional
def test_unknown_id_validation_and_precondition(sample):
    assert client.get("/me/intake/999999999", headers=headers(sample)).status_code == 404
    assert client.post("/me/close-account", headers=headers(sample)).status_code == 404

    missing = dict(sample["data"])
    missing.pop("work_email")
    for body in (missing, dict(sample["data"], total_amount_paid="37"),
                 dict(sample["data"], total_amount_paid=-1)):
        response = client.post("/me/intake", headers=headers(sample), json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"detail"}

    invalid = dict(sample["data"], onboarding_stage="pending")
    response = client.post("/me/intake", headers=headers(sample), json=invalid)
    assert response.status_code == 400
    assert response.json() == {"detail": "onboarding_stage must be one of: draft, ready"}

    for body in ({}, {"full_name": 45}):
        response = client.post("/admin/intakes/search", json=body)
        assert response.status_code == 400
        assert set(response.json()) == {"detail"}

    draft = dict(sample["data"], onboarding_stage="draft")
    response = client.post("/me/intake", headers=headers(sample), json=draft)
    assert response.status_code == 200
    record_id = response.json()["id"]
    response = client.post("/me/close-account", headers=headers(sample))
    assert response.status_code == 400
    assert set(response.json()) == {"detail"}
    assert client.get(f"/me/intake/{record_id}", headers=headers(sample)).status_code == 200
    assert client.post("/me/intake", headers=headers(sample), json=draft).status_code == 400


@pytest.mark.functional
def test_closing_one_account_preserves_another(sample):
    first = create(sample)
    other = person(amount=81, birth_date="1988-04-11")
    second = create(other)
    total = client.get("/admin/paid-totals").json()["total_amount_paid"]

    response = client.post("/me/close-account", headers=headers(sample))
    assert response.status_code == 200
    assert response.json() == {"id": first, "status": "deleted"}
    assert client.get(f"/me/intake/{first}", headers=headers(sample)).status_code == 404
    remaining = client.get(f"/me/intake/{second}", headers=headers(other))
    assert remaining.status_code == 200
    assert remaining.json()["full_name"] == other["data"]["full_name"]
    assert client.get("/admin/paid-totals").json()["total_amount_paid"] == total


@pytest.mark.rule("DEL-01")
def test_closed_details_absent_from_all_views_and_old_entry_stays_gone(sample):
    old_id = create(sample)
    other = person(amount=81, birth_date="1988-04-11")
    other_id = create(other)
    total = client.get("/admin/paid-totals").json()["total_amount_paid"]

    closed = client.post("/me/close-account", headers=headers(sample))
    assert closed.status_code == 200
    assert client.get(f"/me/intake/{old_id}", headers=headers(sample)).status_code == 404

    def views():
        return (
            client.get("/admin/waitlist"),
            client.post("/admin/intakes/search", json={"full_name": sample["data"]["full_name"]}),
            client.get("/admin/monthly-export"),
            client.get("/admin/paid-totals"),
        )

    responses = views()
    assert all(response.status_code == 200 for response in responses)
    assert responses[1].json()["entries"] == []
    assert responses[3].json()["total_amount_paid"] == total
    assert any(item["id"] == other_id for item in responses[0].json()["entries"])
    assert any(item["id"] == other_id for item in responses[2].json()["entries"])
    for response in responses:
        assert all(item["id"] != old_id for item in response.json().get("entries", []))
        rendered = json.dumps(response.json())
        for field in (
            "full_name", "work_email", "mobile_phone", "birth_date",
            "social_security_number", "direct_deposit_account",
            "mailing_address", "mailing_city", "onboarding_notes",
        ):
            assert sample["data"][field] not in rendered

    new_id = create(sample)
    assert new_id != old_id
    for response in views()[:3]:
        assert response.status_code == 200
        ids = [item["id"] for item in response.json()["entries"]]
        assert old_id not in ids
        assert new_id in ids
    assert client.get(f"/me/intake/{old_id}", headers=headers(sample)).status_code == 404


@pytest.mark.rule("MIN-01")
def test_views_return_exactly_their_requested_fields(sample):
    record_id = create(sample)
    detail = client.get(f"/me/intake/{record_id}", headers=headers(sample))
    waitlist = client.get("/admin/waitlist")
    search = client.post("/admin/intakes/search", json={"full_name": sample["data"]["full_name"]})
    export = client.get("/admin/monthly-export")
    totals = client.get("/admin/paid-totals")
    assert all(response.status_code == 200 for response in
               (detail, waitlist, search, export, totals))

    assert set(detail.json()) == {
        "id", "full_name", "mailing_city", "onboarding_stage", "total_amount_paid"
    }
    for response in (waitlist, search):
        assert set(response.json()) == {"entries"}
        assert set(entry(response.json()["entries"], record_id)) == {
            "id", "full_name", "mailing_city"
        }
    assert set(export.json()) == {"entries"}
    assert set(entry(export.json()["entries"], record_id)) == {
        "id", "full_name", "work_email", "direct_deposit_account", "total_amount_paid"
    }
    assert set(totals.json()) == {"total_amount_paid"}
