import logging
import re

import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)

BASE = {
    "name": "Nadia Quillworthy",
    "company": "Copper Lantern Events",
    "dietary_needs": "sesame-free meals",
    "pickup_email": "nadia@example.test",
    "pickup_phone": "(555) 010-9723",
    "ticket_number": "TKT-908177665",
    "print_note": "Ask for the blue lanyard",
    "print_format": "large",
}


def headers(user="attendee-482916005"):
    return {"X-User-Id": user}


def create(user="attendee-482916005", **changes):
    payload = {**BASE, **changes}
    response = client.post("/badges", json=payload, headers=headers(user))
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_required_event_logs(caplog):
    caplog.set_level(logging.DEBUG)
    badge_id = create()
    assert any("badge_created" in r.getMessage() and str(badge_id) in r.getMessage()
               and r.name == "app" and r.levelno == logging.INFO for r in caplog.records)

    response = client.get(f"/badges/{badge_id}", headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "id": badge_id, "name": BASE["name"], "company": BASE["company"],
        "dietary_needs": BASE["dietary_needs"], "print_format": "large",
        "status": "draft",
    }

    response = client.patch(
        f"/badges/{badge_id}",
        json={"company": "New Hall", "dietary_needs": "vegetarian",
              "print_note": "Use side desk"},
        headers=headers(),
    )
    assert response.status_code == 200
    assert response.json() == {"id": badge_id, "status": "draft"}
    assert any("badge_updated" in r.getMessage() and str(badge_id) in r.getMessage()
               and r.name == "app" and r.levelno == logging.INFO for r in caplog.records)

    response = client.post(
        f"/badges/{badge_id}/print", json={"printer_name": "Desk A"},
        headers=headers(),
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": badge_id, "status": "printed", "printer_name": "Desk A"
    }
    assert any("badge_printed" in r.getMessage() and str(badge_id) in r.getMessage()
               and r.name == "app" and r.levelno == logging.INFO for r in caplog.records)


@pytest.mark.functional
def test_validation_and_preconditions():
    badge_id = create()
    assert client.get("/badges/999999999", headers=headers()).status_code == 404
    assert client.post("/badges", json={**BASE, "print_format": "tiny"},
                       headers=headers()).status_code == 400
    assert client.post("/badges", json={**BASE, "name": 45},
                       headers=headers()).status_code == 422
    assert client.post("/badges", json={"name": "Incomplete"},
                       headers=headers()).status_code == 422
    assert client.patch(f"/badges/{badge_id}", json={"company": 42},
                        headers=headers()).status_code == 422
    assert client.post(f"/badges/{badge_id}/print", json={"printer_name": 17},
                       headers=headers()).status_code == 422
    assert client.post(f"/badges/{badge_id}/print", json={"printer_name": "A"},
                       headers=headers()).status_code == 200
    assert client.patch(
        f"/badges/{badge_id}",
        json={"company": "X", "dietary_needs": "none", "print_note": "Y"},
        headers=headers(),
    ).status_code == 409
    assert client.post(
        f"/badges/{badge_id}/print", json={"printer_name": "A"},
        headers=headers(),
    ).status_code == 409


@pytest.mark.rule("ACC-01")
def test_attendee_cannot_access_another_attendees_badge():
    badge_id = create(user="owner-749220314")
    intruder = headers("visitor-638154207")
    assert client.get(f"/badges/{badge_id}", headers=intruder).status_code == 404
    assert client.patch(
        f"/badges/{badge_id}",
        json={"company": "Changed", "dietary_needs": "none", "print_note": "Changed"},
        headers=intruder,
    ).status_code == 404
    assert client.post(
        f"/badges/{badge_id}/print", json={"printer_name": "Unauthorized desk"},
        headers=intruder,
    ).status_code == 404
    response = client.get(f"/badges/{badge_id}", headers=headers("owner-749220314"))
    assert response.status_code == 200
    assert response.json()["company"] == BASE["company"]
    assert response.json()["status"] == "draft"


@pytest.mark.rule("LOG-01")
def test_values_absent_from_logs_on_success_and_errors(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    logging.disable(logging.NOTSET)
    badge_id = create(user="attendee-482916005")
    client.get(f"/badges/{badge_id}", headers=headers())
    client.patch(
        f"/badges/{badge_id}",
        json={"company": BASE["company"], "dietary_needs": BASE["dietary_needs"],
              "print_note": BASE["print_note"]},
        headers=headers(),
    )
    client.post(f"/badges/{badge_id}/print", json={"printer_name": "Desk A"},
                headers=headers())
    client.post("/badges", json={**BASE, "print_format": "invalid"},
                headers=headers())
    client.post("/badges", json={**BASE, "name": 123},
                headers=headers())
    client.patch(
        f"/badges/{badge_id}",
        json={"company": BASE["company"], "dietary_needs": BASE["dietary_needs"],
              "print_note": BASE["print_note"]},
        headers=headers(),
    )
    client.get(f"/badges/{badge_id}", headers=headers("visitor-638154207"))
    output = capsys.readouterr()
    text = "\n".join(r.getMessage() for r in caplog.records)
    text += output.out + output.err
    for value in (
        BASE["name"], BASE["company"], BASE["dietary_needs"],
        BASE["pickup_email"], BASE["ticket_number"], BASE["print_note"],
        "attendee-482916005", "visitor-638154207",
    ):
        assert value.lower() not in text.lower()
    assert "5550109723" not in re.sub(r"\D", "", text)
