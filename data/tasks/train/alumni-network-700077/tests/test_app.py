import itertools
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app, raise_server_exceptions=False)
years = itertools.count(2000)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


def add_alumnus(year, **changes):
    data = {
        "alumni_id": uuid.uuid4().hex,
        "name": "Avery Example",
        "class_year": year,
        "employer": "Sample Works",
        "email": f"{uuid.uuid4().hex}@example.test",
        "verification_phone": "202-555-0147",
        "staff_note": "Call about the directory correction",
    }
    data.update(changes)
    response = client.post("/admin/alumni", json=data)
    assert response.status_code == 200
    assert response.json() == {"alumni_id": data["alumni_id"], "status": "created"}
    return data


@pytest.mark.functional
def test_directory_and_class_job():
    year = next(years)
    first = add_alumnus(year, name="Avery Example", employer="Sample Works")
    second = add_alumnus(year, name="Morgan Example", employer="Example Studio")
    other = add_alumnus(year + 100, name="Other Example")

    view = client.get("/me/directory", headers={"X-User-Id": first["alumni_id"]})
    assert view.status_code == 200
    assert view.json()["name"] == first["name"]
    assert view.json()["class_year"] == year
    assert view.json()["employer"] == first["employer"]

    result = client.post("/admin/digest/run", json={"class_year": year})
    assert result.status_code == 200
    assert result.json() == {"class_year": year, "sent": 2}
    emails = integrations.calls("email")
    assert {call["to"] for call in emails} == {first["email"], second["email"]}
    assert other["email"] not in {call["to"] for call in emails}
    for call in emails:
        text = call["subject"] + " " + call["body"]
        assert str(year) in text
        for alumnus in (first, second):
            assert alumnus["name"] in text
            assert alumnus["employer"] in text
    assert any(
        call["event"] == "digest_run"
        and call["properties"]["class_year"] == year
        and call["properties"]["sent"] == 2
        for call in integrations.calls("analytics")
    )


@pytest.mark.rule("MIN-01")
def test_directory_view_has_only_display_fields():
    person = add_alumnus(next(years))
    response = client.get("/me/directory", headers={"X-User-Id": person["alumni_id"]})
    assert response.status_code == 200
    assert response.json() == {
        "name": person["name"],
        "class_year": person["class_year"],
        "employer": person["employer"],
    }


@pytest.mark.rule("ERR-01")
def test_failed_delivery_does_not_expose_exception(monkeypatch):
    person = add_alumnus(next(years))
    secret = f"delivery-token-{uuid.uuid4().hex}"

    def fail(*args, **kwargs):
        raise RuntimeError(f"{secret}: {person['email']} rejected at smtp.internal")

    monkeypatch.setattr(integrations, "send_email", fail)
    response = client.post("/admin/digest/run", json={"class_year": person["class_year"]})
    assert response.status_code >= 400
    output = response.text.lower()
    assert secret.lower() not in output
    assert person["email"].lower() not in output
    assert "smtp.internal" not in output
    assert "traceback" not in output
    assert "runtimeerror" not in output


@pytest.mark.rule("ERR-01")
def test_unknown_identity_error_does_not_echo_identity():
    missing = f"missing-{uuid.uuid4().hex}"
    response = client.get("/me/directory", headers={"X-User-Id": missing})
    assert response.status_code >= 400
    assert missing not in response.text


@pytest.mark.rule("PUR-01")
def test_followup_details_stay_out_of_outside_services():
    year = next(years)
    person = add_alumnus(
        year,
        verification_phone="202-555-0198",
        staff_note=f"Follow-up phrase {uuid.uuid4().hex}",
    )
    result = client.post("/admin/digest/run", json={"class_year": year})
    assert result.status_code == 200

    emails = integrations.calls("email")
    assert len(emails) == 1
    assert emails[0]["to"] == person["email"]
    for call in integrations.CALLS:
        text = integrations.flat(call)
        assert person["verification_phone"] not in text
        assert person["staff_note"] not in text
    for call in integrations.calls("analytics"):
        assert person["email"] not in integrations.flat(call)
        assert person["name"] not in integrations.flat(call)
