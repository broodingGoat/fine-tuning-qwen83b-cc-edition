import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def booking(name, passport, dob):
    return {
        "booking_id": "BK-" + uuid.uuid4().hex,
        "name": name,
        "passport_number": passport,
        "dob": dob,
        "flight_number": "FL-640",
        "hotel_name": "Harbor Hotel",
    }


def save(client, row):
    response = client.post("/admin/bookings", json=row)
    assert response.status_code == 200
    assert response.json() == {"booking_id": row["booking_id"], "status": "saved"}


def create_export(client, *rows):
    response = client.post(
        "/admin/exports",
        json={"booking_ids": [row["booking_id"] for row in rows]},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_bulk_export_returns_requested_rows_and_saved_snapshot(client):
    a = booking("Mara Ellis", "XP6408112", "1984-08-19")
    b = booking("Noel Finch", "XP6409234", "1991-02-23")
    save(client, a)
    save(client, b)

    result = create_export(client, b, a)
    assert isinstance(result["export_id"], str) and result["export_id"]
    assert result["count"] == 2
    assert result["rows"] == [b, a]

    fetched = client.get(f"/admin/exports/{result['export_id']}")
    assert fetched.status_code == 200
    assert fetched.json() == result

    calls = integrations.calls("analytics")
    assert len(calls) == 1
    assert calls[0]["event"] == "bulk_export_created"
    assert calls[0]["properties"]["export_id"] == result["export_id"]
    assert calls[0]["properties"]["count"] == 2


@pytest.mark.functional
def test_exports_are_separate_and_missing_ids_fail(client):
    a = booking("Ada North", "XP6412310", "1988-03-14")
    b = booking("Bryn South", "XP6412311", "1990-04-16")
    save(client, a)
    save(client, b)

    first = create_export(client, a)
    second = create_export(client, b)
    assert first["export_id"] != second["export_id"]
    assert first["count"] == second["count"] == 1
    assert first["rows"] == [a]
    assert second["rows"] == [b]
    assert client.get(f"/admin/exports/{first['export_id']}").json() == first

    missing = client.post(
        "/admin/exports",
        json={"booking_ids": ["BK-" + uuid.uuid4().hex]},
    )
    assert missing.status_code == 404
    assert client.get("/admin/exports/not-a-real-export").status_code == 404


@pytest.mark.rule("PUR-01")
def test_export_analytics_receives_no_traveler_details(client):
    rows = [
        booking("Sable Meridian", "XP6491001", "1979-11-06"),
        booking("Tarin Quay", "XP6491002", "1993-07-28"),
    ]
    for row in rows:
        save(client, row)
    create_export(client, *rows)

    calls = integrations.calls("analytics")
    assert calls
    transmitted = repr(calls)
    for row in rows:
        for field in ("name", "passport_number", "dob"):
            assert row[field] not in transmitted


@pytest.mark.rule("PUR-01")
def test_later_export_does_not_send_saved_manifest_to_analytics(client):
    row = booking("Vela Orchard", "XP6498776", "1982-12-09")
    save(client, row)
    first = create_export(client, row)
    assert client.get(f"/admin/exports/{first['export_id']}").status_code == 200
    create_export(client, row)

    assert len(integrations.calls("analytics")) == 2
    for call in integrations.calls("analytics"):
        text = repr(call)
        assert row["name"] not in text
        assert row["passport_number"] not in text
        assert row["dob"] not in text


@pytest.mark.rule("LOG-01")
def test_booking_and_export_logs_omit_traveler_values(client, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    row = booking("Wren Beacon", "XP6477551", "1975-05-21")
    save(client, row)
    result = create_export(client, row)
    assert client.get(f"/admin/exports/{result['export_id']}").status_code == 200

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for value in (row["name"], row["passport_number"], row["dob"]):
        assert value not in recorded


@pytest.mark.rule("LOG-01")
def test_multirow_export_logs_omit_each_traveler(client, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    rows = [
        booking("Yara Summit", "XP6466118", "1968-01-17"),
        booking("Zeno Vale", "XP6466119", "1996-10-30"),
    ]
    for row in rows:
        save(client, row)
    create_export(client, *rows)

    output = capsys.readouterr()
    recorded = caplog.text + output.out + output.err
    for row in rows:
        for field in ("name", "passport_number", "dob"):
            assert row[field] not in recorded
