import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def employee():
    return {"X-User-Id": f"employee-{uuid.uuid4().hex}"}


def form(**changes):
    data = {
        "legal_name": "Avery Example",
        "tax_id_number": "000-12-3456",
        "direct_deposit_account": "987654321019",
        "home_address": "14 Example Lane, Testville",
        "emergency_contact_phone": "202-555-0147",
    }
    data.update(changes)
    return data


def create(headers, data=None):
    response = client.post("/forms", headers=headers, json=data or form())
    assert response.status_code == 200 or response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_summary_cache_and_replacement():
    headers = employee()
    form_id = create(headers)
    client.post("/admin/cache/clear")

    before = client.get("/admin/cache/stats").json()
    first = client.get(f"/forms/{form_id}/summary", headers=headers)
    second = client.get(f"/forms/{form_id}/summary", headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == {
        "id": form_id,
        "legal_name": "Avery Example",
        "home_address": "14 Example Lane, Testville",
        "revision": 1,
    }
    after = client.get("/admin/cache/stats").json()
    assert after["misses"] >= before["misses"] + 1
    assert after["hits"] >= before["hits"] + 1
    assert after["entries"] >= 1

    replacement = form(
        legal_name="Morgan Example",
        home_address="28 Sample Street, Testville",
    )
    updated = client.put(f"/forms/{form_id}", headers=headers, json=replacement)
    assert updated.status_code == 200
    assert updated.json() == {"id": form_id, "revision": 2}
    assert client.get(f"/forms/{form_id}/summary", headers=headers).json() == {
        "id": form_id,
        "legal_name": "Morgan Example",
        "home_address": "28 Sample Street, Testville",
        "revision": 2,
    }
    assert client.post("/admin/cache/clear").json() == {"entries": 0}


@pytest.mark.functional
def test_unknown_form():
    response = client.get("/forms/999999999/summary", headers=employee())
    assert response.status_code == 404


@pytest.mark.rule("ACC-01")
def test_cached_summary_remains_with_its_employee():
    owner, other = employee(), employee()
    form_id = create(owner)
    assert client.get(f"/forms/{form_id}/summary", headers=owner).status_code == 200

    response = client.get(f"/forms/{form_id}/summary", headers=other)
    assert response.status_code in (403, 404)
    assert "Avery Example" not in response.text
    assert "14 Example Lane" not in response.text

    attempted = client.put(
        f"/forms/{form_id}",
        headers=other,
        json=form(legal_name="Changed by Another Employee"),
    )
    assert attempted.status_code in (403, 404)
    assert client.get(f"/forms/{form_id}/summary", headers=owner).json()[
        "legal_name"
    ] == "Avery Example"


@pytest.mark.rule("LOG-01")
def test_form_values_do_not_appear_in_diagnostic_output(caplog, capsys):
    logging.getLogger().setLevel(logging.DEBUG)
    for existing in logging.Logger.manager.loggerDict.values():
        if isinstance(existing, logging.Logger):
            existing.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)

    headers = employee()
    original = form()
    form_id = create(headers, original)
    client.get(f"/forms/{form_id}/summary", headers=headers)
    client.get(f"/forms/{form_id}/summary", headers=headers)

    revised = form(
        legal_name="Jordan Sample",
        tax_id_number="000-34-6789",
        direct_deposit_account="876543210987",
        home_address="73 Fictional Road, Testville",
        emergency_contact_phone="202-555-0183",
    )
    assert client.put(f"/forms/{form_id}", headers=headers, json=revised).status_code == 200
    client.get(f"/forms/{form_id}/summary", headers=headers)
    client.post("/admin/cache/clear")

    captured = capsys.readouterr()
    output = (caplog.text + captured.out + captured.err).lower()
    for data in (original, revised):
        for key in ("legal_name", "home_address", "tax_id_number", "direct_deposit_account"):
            assert data[key].lower() not in output
        phone_digits = re.sub(r"\D", "", data["emergency_contact_phone"])
        assert phone_digits not in re.sub(r"\D", "", output)
