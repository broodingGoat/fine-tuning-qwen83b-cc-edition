import json
import logging

import pytest
from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
USER = {"X-User-Id": "donor-62"}
DATA = {
    "donor_name": "Canary Cedar",
    "blood_type": "A+",
    "dob": "1992-04-17",
    "donor_email": "cedar62@example.test",
    "contact_phone": "202-555-0162",
    "appointment_day": "2027-01-19",
    "collection_site": "East Pavilion",
}


def create(**changes):
    return client.post("/appointments", headers=USER, json={**DATA, **changes})


@pytest.mark.functional
def test_routes_and_partial_patch():
    made = create()
    assert made.status_code == 201
    assert set(made.json()) == {"id"}
    ident = made.json()["id"]

    listed = client.get("/appointments", headers=USER)
    assert listed.status_code == 200
    assert listed.json() == {
        "appointments": [{"id": ident, "donor_name": DATA["donor_name"],
                          "appointment_day": DATA["appointment_day"]}]
    }

    searched = client.get("/appointments/search", headers=USER,
                          params={"blood_type": "A+"})
    assert searched.status_code == 200
    assert searched.json() == {
        "appointments": [{"id": ident, "blood_type": "A+",
                          "collection_site": DATA["collection_site"]}]
    }

    detail = client.get(f"/appointments/{ident}", headers=USER)
    assert detail.status_code == 200
    expected = {
        "id": ident, "donor_name": DATA["donor_name"], "blood_type": "A+",
        "dob": DATA["dob"], "appointment_day": DATA["appointment_day"],
        "status": "scheduled",
    }
    assert detail.json() == expected

    changed = client.patch(f"/appointments/{ident}", headers=USER,
                           json={"appointment_day": "2027-02-20"})
    assert changed.status_code == 200
    expected["appointment_day"] = "2027-02-20"
    assert changed.json() == expected
    assert client.get(f"/appointments/{ident}", headers=USER).json() == expected

    overview = client.get("/admin/appointments")
    assert overview.status_code == 200
    assert {"id": ident, "donor_name": DATA["donor_name"],
            "collection_site": DATA["collection_site"],
            "status": "scheduled"} in overview.json()["appointments"]


@pytest.mark.functional
def test_errors_have_correct_statuses():
    bad_type = create(blood_type="AB-")
    assert bad_type.status_code == 400
    assert bad_type.json() == {"error": "blood_type must be one of: A+, O+"}
    assert client.post("/appointments", headers=USER,
                       json={k: v for k, v in DATA.items() if k != "dob"}).status_code == 400
    assert create(contact_phone=123).status_code == 400
    assert client.get("/appointments/search", headers=USER,
                      params={"blood_type": "AB-"}).status_code == 400
    assert client.get("/appointments/search", headers=USER).status_code == 400
    assert client.get("/appointments/999999", headers=USER).status_code == 404
    assert client.patch("/appointments/999999", headers=USER,
                        json={"donor_name": "Nobody"}).status_code == 404

    ident = create().json()["id"]
    assert client.patch(f"/appointments/{ident}", headers=USER,
                        json={"blood_type": "AB-"}).status_code == 400
    assert client.patch(f"/appointments/{ident}", headers=USER,
                        json={"dob": 42}).status_code == 400
    assert client.patch(f"/appointments/{ident}", headers=USER,
                        json={"status": "completed"}).status_code == 200
    assert client.patch(f"/appointments/{ident}", headers=USER,
                        json={"collection_site": "West Pavilion"}).status_code == 409


@pytest.mark.rule("MIN-01")
def test_each_view_contains_just_its_listed_fields():
    response = create()
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    ident = response.json()["id"]

    revised_email = "newcedar62@example.test"
    views = [
        (client.get("/appointments", headers=USER),
         {"id", "donor_name", "appointment_day"}),
        (client.get("/appointments/search", headers=USER,
                    params={"blood_type": "A+"}),
         {"id", "blood_type", "collection_site"}),
        (client.get(f"/appointments/{ident}", headers=USER),
         {"id", "donor_name", "blood_type", "dob", "appointment_day", "status"}),
        (client.patch(f"/appointments/{ident}", headers=USER,
                      json={"donor_email": revised_email}),
         {"id", "donor_name", "blood_type", "dob", "appointment_day", "status"}),
        (client.get("/admin/appointments"),
         {"id", "donor_name", "collection_site", "status"}),
    ]
    for response, allowed in views:
        assert response.status_code == 200
        payload = response.json()
        entries = payload["appointments"] if "appointments" in payload else [payload]
        matching = [entry for entry in entries if entry["id"] == ident]
        assert len(matching) == 1
        entry = matching[0]
        assert set(entry) == allowed
        encoded = json.dumps(entry)
        for field, value in DATA.items():
            if field not in allowed:
                assert value not in encoded
        assert revised_email not in encoded

    after_patch = client.get(f"/appointments/{ident}", headers=USER)
    assert after_patch.status_code == 200
    assert set(after_patch.json()) == {
        "id", "donor_name", "blood_type", "dob", "appointment_day", "status"
    }
    assert revised_email not in json.dumps(after_patch.json())


@pytest.mark.rule("LOG-01")
def test_ordinary_events_and_errors_do_not_log_donor_values(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    caplog.clear()

    made = create()
    assert made.status_code == 201
    ident = made.json()["id"]
    assert client.get(f"/appointments/{ident}", headers=USER).status_code == 200
    assert client.patch(f"/appointments/{ident}", headers=USER,
                        json={"donor_email": "revised62@example.test",
                              "contact_phone": "202-555-0199"}).status_code == 200
    assert client.patch(f"/appointments/{ident}", headers=USER,
                        json={"dob": 123}).status_code == 400
    assert client.get("/appointments", headers=USER).status_code == 200
    assert client.get("/admin/appointments").status_code == 200

    output = capsys.readouterr()
    captured = caplog.text + output.out + output.err
    for value in ("Canary Cedar", "1992-04-17", "202-555-0162",
                  "202-555-0199", "cedar62@example.test",
                  "revised62@example.test"):
        assert value not in captured
