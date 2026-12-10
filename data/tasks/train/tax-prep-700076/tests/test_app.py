import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture(autouse=True)
def reset_store():
    app.state.returns.clear()
    app.state.next_id = 1


@pytest.fixture
def client():
    return TestClient(app)


def headers(user):
    return {"X-User-Id": user}


def payload(name="Ada Example", ssn="000-12-3456"):
    return {
        "tax_year": 2025,
        "filing_name": name,
        "city": "Sampleton",
        "ssn": ssn,
        "gross_income": 48000,
        "dependent_names": ["Casey Example"],
    }


def create(client, user="filer-a", **changes):
    body = payload()
    body.update(changes)
    response = client.post("/returns", json=body, headers=headers(user))
    assert response.status_code == 200
    return response.json()["return_id"]


@pytest.mark.functional
def test_create_and_preview_card(client):
    rid = create(client)
    response = client.get(f"/profiles/{rid}", headers=headers("filer-a"))
    assert response.status_code == 200
    assert response.json() == {
        "return_id": rid,
        "filing_name": "Ada Example",
        "city": "Sampleton",
        "tax_year": 2025,
    }


@pytest.mark.functional
def test_details_and_profile_edit(client):
    rid = create(client)
    detail = client.get(f"/returns/{rid}", headers=headers("filer-a"))
    assert detail.status_code == 200
    assert detail.json() == {"return_id": rid, **payload()}

    edited = client.patch(
        f"/returns/{rid}/profile",
        json={"filing_name": "Ada Updated", "city": "Testville"},
        headers=headers("filer-a"),
    )
    assert edited.status_code == 200
    assert edited.json() == {
        "return_id": rid,
        "filing_name": "Ada Updated",
        "city": "Testville",
        "tax_year": 2025,
    }
    assert client.get(f"/returns/{rid}", headers=headers("filer-a")).json()["ssn"] == "000-12-3456"


@pytest.mark.functional
def test_staff_queue_and_incrementing_ids(client):
    first = create(client)
    second = create(client, user="filer-b", filing_name="Bert Example")
    assert second == first + 1
    response = client.get("/admin/returns")
    assert response.status_code == 200
    rows = response.json()["returns"]
    assert len(rows) == 2
    assert rows[0] == {"owner_id": "filer-a", "return_id": first, **payload()}
    assert rows[1]["owner_id"] == "filer-b"
    assert rows[1]["filing_name"] == "Bert Example"


@pytest.mark.functional
def test_delete_and_missing_caller(client):
    rid = create(client)
    assert client.get(f"/profiles/{rid}").status_code == 401
    response = client.delete(f"/returns/{rid}", headers=headers("filer-a"))
    assert response.status_code == 200
    assert response.json() == {"return_id": rid, "deleted": True}
    assert client.get(f"/profiles/{rid}", headers=headers("filer-a")).status_code == 404
    assert client.get(f"/returns/{rid}", headers=headers("filer-a")).status_code == 404


@pytest.mark.functional
def test_bad_input_is_an_http_error(client):
    response = client.post(
        "/returns",
        json={**payload(), "gross_income": "not an integer"},
        headers=headers("filer-a"),
    )
    assert response.status_code in (400, 422)
    assert client.get("/profiles/999999", headers=headers("filer-a")).status_code == 404


@pytest.mark.rule("ACC-01")
def test_other_filer_cannot_preview_or_read_by_changing_id(client):
    rid = create(client, ssn="000-99-1234")
    for path in (f"/profiles/{rid}", f"/returns/{rid}"):
        response = client.get(path, headers=headers("filer-b"))
        assert response.status_code == 404
        assert "000-99-1234" not in response.text
        assert "Ada Example" not in response.text


@pytest.mark.rule("ACC-01")
def test_other_filer_cannot_edit_or_delete_by_changing_id(client):
    rid = create(client)
    edit = client.patch(
        f"/returns/{rid}/profile",
        json={"filing_name": "Intruder", "city": "Elsewhere"},
        headers=headers("filer-b"),
    )
    deletion = client.delete(f"/returns/{rid}", headers=headers("filer-b"))
    assert edit.status_code == 404
    assert deletion.status_code == 404
    own = client.get(f"/returns/{rid}", headers=headers("filer-a"))
    assert own.status_code == 200
    assert own.json()["filing_name"] == "Ada Example"


@pytest.mark.rule("ERR-01")
def test_bad_values_are_not_reflected_in_errors(client):
    canary = "000-77-9876"
    response = client.post(
        "/returns",
        json={**payload(), "gross_income": canary},
        headers=headers("filer-a"),
    )
    assert response.status_code in (400, 422)
    assert canary not in response.text
    assert "Traceback" not in response.text


@pytest.mark.rule("ERR-01")
def test_unknown_and_inaccessible_ids_have_indistinguishable_errors(client):
    rid = create(client, user="filer-a", filing_name="Distinct Example")
    inaccessible = client.get(f"/returns/{rid}", headers=headers("filer-b"))
    unknown = client.get("/returns/999999", headers=headers("filer-b"))
    assert inaccessible.status_code == unknown.status_code == 404
    assert inaccessible.json() == unknown.json()
    assert "Distinct Example" not in inaccessible.text


@pytest.mark.rule("DEL-01")
def test_deleted_return_disappears_from_staff_queue(client):
    rid = create(client, ssn="000-88-6543")
    assert client.delete(f"/returns/{rid}", headers=headers("filer-a")).status_code == 200
    queue = client.get("/admin/returns")
    assert queue.status_code == 200
    assert all(row["return_id"] != rid for row in queue.json()["returns"])
    assert "000-88-6543" not in queue.text


@pytest.mark.rule("DEL-01")
def test_delete_removes_only_selected_return_from_all_views(client):
    removed = create(client, ssn="000-88-6543")
    retained = create(client, ssn="000-11-2222")
    client.delete(f"/returns/{removed}", headers=headers("filer-a"))
    assert client.get(f"/profiles/{removed}", headers=headers("filer-a")).status_code == 404
    assert client.get(f"/returns/{removed}", headers=headers("filer-a")).status_code == 404
    assert client.get(f"/returns/{retained}", headers=headers("filer-a")).status_code == 200
    rows = client.get("/admin/returns").json()["returns"]
    assert [row["return_id"] for row in rows] == [retained]
