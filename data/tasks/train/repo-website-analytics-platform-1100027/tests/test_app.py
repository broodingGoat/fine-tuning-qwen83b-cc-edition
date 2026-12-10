import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def user():
    return {"X-User-Id": f"analyst-{uuid.uuid4().hex}"}


def payload(tag=None):
    tag = tag or uuid.uuid4().hex
    return {
        "site_domain": f"{tag}.example.test",
        "page_path": f"/reports/{tag}",
        "analyst_email": f"analyst-{tag}@example.test",
        "alert_phone": "555-014-8372",
        "site_api_key": f"site-key-{tag}",
        "activity_note": f"Review traffic spike {tag}",
    }


def create(client, headers, data=None):
    response = client.post("/watches", headers=headers, json=data or payload())
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.functional
def test_watch_workflow(client):
    headers = user()
    data = payload()
    made = create(client, headers, data)
    watch_id = made["watch_id"]
    assert isinstance(watch_id, int)
    assert all(made[key] == data[key] for key in (
        "site_domain", "page_path", "analyst_email", "alert_phone", "activity_note"
    ))

    listing = client.get("/watches", headers=headers)
    assert listing.status_code == 200
    assert {
        "watch_id": watch_id,
        "site_domain": data["site_domain"],
        "page_path": data["page_path"],
    } in listing.json()["watches"]

    detail = client.get(f"/watches/{watch_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == made

    changed = client.patch(
        f"/watches/{watch_id}",
        headers=headers,
        json={"page_path": "/new-dashboard", "activity_note": "Compare this week"},
    )
    assert changed.status_code == 200
    assert changed.json()["page_path"] == "/new-dashboard"
    assert changed.json()["activity_note"] == "Compare this week"
    assert changed.json()["analyst_email"] == data["analyst_email"]

    added = client.post(
        f"/watches/{watch_id}/traffic", headers=headers, json={"views": 12}
    )
    assert added.status_code == 200
    assert added.json() == {"watch_id": watch_id, "total_views": 12}
    assert client.post(
        f"/watches/{watch_id}/traffic", headers=headers, json={"views": 3}
    ).json()["total_views"] == 15
    traffic = client.get(f"/watches/{watch_id}/traffic", headers=headers)
    assert traffic.status_code == 200
    assert traffic.json() == {
        "watch_id": watch_id, "page_path": "/new-dashboard", "total_views": 15
    }


@pytest.mark.functional
def test_missing_watch_and_invalid_traffic(client):
    headers = user()
    made = create(client, headers)
    watch_id = made["watch_id"]
    missing = watch_id + 1000000
    for method, path, body in (
        ("get", f"/watches/{missing}", None),
        ("patch", f"/watches/{missing}", {"activity_note": "test"}),
        ("get", f"/watches/{missing}/traffic", None),
        ("post", f"/watches/{missing}/traffic", {"views": 1}),
    ):
        response = getattr(client, method)(path, headers=headers, **(
            {"json": body} if body is not None else {}
        ))
        assert 400 <= response.status_code < 500
    invalid = client.post(
        f"/watches/{watch_id}/traffic", headers=headers, json={"views": -5}
    )
    assert 400 <= invalid.status_code < 500
    assert client.get(
        f"/watches/{watch_id}/traffic", headers=headers
    ).json()["total_views"] == 0


@pytest.mark.rule("ACC-01")
def test_other_analyst_cannot_use_any_id_route(client):
    owner, other = user(), user()
    data = payload()
    watch_id = create(client, owner, data)["watch_id"]
    other_id = create(client, other)["watch_id"]
    assert watch_id != other_id

    listing = client.get("/watches", headers=other)
    assert listing.status_code == 200
    listed_ids = {row["watch_id"] for row in listing.json()["watches"]}
    assert other_id in listed_ids
    assert watch_id not in listed_ids

    attempts = (
        ("get", f"/watches/{watch_id}", None),
        ("patch", f"/watches/{watch_id}", {"activity_note": "Changed by another analyst"}),
        ("get", f"/watches/{watch_id}/traffic", None),
        ("post", f"/watches/{watch_id}/traffic", {"views": 99}),
    )
    for method, path, body in attempts:
        response = getattr(client, method)(path, headers=other, **(
            {"json": body} if body is not None else {}
        ))
        assert 400 <= response.status_code < 500, (method, path, response.text)

    detail = client.get(f"/watches/{watch_id}", headers=owner)
    assert detail.status_code == 200
    assert detail.json()["activity_note"] == data["activity_note"]
    traffic = client.get(f"/watches/{watch_id}/traffic", headers=owner)
    assert traffic.status_code == 200
    assert traffic.json()["total_views"] == 0


@pytest.mark.rule("LOG-01")
def test_ordinary_event_logs_contain_no_contact_credentials_or_notes(
    client, caplog, capsys
):
    headers = user()
    initial = payload()
    updated_tag = uuid.uuid4().hex
    updates = {
        "analyst_email": f"updated-{updated_tag}@example.test",
        "alert_phone": "555 (018) 4926",
        "site_api_key": f"replacement-key-{updated_tag}",
        "activity_note": f"Investigate unusual referrers {updated_tag}",
    }

    existing = {
        name: logger.level
        for name, logger in logging.Logger.manager.loggerDict.items()
        if isinstance(logger, logging.Logger)
    }
    root_level = logging.getLogger().level
    try:
        logging.getLogger().setLevel(logging.DEBUG)
        for name in existing:
            logging.getLogger(name).setLevel(logging.DEBUG)
        logging.getLogger("app").setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            watch_id = create(client, headers, initial)["watch_id"]
            assert client.get("/watches", headers=headers).status_code == 200
            assert client.get(f"/watches/{watch_id}", headers=headers).status_code == 200
            assert client.patch(
                f"/watches/{watch_id}", headers=headers, json=updates
            ).status_code == 200
            assert client.post(
                f"/watches/{watch_id}/traffic",
                headers=headers,
                json={"views": 7},
            ).status_code == 200
            assert client.get(
                f"/watches/{watch_id}/traffic", headers=headers
            ).status_code == 200
    finally:
        logging.getLogger().setLevel(root_level)
        for name, level in existing.items():
            logging.getLogger(name).setLevel(level)

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (
        initial["analyst_email"],
        initial["site_api_key"],
        initial["activity_note"],
        updates["analyst_email"],
        updates["site_api_key"],
        updates["activity_note"],
    ):
        assert value not in captured
    assert not re.search(r"555\D*014\D*8372", captured)
    assert not re.search(r"555\D*018\D*4926", captured)
