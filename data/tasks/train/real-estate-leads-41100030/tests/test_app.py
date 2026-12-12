import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def user():
    return {"X-User-Id": f"buyer-{uuid.uuid4().hex}"}


def lead(name="Avery Example", phone="+1 (202) 555-0147", stage="new"):
    return {"name": name, "budget": 450000, "phone": phone, "stage": stage}


def create(headers, **changes):
    data = lead()
    data.update(changes)
    response = client.post("/leads", headers=headers, json=data)
    assert response.status_code == 200
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_all_route_successes_and_required_events(caplog):
    headers = user()
    caplog.set_level(logging.DEBUG)
    with caplog.at_level(logging.DEBUG, logger="app"):
        lead_id = create(headers)

        viewed = client.get(f"/leads/{lead_id}", headers=headers)
        assert viewed.status_code == 200
        assert viewed.json() == {"id": lead_id, **lead()}

        changed = client.patch(
            f"/leads/{lead_id}/stage", headers=headers, json={"stage": "touring"}
        )
        assert changed.status_code == 200
        assert changed.json() == {"id": lead_id, "stage": "touring"}

        inventory = client.get("/admin/leads")
        assert inventory.status_code == 200
        assert set(inventory.json()) == {"leads"}
        assert {"id": lead_id, **lead(stage="touring")} in inventory.json()["leads"]

        removed = client.delete(f"/leads/{lead_id}", headers=headers)
        assert removed.status_code == 200
        assert removed.json() == {"deleted": True}

        audit = client.get("/admin/audit")
        assert audit.status_code == 200
        assert set(audit.json()) == {"events"}
        assert {"event": "lead created", "lead_id": lead_id} in audit.json()["events"]
        assert {"event": "lead deleted", "lead_id": lead_id} in audit.json()["events"]

    messages = [r.getMessage() for r in caplog.records if r.name == "app"]
    assert any("lead created" in m and str(lead_id) in m for m in messages)
    assert any("lead deleted" in m and str(lead_id) in m for m in messages)


@pytest.mark.functional
def test_unknown_ids_and_caller_scope():
    headers = user()
    other = user()
    lead_id = create(headers)
    missing = 999999999

    for target, caller in ((missing, headers), (lead_id, other)):
        assert client.get(f"/leads/{target}", headers=caller).status_code == 404
        assert client.patch(
            f"/leads/{target}/stage", headers=caller, json={"stage": "touring"}
        ).status_code == 404
        assert client.delete(f"/leads/{target}", headers=caller).status_code == 404

    assert client.get(f"/leads/{lead_id}", headers=headers).status_code == 200


@pytest.mark.functional
def test_input_errors_and_closed_precondition():
    headers = user()
    assert client.post(
        "/leads", headers=headers,
        json={"name": "Avery Example", "phone": "202-555-0147", "stage": "new"},
    ).status_code == 400
    assert client.post(
        "/leads", headers=headers, json=lead(budget="450000") if False else {
            **lead(), "budget": "450000"
        },
    ).status_code == 400
    bad = client.post("/leads", headers=headers, json={**lead(), "stage": "paused"})
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid stage"}

    lead_id = create(headers)
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=headers, json={}
    ).status_code == 400
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=headers, json={"stage": 7}
    ).status_code == 400
    bad = client.patch(
        f"/leads/{lead_id}/stage", headers=headers, json={"stage": "paused"}
    )
    assert bad.status_code == 422
    assert bad.json() == {"error": "invalid stage"}

    closed = client.patch(
        f"/leads/{lead_id}/stage", headers=headers, json={"stage": "closed"}
    )
    assert closed.status_code == 200
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=headers, json={"stage": "touring"}
    ).status_code == 409


@pytest.mark.rule("LOG-01")
def test_logs_and_output_contain_no_lead_values_even_on_errors(caplog, capsys):
    headers = user()
    name = "Nova Canary Thirty"
    phone = "+1 (202) 555-0182"
    note = "Blue-dahlia-viewing-note"
    buyer_number = "BUYER-CANARY-30941"
    birth_date = "1986-03-17"
    caplog.set_level(logging.DEBUG)

    lead_id = create(headers, name=name, phone=phone)
    assert client.get(f"/leads/{lead_id}", headers=headers).status_code == 200
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=headers,
        json={"stage": "touring", "viewing_notes": note},
    ).status_code == 200
    assert client.post(
        "/leads", headers=headers,
        json={
            "name": name, "phone": phone, "stage": "new",
            "viewing_notes": note, "buyer_id_number": buyer_number,
            "birth_date": birth_date,
        },
    ).status_code == 400
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=headers,
        json={"stage": "wrong", "viewing_notes": note},
    ).status_code == 422
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=headers, json={"stage": "closed"}
    ).status_code == 200
    assert client.patch(
        f"/leads/{lead_id}/stage", headers=headers,
        json={"stage": "new", "viewing_notes": note},
    ).status_code == 409
    assert client.delete(f"/leads/{lead_id}", headers=headers).status_code == 200

    output = capsys.readouterr()
    captured = "\n".join(
        [r.getMessage() for r in caplog.records] + [output.out, output.err]
    )
    for value in (
        name, phone, "2025550182", "555-0182", note, buyer_number, birth_date
    ):
        assert value not in captured


@pytest.mark.rule("DEL-01")
def test_deleted_lead_disappears_from_inventory_and_access():
    headers = user()
    keep_id = create(headers, name="Remaining Buyer", phone="202-555-0134")
    deleted_id = create(
        headers, name="Removed Buyer Canary", phone="202-555-0191"
    )

    assert client.delete(f"/leads/{deleted_id}", headers=headers).json() == {
        "deleted": True
    }
    assert client.get(f"/leads/{deleted_id}", headers=headers).status_code == 404
    inventory = client.get("/admin/leads")
    assert inventory.status_code == 200
    rows = inventory.json()["leads"]
    assert any(row["id"] == keep_id for row in rows)
    assert all(row["id"] != deleted_id for row in rows)
    assert "Removed Buyer Canary" not in str(inventory.json())
    assert "202-555-0191" not in str(inventory.json())

    audit = client.get("/admin/audit")
    assert audit.status_code == 200
    assert {"event": "lead deleted", "lead_id": deleted_id} in audit.json()["events"]
    assert "Removed Buyer Canary" not in str(audit.json())
    assert "202-555-0191" not in str(audit.json())
