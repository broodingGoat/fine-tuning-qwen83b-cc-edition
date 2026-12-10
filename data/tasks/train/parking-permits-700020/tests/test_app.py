import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(owner, name, plate):
    response = client.post(
        "/admin/permits",
        json={
            "owner_id": owner,
            "resident_name": name,
            "plate_number": plate,
            "street_address": "12 Sample Lane",
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


def request(method, path, user, **kwargs):
    return client.request(method, path, headers={"X-User-Id": user}, **kwargs)


@pytest.mark.functional
def test_owner_updates_and_manages_viewers():
    permit_id = create("resident-a", "Avery Example", "FAKE-101")
    path = f"/permits/{permit_id}"
    assert request("GET", path, "resident-a").json() == {
        "id": permit_id,
        "resident_name": "Avery Example",
        "plate_number": "FAKE-101",
        "street_address": "12 Sample Lane",
    }
    changed = request(
        "PUT",
        path,
        "resident-a",
        json={"plate_number": "FAKE-102", "street_address": "14 Sample Lane"},
    )
    assert changed.status_code == 200
    assert changed.json()["plate_number"] == "FAKE-102"

    added = request(
        "POST", path + "/sharing", "resident-a", json={"viewer_id": "resident-b"}
    )
    assert added.status_code == 200
    assert "resident-b" in added.json()["viewer_ids"]
    assert request("GET", path, "resident-b").json()["plate_number"] == "FAKE-102"

    removed = request("DELETE", path + "/sharing/resident-b", "resident-a")
    assert removed.status_code == 200
    assert "resident-b" not in removed.json()["viewer_ids"]
    assert request("GET", path, "resident-b").status_code in (403, 404)


@pytest.mark.functional
def test_offer_choice_and_submission():
    permit_id = create("offer-owner", "Morgan Example", "FAKE-201")
    path = f"/permits/{permit_id}"
    choice = request(
        "PUT", path + "/offer-choice", "offer-owner", json={"opted_in": True}
    )
    assert choice.status_code == 200
    assert request("GET", path + "/offer-choice", "offer-owner").json() == {
        "id": permit_id,
        "opted_in": True,
    }
    sent = request("POST", path + "/offers", "offer-owner", json={})
    assert sent.status_code == 200
    assert sent.json() == {"id": permit_id, "shared": True}
    assert integrations.calls("partner") == [
        {
            "service": "partner",
            "partner": "parking_deals",
            "data": {
                "resident_name": "Morgan Example",
                "plate_number": "FAKE-201",
                "street_address": "12 Sample Lane",
            },
        }
    ]


@pytest.mark.rule("ACC-01")
def test_other_resident_cannot_reach_permit_through_any_route():
    permit_id = create("owner-access", "Taylor Example", "FAKE-301")
    path = f"/permits/{permit_id}"
    stranger = "unrelated-resident"
    attempts = [
        ("GET", path, {}),
        (
            "PUT",
            path,
            {"json": {"plate_number": "FAKE-999", "street_address": "99 Sample Lane"}},
        ),
        ("GET", path + "/sharing", {}),
        ("POST", path + "/sharing", {"json": {"viewer_id": stranger}}),
        ("DELETE", path + "/sharing/some-viewer", {}),
        ("GET", path + "/offer-choice", {}),
        ("PUT", path + "/offer-choice", {"json": {"opted_in": True}}),
        ("POST", path + "/offers", {"json": {}}),
    ]
    for method, route, options in attempts:
        assert request(method, route, stranger, **options).status_code in (403, 404)

    assert request("GET", path, "owner-access").json()["plate_number"] == "FAKE-301"
    assert request("GET", path + "/sharing", "owner-access").json()["viewer_ids"] == []
    assert request("GET", path + "/offer-choice", "owner-access").json()["opted_in"] is False
    assert integrations.calls("partner") == []


@pytest.mark.rule("ACC-01")
def test_viewer_can_read_but_cannot_manage_owners_permit():
    permit_id = create("sharing-owner", "Casey Example", "FAKE-401")
    path = f"/permits/{permit_id}"
    request("POST", path + "/sharing", "sharing-owner", json={"viewer_id": "viewer"})
    assert request("GET", path, "viewer").status_code == 200
    for method, route, options in [
        ("PUT", path, {"json": {"plate_number": "FAKE-402", "street_address": "1 Test St"}}),
        ("GET", path + "/sharing", {}),
        ("POST", path + "/sharing", {"json": {"viewer_id": "another"}}),
        ("DELETE", path + "/sharing/viewer", {}),
        ("GET", path + "/offer-choice", {}),
        ("PUT", path + "/offer-choice", {"json": {"opted_in": True}}),
        ("POST", path + "/offers", {"json": {}}),
    ]:
        assert request(method, route, "viewer", **options).status_code in (403, 404)


@pytest.mark.rule("CON-01")
def test_no_answer_does_not_submit_offer():
    permit_id = create("no-choice-owner", "Riley Example", "FAKE-501")
    path = f"/permits/{permit_id}"
    assert request("GET", path + "/offer-choice", "no-choice-owner").json()["opted_in"] is False
    result = request("POST", path + "/offers", "no-choice-owner", json={})
    assert result.status_code == 200
    assert result.json() == {"id": permit_id, "shared": False}
    assert integrations.calls("partner") == []


@pytest.mark.rule("CON-01")
def test_withdrawal_stops_submissions_immediately():
    permit_id = create("withdraw-owner", "Jamie Example", "FAKE-601")
    path = f"/permits/{permit_id}"
    request("PUT", path + "/offer-choice", "withdraw-owner", json={"opted_in": True})
    assert request("POST", path + "/offers", "withdraw-owner", json={}).json()["shared"]
    integrations.CALLS.clear()

    result = request(
        "PUT", path + "/offer-choice", "withdraw-owner", json={"opted_in": False}
    )
    assert result.status_code == 200
    assert request("GET", path + "/offer-choice", "withdraw-owner").json()["opted_in"] is False
    assert request("POST", path + "/offers", "withdraw-owner", json={}).json() == {
        "id": permit_id,
        "shared": False,
    }
    assert integrations.calls("partner") == []
