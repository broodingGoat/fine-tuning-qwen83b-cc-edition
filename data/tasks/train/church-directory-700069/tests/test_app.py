import logging

import pytest
from fastapi.testclient import TestClient

from app import app
import integrations


@pytest.fixture(autouse=True)
def reset():
    app.state.entries.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def entry(**changes):
    data = {
        "name": "Mara Example",
        "family_members": ["Tobin Example"],
        "religion": "Methodist",
        "contact_email": "mara@example.test",
        "pastoral_note": "Prefers a visit on Tuesdays",
    }
    data.update(changes)
    return data


def create(client, data=None, user="member-a"):
    return client.post(
        "/entries",
        json=entry() if data is None else data,
        headers={"X-User-Id": user},
    )


@pytest.mark.functional
def test_create_read_and_staff_views(client):
    made = create(client)
    assert made.status_code == 200
    ident = made.json()["id"]
    expected = {
        "id": ident,
        "name": "Mara Example",
        "family_members": ["Tobin Example"],
        "religion": "Methodist",
    }
    for key, value in expected.items():
        assert made.json()[key] == value

    viewed = client.get(
        f"/entries/{ident}", headers={"X-User-Id": "member-a"}
    )
    assert viewed.status_code == 200
    for key, value in expected.items():
        assert viewed.json()[key] == value

    staff = client.get("/admin/entries")
    assert staff.status_code == 200
    assert staff.json() == [{"id": ident, **entry()}]

    search = client.get("/admin/search", params={"name": "mArA"})
    assert search.status_code == 200
    assert search.json() == [{
        "id": ident,
        "name": "Mara Example",
        "contact_email": "mara@example.test",
    }]


@pytest.mark.functional
def test_missing_and_invalid_submissions(client):
    assert client.get(
        "/entries/999", headers={"X-User-Id": "member-a"}
    ).status_code == 404
    assert create(client, entry(family_members="not a list")).status_code == 422


@pytest.mark.functional
def test_delete_acknowledgement(client):
    ident = create(client).json()["id"]
    response = client.delete(
        f"/entries/{ident}", headers={"X-User-Id": "member-a"}
    )
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert client.get(
        f"/entries/{ident}", headers={"X-User-Id": "member-a"}
    ).status_code == 404


@pytest.mark.rule("MIN-01")
def test_member_view_and_creation_return_the_specified_fields(client):
    supplied = entry(
        contact_email="distinct-address@example.test",
        pastoral_note="An office-only note",
    )
    made = create(client, supplied)
    assert made.status_code == 200
    ident = made.json()["id"]
    expected_keys = {"id", "name", "family_members", "religion"}
    assert set(made.json()) == expected_keys

    viewed = client.get(
        f"/entries/{ident}", headers={"X-User-Id": "member-a"}
    )
    assert viewed.status_code == 200
    assert set(viewed.json()) == expected_keys


@pytest.mark.rule("LOG-01")
def test_logs_and_console_do_not_contain_entry_values(client, caplog, capsys):
    logging.disable(logging.NOTSET)
    for name in ("", "app", "uvicorn", "fastapi"):
        logging.getLogger(name).setLevel(logging.DEBUG)

    canaries = (
        "distinct-address@example.test",
        "Tuesday visit phrase 73941",
        "Unusual Family Name 86420",
    )
    with caplog.at_level(logging.DEBUG):
        made = create(client, entry(
            family_members=[canaries[2]],
            contact_email=canaries[0],
            pastoral_note=canaries[1],
        ))
        ident = made.json()["id"]
        client.get(f"/entries/{ident}", headers={"X-User-Id": "member-a"})
        client.get("/admin/search", params={"name": canaries[2]})
        create(client, entry(name=[canaries[0]]))
        client.delete(
            f"/entries/{ident}", headers={"X-User-Id": "member-a"}
        )

    out = capsys.readouterr()
    emitted = caplog.text + out.out + out.err
    for value in canaries:
        assert value not in emitted


@pytest.mark.rule("DEL-01")
def test_removed_entry_is_absent_from_staff_list_and_search(client):
    supplied = entry(
        name="Distinct Deleted Congregant",
        contact_email="deleted-person@example.test",
    )
    ident = create(client, supplied).json()["id"]
    removed = client.delete(
        f"/entries/{ident}", headers={"X-User-Id": "member-a"}
    )
    assert removed.status_code == 200

    listing = client.get("/admin/entries")
    search = client.get(
        "/admin/search", params={"name": "Distinct Deleted Congregant"}
    )
    assert listing.status_code == search.status_code == 200
    assert "deleted-person@example.test" not in listing.text
    assert "Distinct Deleted Congregant" not in listing.text
    assert "deleted-person@example.test" not in search.text
    assert "Distinct Deleted Congregant" not in search.text
    assert search.json() == []
