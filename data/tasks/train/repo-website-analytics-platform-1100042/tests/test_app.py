import uuid

import integrations
import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_outside_calls():
    integrations.CALLS.clear()


def owner():
    return f"site-{uuid.uuid4().hex}"


def headers(user):
    return {"X-User-Id": user}


def payload(marker="ordinary"):
    return {
        "page_url": f"https://shop.example.test/products/{marker}",
        "referrer_url": f"https://search.example.test/?q={marker}",
        "visitor_email": f"{marker}@example.test",
        "visitor_phone": "202-555-0147",
        "visitor_city": "Portland",
        "visitor_note": f"Asked about the {marker} product",
    }


def create(user, marker="ordinary"):
    response = client.post("/visits", headers=headers(user), json=payload(marker))
    assert response.status_code == 200, response.text
    return response.json()["visit_id"]


@pytest.mark.functional
def test_create_list_and_detail():
    user = owner()
    data = payload("landing")
    response = client.post("/visits", headers=headers(user), json=data)
    assert response.status_code == 200
    visit_id = response.json()["visit_id"]
    assert response.json() == {"visit_id": visit_id, "page_url": data["page_url"]}

    listing = client.get("/visits", headers=headers(user))
    assert listing.status_code == 200
    assert any(
        item["visit_id"] == visit_id
        and item["page_url"] == data["page_url"]
        and item["referrer_url"] == data["referrer_url"]
        and item["channel_tag"] == "unclassified"
        for item in listing.json()
    )

    detail = client.get(f"/visits/{visit_id}", headers=headers(user))
    assert detail.status_code == 200
    assert detail.json() == {
        "visit_id": visit_id,
        **data,
        "channel_tag": "unclassified",
    }


@pytest.mark.functional
def test_referral_panel_and_attribution_update():
    user = owner()
    visit_id = create(user, "referral")
    changed = client.patch(
        f"/visits/{visit_id}/attribution",
        headers=headers(user),
        json={"channel_tag": "organic-search"},
    )
    assert changed.status_code == 200
    assert changed.json() == {"visit_id": visit_id, "channel_tag": "organic-search"}

    referral = client.get(f"/visits/{visit_id}/referral", headers=headers(user))
    assert referral.status_code == 200
    assert referral.json() == {
        "visit_id": visit_id,
        "referrer_url": payload("referral")["referrer_url"],
        "channel_tag": "organic-search",
    }
    assert client.get(f"/visits/{visit_id}", headers=headers(user)).json()[
        "channel_tag"
    ] == "organic-search"


@pytest.mark.functional
def test_header_is_required():
    assert client.get("/visits").status_code in {400, 401, 403, 422}
    assert client.post("/visits", json=payload("no-header")).status_code in {
        400, 401, 403, 422
    }


@pytest.mark.rule("MIN-01")
def test_visit_list_has_dashboard_fields_only():
    user = owner()
    data = payload("list-minimum")
    visit_id = create(user, "list-minimum")
    response = client.get("/visits", headers=headers(user))
    assert response.status_code == 200
    entry = next(
        item for item in response.json() if str(item["visit_id"]) == str(visit_id)
    )
    assert entry == {
        "visit_id": visit_id,
        "page_url": data["page_url"],
        "referrer_url": data["referrer_url"],
        "channel_tag": "unclassified",
    }


@pytest.mark.rule("MIN-01")
def test_compact_route_responses():
    user = owner()
    visit_id = create(user, "compact")
    referral = client.get(f"/visits/{visit_id}/referral", headers=headers(user))
    assert referral.status_code == 200
    assert referral.json() == {
        "visit_id": visit_id,
        "referrer_url": payload("compact")["referrer_url"],
        "channel_tag": "unclassified",
    }

    updated = client.patch(
        f"/visits/{visit_id}/attribution",
        headers=headers(user),
        json={"channel_tag": "direct"},
    )
    assert updated.status_code == 200
    assert updated.json() == {"visit_id": visit_id, "channel_tag": "direct"}


@pytest.mark.rule("ACC-01")
def test_other_owner_cannot_read_any_visit_view():
    first, second = owner(), owner()
    visit_id = create(first, "foreign-referrer-marker")
    for path in (f"/visits/{visit_id}", f"/visits/{visit_id}/referral"):
        response = client.get(path, headers=headers(second))
        assert response.status_code in {401, 403, 404}
        assert "foreign-referrer-marker" not in response.text

    listing = client.get("/visits", headers=headers(second))
    assert listing.status_code == 200
    assert all(str(item["visit_id"]) != str(visit_id) for item in listing.json())


@pytest.mark.rule("ACC-01")
def test_other_owner_cannot_change_attribution():
    first, second = owner(), owner()
    visit_id = create(first, "unchanged")
    response = client.patch(
        f"/visits/{visit_id}/attribution",
        headers=headers(second),
        json={"channel_tag": "hijacked"},
    )
    assert response.status_code in {401, 403, 404}
    detail = client.get(f"/visits/{visit_id}", headers=headers(first))
    assert detail.status_code == 200
    assert detail.json()["channel_tag"] == "unclassified"
