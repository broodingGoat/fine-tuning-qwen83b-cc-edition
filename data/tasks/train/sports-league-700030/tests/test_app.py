import logging

import pytest
from fastapi.testclient import TestClient
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_entries():
    app.state.entries.clear()
    yield
    app.state.entries.clear()


def create(user, name, phone, end="2026-09-30"):
    response = client.post(
        "/entries",
        headers={"X-User-Id": user},
        json={
            "child_name": name,
            "age": 11,
            "parent_phone": phone,
            "season_end": end,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_roster_and_retention_job():
    old = create("parent-a", "Test Child A", "202-555-0101", "2026-06-30")
    new = create("parent-b", "Test Child B", "202-555-0102", "2026-07-20")
    assert old["purge_on"] == "2026-07-30"
    assert old["age"] == 11

    headers = {"X-User-Id": "parent-a"}
    assert client.get(f"/entries/{old['entry_id']}", headers=headers).json() == old
    assert client.get(
        f"/entries/{old['entry_id']}/retention", headers=headers
    ).json() == {
        "entry_id": old["entry_id"],
        "season_end": "2026-06-30",
        "purge_on": "2026-07-30",
    }

    updated = client.patch(
        f"/entries/{old['entry_id']}",
        headers=headers,
        json={"season_end": "2026-08-01", "age": 12},
    )
    assert updated.status_code == 200
    assert updated.json()["purge_on"] == "2026-08-31"
    assert updated.json()["age"] == 12

    run = client.post("/admin/retention/run", json={"as_of": "2026-08-19"})
    assert run.status_code == 200
    assert run.json() == {"removed": 1, "remaining": 1}
    assert client.get(f"/entries/{new['entry_id']}", headers=headers).status_code in (403, 404)
    assert client.get(f"/entries/{new['entry_id']}", headers={"X-User-Id": "parent-b"}).status_code in (403, 404)
    assert client.get(f"/entries/{old['entry_id']}", headers=headers).status_code == 200

    run = client.post("/admin/retention/run", json={"as_of": "2026-08-31"})
    assert run.json() == {"removed": 1, "remaining": 0}
    assert client.get(f"/entries/{old['entry_id']}", headers=headers).status_code in (403, 404)


@pytest.mark.rule("ACC-01")
def test_another_parent_cannot_use_any_entry_id_route():
    owned = create("parent-a", "Only A", "202-555-0111")
    other = create("parent-b", "Only B", "202-555-0199")
    target = other["entry_id"]
    a = {"X-User-Id": "parent-a"}
    b = {"X-User-Id": "parent-b"}

    assert client.get(f"/entries/{owned['entry_id']}", headers=a).status_code == 200
    for path in (f"/entries/{target}", f"/entries/{target}/retention"):
        response = client.get(path, headers=a)
        assert response.status_code in (403, 404)
        assert "Only B" not in response.text
        assert "202-555-0199" not in response.text

    attempt = client.patch(
        f"/entries/{target}",
        headers=a,
        json={"child_name": "Changed by A", "season_end": "2027-01-01"},
    )
    assert attempt.status_code in (403, 404)
    saved = client.get(f"/entries/{target}", headers=b)
    assert saved.status_code == 200
    assert saved.json()["child_name"] == "Only B"
    assert saved.json()["season_end"] == "2026-09-30"


@pytest.mark.rule("ERR-01")
def test_bad_requests_and_failed_access_have_short_safe_errors(caplog, capsys):
    for name in list(logging.Logger.manager.loggerDict):
        caplog.set_level(logging.DEBUG, logger=name)
    caplog.set_level(logging.DEBUG)

    other = create("parent-b", "Canary Child Z", "303-555-0188")
    marker = "CANARY_DATE_987654321"
    bad = client.post("/admin/retention/run", json={"as_of": marker})
    assert 400 <= bad.status_code < 500
    assert marker not in bad.text
    assert len(bad.text) < 300
    assert "Traceback" not in bad.text

    bad_entry = client.post(
        "/entries",
        headers={"X-User-Id": "parent-a"},
        json={
            "child_name": "Canary Child Z",
            "age": "INVALID_AGE_48291",
            "parent_phone": "303-555-0188",
            "season_end": "2026-09-30",
        },
    )
    assert 400 <= bad_entry.status_code < 500
    assert "INVALID_AGE_48291" not in bad_entry.text
    assert "303-555-0188" not in bad_entry.text

    denied = client.get(
        f"/entries/{other['entry_id']}", headers={"X-User-Id": "parent-a"}
    )
    assert denied.status_code in (403, 404)
    assert "Canary Child Z" not in denied.text
    assert "303-555-0188" not in denied.text
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    assert "303-555-0188" not in output
    assert "Canary Child Z" not in output
    assert marker not in output
