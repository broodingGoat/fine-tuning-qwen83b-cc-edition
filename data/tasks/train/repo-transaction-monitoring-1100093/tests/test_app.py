import logging

import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app, raise_server_exceptions=False)

BASE = {
    "analyst_user_id": "analyst-93",
    "customer_name": "Mara Example",
    "customer_email": "mara93@example.test",
    "customer_phone": "+1 202-555-0193",
    "date_of_birth": "1983-09-23",
    "transaction_reference": "TX-UNIQUE-93017",
    "amount": 735.25,
    "currency": "USD",
    "screening_status": "pending",
    "screening_matches": ["MATCH-93017"],
    "investigator_notes": "Distinctive amber review memo 93017",
}


@pytest.fixture(autouse=True)
def fresh_queue():
    assert client.post("/admin/reset", json={}).status_code == 200


def create(**changes):
    payload = {**BASE, **changes}
    response = client.post("/admin/cases", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["case_id"]


@pytest.mark.functional
def test_queue_detail_and_screening_update():
    case_id = create()
    create(analyst_user_id="another-analyst", transaction_reference="TX-OTHER-93018")
    headers = {"X-User-Id": "analyst-93"}

    queue = client.get("/cases", headers=headers)
    assert queue.status_code == 200
    assert len(queue.json()["cases"]) == 1
    assert queue.json()["cases"][0]["case_id"] == case_id

    detail = client.get(f"/cases/{case_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["investigator_notes"] == BASE["investigator_notes"]
    assert detail.json()["screening_matches"] == ["MATCH-93017"]

    updated = client.patch(
        f"/cases/{case_id}/screening",
        headers=headers,
        json={
            "screening_status": "review",
            "screening_matches": ["MATCH-93019"],
            "investigator_notes": "Second review memo",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["screening_status"] == "review"
    assert client.get(f"/cases/{case_id}", headers=headers).json()["investigator_notes"] == "Second review memo"


@pytest.mark.rule("MIN-01")
def test_queue_and_detail_have_only_their_display_fields():
    case_id = create()
    headers = {"X-User-Id": "analyst-93"}
    summary = client.get("/cases", headers=headers).json()["cases"][0]
    assert set(summary) == {
        "case_id", "customer_name", "transaction_reference",
        "amount", "currency", "screening_status",
    }
    detail = client.get(f"/cases/{case_id}", headers=headers).json()
    assert set(detail) == {
        "case_id", "customer_name", "transaction_reference",
        "amount", "currency", "screening_status",
        "screening_matches", "investigator_notes",
    }
    result = client.patch(
        f"/cases/{case_id}/screening",
        headers=headers,
        json={
            "screening_status": "clear",
            "screening_matches": [],
            "investigator_notes": "Reviewed",
        },
    ).json()
    assert set(result) == {"case_id", "screening_status", "screening_matches"}


@pytest.mark.rule("ERR-01")
def test_invalid_requests_do_not_echo_submitted_values():
    case_id = create()
    marker = "PRIVATE-INPUT-EXAMPLE-93019"
    attempts = [
        client.post("/admin/cases", json={**BASE, "amount": marker}),
        client.patch(
            f"/cases/{case_id}/screening",
            headers={"X-User-Id": "analyst-93"},
            json={
                "screening_status": "review",
                "screening_matches": {"unexpected": marker},
                "investigator_notes": "ordinary note",
            },
        ),
        client.get("/cases/999999", headers={"X-User-Id": "analyst-93"}),
    ]
    for response in attempts:
        assert response.status_code >= 400
        assert set(response.json()) == {"detail"}
        text = response.text.lower()
        assert marker.lower() not in text
        assert "traceback" not in text
        assert "validationerror" not in text
        assert "app.py" not in text


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_log_case_values(caplog, capsys):
    logging.disable(logging.NOTSET)
    with caplog.at_level(logging.DEBUG):
        case_id = create()
        client.get("/cases", headers={"X-User-Id": "analyst-93"})
        client.get(f"/cases/{case_id}", headers={"X-User-Id": "analyst-93"})
        client.patch(
            f"/cases/{case_id}/screening",
            headers={"X-User-Id": "analyst-93"},
            json={
                "screening_status": "review",
                "screening_matches": ["MATCH-SECRET-93020"],
                "investigator_notes": "Violet investigation memo 93020",
            },
        )
    output = caplog.text + capsys.readouterr().out + capsys.readouterr().err
    for value in (
        BASE["customer_email"], BASE["customer_phone"],
        BASE["date_of_birth"], BASE["transaction_reference"],
        BASE["investigator_notes"], "MATCH-SECRET-93020",
        "Violet investigation memo 93020",
    ):
        assert value not in output
    assert any(record.name == "app" for record in caplog.records)
