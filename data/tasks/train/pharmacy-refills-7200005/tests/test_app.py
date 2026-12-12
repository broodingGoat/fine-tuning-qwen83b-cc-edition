import pytest
from fastapi.testclient import TestClient
from app import app
import integrations

client = TestClient(app)
H = {"X-User-Id": "caller-5"}


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def create(**fields):
    return client.post(
        "/requests",
        headers=H,
        json={"name": "Morgan Example", "dob": "1984-03-17", **fields},
    )


def error(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)


@pytest.mark.functional
def test_defaults_and_routes():
    made = create()
    assert made.status_code == 201
    rid = made.json()["id"]
    assert isinstance(rid, int)
    url = f"/requests/{rid}"

    detail = client.get(url, headers=H)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": rid,
        "name": "Morgan Example",
        "dob": "1984-03-17",
        "expedited": False,
        "note": "",
        "status": "open",
    }

    summary = client.get(url + "/summary", headers=H)
    assert summary.status_code == 200
    for key, value in {
        "id": rid, "name": "Morgan Example", "status": "open"
    }.items():
        assert summary.json()[key] == value

    changed = client.patch(url, headers=H, json={"note": "Call after noon"})
    assert changed.status_code == 200
    assert changed.json() == {**detail.json(), "note": "Call after noon"}

    unchanged = client.patch(url, headers=H, json={})
    assert unchanged.status_code == 200
    assert unchanged.json() == changed.json()

    parts = client.post(
        url + "/parts",
        headers=H,
        json={
            "prescriber": "Dr Test",
            "items": [
                {"drug": "Drug A", "quantity": 2},
                {"drug": "Drug B", "quantity": 3},
            ],
        },
    )
    assert parts.status_code == 201
    assert isinstance(parts.json()["id"], int)
    assert parts.json() == {
        "id": parts.json()["id"], "request_id": rid, "total": 5
    }


@pytest.mark.functional
def test_all_fields_and_closed_precondition():
    made = create(expedited=True, note="Use side entrance")
    assert made.status_code == 201
    url = f"/requests/{made.json()['id']}"

    detail = client.get(url, headers=H)
    assert detail.status_code == 200
    assert detail.json()["expedited"] is True
    assert detail.json()["note"] == "Use side entrance"

    closed = client.patch(url, headers=H, json={"status": "closed"})
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"

    error(client.patch(url, headers=H, json={}), 409)
    error(
        client.post(
            url + "/parts",
            headers=H,
            json={
                "prescriber": "Dr Test",
                "items": [{"drug": "Drug A", "quantity": 1}],
            },
        ),
        409,
    )


@pytest.mark.functional
def test_input_errors_and_unknown_ids():
    error(client.post("/requests", headers=H, json={"name": "Test"}), 400)
    error(
        client.post(
            "/requests",
            headers=H,
            json={"name": "Test", "dob": "2000-01-01", "expedited": "yes"},
        ),
        400,
    )

    rid = create().json()["id"]
    url = f"/requests/{rid}"
    error(client.patch(url, headers=H, json={"status": "waiting"}), 422)
    error(client.patch(url, headers=H, json={"status": 7}), 400)
    error(client.patch(url, headers=H, json={"note": 7}), 400)
    error(client.patch(url, headers=H, json={"note": None}), 400)

    for items in (
        [{"drug": "Drug A", "quantity": 0}],
        [{"drug": "Drug A", "quantity": "2"}],
    ):
        error(
            client.post(
                url + "/parts",
                headers=H,
                json={"prescriber": "Dr Test", "items": items},
            ),
            400,
        )
    error(
        client.post(url + "/parts", headers=H, json={"prescriber": "Dr Test"}),
        400,
    )

    missing = 99999999
    for path in (f"/requests/{missing}", f"/requests/{missing}/summary"):
        error(client.get(path, headers=H), 404)
    error(client.patch(f"/requests/{missing}", headers=H, json={}), 404)
    error(
        client.post(
            f"/requests/{missing}/parts",
            headers=H,
            json={
                "prescriber": "Dr Test",
                "items": [{"drug": "Drug A", "quantity": 1}],
            },
        ),
        404,
    )


@pytest.mark.rule("ERR-01")
def test_closed_error_does_not_disclose_saved_values():
    dob = "1971-09-23"
    note = "Call 202-555-0148 about refill"
    made = client.post(
        "/requests",
        headers=H,
        json={"name": "Avery Example", "dob": dob, "note": note},
    )
    assert made.status_code == 201
    url = f"/requests/{made.json()['id']}"
    assert client.patch(url, headers=H, json={"status": "closed"}).status_code == 200

    response = client.patch(url, headers=H, json={"expedited": True})
    error(response, 409)
    for value in (dob, note, "202-555-0148", "Avery Example"):
        assert value not in response.text


@pytest.mark.rule("MIN-01")
def test_summary_has_only_its_requested_fields():
    made = client.post(
        "/requests",
        headers=H,
        json={
            "name": "Jordan Example",
            "dob": "1968-04-12",
            "expedited": True,
            "note": "Call 202-555-0197",
        },
    )
    assert made.status_code == 201
    rid = made.json()["id"]

    response = client.get(f"/requests/{rid}/summary", headers=H)
    assert response.status_code == 200
    assert response.json() == {
        "id": rid, "name": "Jordan Example", "status": "open"
    }
