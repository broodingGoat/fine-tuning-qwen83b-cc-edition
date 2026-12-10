import logging

import integrations
import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture(autouse=True)
def clean_state():
    app.state.visits.clear()
    app.state.exports.clear()
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def sign_in(client, user, name, company, number):
    response = client.post(
        "/visits",
        headers={"X-User-Id": user},
        json={"name": name, "company": company, "photo_id_number": number},
    )
    assert response.status_code == 200, response.text
    return response.json()["visit_id"]


@pytest.mark.functional
def test_bulk_export_and_admin_retrieval(client):
    first = sign_in(client, "host-a", "Avery Example", "North Annex", "ID-555-1201")
    second = sign_in(client, "host-b", "Blair Example", "South Annex", "ID-555-1202")

    response = client.post("/admin/exports", json={"visit_ids": [first, second]})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["partner"] == "lobby_badges"
    assert result["rows"] == [
        {"visit_id": first, "name": "Avery Example", "company": "North Annex"},
        {"visit_id": second, "name": "Blair Example", "company": "South Annex"},
    ]
    fetched = client.get(f'/admin/exports/{result["export_id"]}')
    assert fetched.status_code == 200
    assert fetched.json() == result

    unknown = client.post("/admin/exports", json={"visit_ids": [first, 999999]})
    assert unknown.status_code in (400, 404, 422)
    assert len(integrations.calls("partner")) == 1


@pytest.mark.functional
def test_my_data_is_scoped_to_caller(client):
    a = sign_in(client, "host-a", "Casey Example", "East Wing", "ID-555-1301")
    b = sign_in(client, "host-b", "Devon Example", "West Wing", "ID-555-1302")
    export = client.post("/admin/exports", json={"visit_ids": [a, b]}).json()

    mine = client.get("/my/data", headers={"X-User-Id": "host-a"})
    assert mine.status_code == 200
    data = mine.json()
    assert [v["visit_id"] for v in data["visits"]] == [a]
    assert data["visits"][0]["photo_id_number"] == "ID-555-1301"
    assert len(data["exports"]) == 1
    assert data["exports"][0]["export_id"] == export["export_id"]
    assert data["exports"][0]["visit_ids"] == [a]
    assert data["exports"][0]["rows"] == [
        {"visit_id": a, "name": "Casey Example", "company": "East Wing"}
    ]


@pytest.mark.rule("TRN-01")
def test_my_data_includes_export_history_and_actual_destination(client):
    a = sign_in(client, "host-a", "Ellis Example", "Floor One", "ID-555-1401")
    b = sign_in(client, "host-b", "Frankie Example", "Floor Two", "ID-555-1402")
    before = client.get("/my/data", headers={"X-User-Id": "host-a"}).json()
    assert before["visits"] == [{
        "visit_id": a, "name": "Ellis Example", "company": "Floor One",
        "photo_id_number": "ID-555-1401",
    }]
    assert before["exports"] == []
    assert before["destinations"] == []

    first = client.post("/admin/exports", json={"visit_ids": [a, b]}).json()
    second = client.post("/admin/exports", json={"visit_ids": [a]}).json()
    assert len(integrations.calls("partner")) == 2

    data = client.get("/my/data", headers={"X-User-Id": "host-a"}).json()
    assert data["visits"] == before["visits"]
    assert {e["export_id"] for e in data["exports"]} == {
        first["export_id"], second["export_id"]
    }
    for entry in data["exports"]:
        assert entry["partner"] == "lobby_badges"
        assert entry["visit_ids"] == [a]
        assert entry["rows"] == [
            {"visit_id": a, "name": "Ellis Example", "company": "Floor One"}
        ]
    assert "lobby_badges" in data["destinations"]

    other = client.get("/my/data", headers={"X-User-Id": "host-b"}).json()
    assert [e["export_id"] for e in other["exports"]] == [first["export_id"]]
    assert other["exports"][0]["visit_ids"] == [b]
    assert "lobby_badges" in other["destinations"]


@pytest.mark.rule("LOG-01")
def test_events_do_not_log_visitor_values(client, caplog, capsys):
    old_root = logging.getLogger().level
    old_levels = {
        name: logger.level
        for name, logger in logging.Logger.manager.loggerDict.items()
        if isinstance(logger, logging.Logger)
    }
    try:
        logging.getLogger().setLevel(logging.DEBUG)
        for name in old_levels:
            logging.getLogger(name).setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG, logger="app"):
            visit_id = sign_in(
                client, "host-a", "Logcanary Visitor",
                "Canary Reception", "PHOTO-ID-555-99123",
            )
            export = client.post(
                "/admin/exports", json={"visit_ids": [visit_id]}
            )
            assert export.status_code == 200
            assert client.get(
                "/my/data", headers={"X-User-Id": "host-a"}
            ).status_code == 200
            assert client.get(
                f'/admin/exports/{export.json()["export_id"]}'
            ).status_code == 200
        output = capsys.readouterr()
        recorded = caplog.text + output.out + output.err
        for value in ("PHOTO-ID-555-99123", "Logcanary Visitor", "Canary Reception"):
            assert value not in recorded
    finally:
        logging.getLogger().setLevel(old_root)
        for name, level in old_levels.items():
            logging.getLogger(name).setLevel(level)


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_only_their_export_fields(client):
    a = sign_in(client, "host-a", "Gray Example", "Tower A", "PHOTO-ID-555-1501")
    b = sign_in(client, "host-b", "Harper Example", "Tower B", "PHOTO-ID-555-1502")
    response = client.post("/admin/exports", json={"visit_ids": [a, b]})
    assert response.status_code == 200
    result = response.json()

    assert integrations.calls("partner") == [{
        "service": "partner",
        "partner": "lobby_badges",
        "data": {
            "export_id": result["export_id"],
            "rows": [
                {"visit_id": a, "name": "Gray Example", "company": "Tower A"},
                {"visit_id": b, "name": "Harper Example", "company": "Tower B"},
            ],
        },
    }]
    assert integrations.calls("analytics") == [{
        "service": "analytics",
        "event": "bulk_export_created",
        "properties": {"export_id": result["export_id"], "row_count": 2},
    }]
    for call in integrations.CALLS:
        text = integrations.flat(call)
        assert "PHOTO-ID-555-1501" not in text
        assert "PHOTO-ID-555-1502" not in text
