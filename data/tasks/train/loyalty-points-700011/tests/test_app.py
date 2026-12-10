import itertools
import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
_ids = itertools.count(820100)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def make_member():
    member_id = str(next(_ids))
    member = {
        "member_id": member_id,
        "name": f"Example Member {member_id}",
        "email": f"member{member_id}@example.test",
    }
    response = client.post("/admin/members", json=member)
    assert response.status_code == 200
    assert response.json() == {"member_id": member_id}
    return member


def add_purchase(member, item="Canvas tote", total=12.5):
    purchase_id = str(next(_ids))
    response = client.post(
        "/admin/purchases",
        json={
            "purchase_id": purchase_id,
            "member_id": member["member_id"],
            "item": item,
            "total": total,
        },
    )
    assert response.status_code == 200
    assert response.json() == {"purchase_id": purchase_id}
    return {"purchase_id": purchase_id, "item": item, "total": total}


@pytest.mark.functional
def test_bulk_export_and_receipt():
    first = make_member()
    second = make_member()
    purchase = add_purchase(first)

    receipts = integrations.calls("email")
    assert len(receipts) == 1
    assert receipts[0]["to"] == first["email"]
    assert purchase["item"] in receipts[0]["body"]
    assert str(purchase["total"]) in receipts[0]["body"]

    response = client.get("/admin/bulk-export")
    assert response.status_code == 200
    members = {row["member_id"]: row for row in response.json()["members"]}
    assert members[first["member_id"]] == {**first, "purchases": [purchase]}
    assert members[second["member_id"]] == {**second, "purchases": []}


@pytest.mark.functional
def test_account_data_route_and_unknown_member():
    member = make_member()
    purchase = add_purchase(member, item="Coffee beans", total=8.75)

    response = client.get(
        "/account/data", headers={"X-User-Id": member["member_id"]}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["member_id"] == member["member_id"]
    assert data["name"] == member["name"]
    assert data["email"] == member["email"]
    assert data["purchases"] == [purchase]
    assert isinstance(data["deliveries"], list)

    missing = client.get(
        "/account/data", headers={"X-User-Id": str(next(_ids))}
    )
    assert missing.status_code == 404


@pytest.mark.rule("TRN-01")
def test_account_data_reports_every_receipt_delivery():
    member = make_member()
    other = make_member()
    purchases = [
        add_purchase(member, item="Tea tin", total=6.25),
        add_purchase(member, item="Travel mug", total=19.0),
    ]
    add_purchase(other, item="Other member's basket", total=3.0)

    data = client.get(
        "/account/data", headers={"X-User-Id": member["member_id"]}
    ).json()
    assert data["name"] == member["name"]
    assert data["email"] == member["email"]
    assert data["purchases"] == purchases
    assert len(integrations.calls("email")) == 3
    assert data["deliveries"] == [
        {
            "service": "email",
            "purpose": "purchase_receipt",
            "fields_sent": ["email", "item", "total"],
        }
        for _ in purchases
    ]


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_write_member_values(caplog, capsys):
    caplog.set_level(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)

    member = make_member()
    item = f"Distinctive basket item {next(_ids)}"
    purchase = add_purchase(member, item=item, total=41.75)
    assert client.get("/admin/bulk-export").status_code == 200
    assert client.get(
        "/account/data", headers={"X-User-Id": member["member_id"]}
    ).status_code == 200

    output = capsys.readouterr()
    observed = "\n".join(record.getMessage() for record in caplog.records)
    observed += output.out + output.err
    assert any(record.name == "app" for record in caplog.records)
    for value in (
        member["name"],
        member["email"],
        member["member_id"],
        purchase["purchase_id"],
        item,
    ):
        assert value not in observed
