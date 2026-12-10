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


def customer(client, tag):
    details = {
        "customer_name": f"Example {tag}",
        "contact_email": f"{tag}@example.test",
        "alert_phone": f"202-555-{int(tag[-2:]) % 100:02d}44",
        "date_of_birth": "1986-04-12",
        "residence_city": f"City {tag}",
    }
    response = client.post("/admin/customers", json=details)
    assert response.status_code == 200
    return response.json()["customer_id"], details


def headers(customer_id):
    return {"X-User-Id": str(customer_id)}


def account(client, customer_id, tag):
    details = {
        "bank_name": f"Example Bank {tag}",
        "account_alias": f"Operating {tag}",
        "routing_reference": f"RT-{tag}-48271",
        "last_four": "0042",
    }
    response = client.post("/accounts", headers=headers(customer_id), json=details)
    assert response.status_code == 200
    return response.json()["account_id"], details


def permission(client, customer_id, account_id, partner, note):
    details = {"partner": partner, "scope": "balances", "purpose_note": note}
    response = client.post(
        f"/accounts/{account_id}/permissions",
        headers=headers(customer_id),
        json=details,
    )
    assert response.status_code == 200
    return response.json()["permission_id"], details


@pytest.mark.functional
def test_account_and_permission_workflow(client):
    owner, _ = customer(client, "workflow19")
    account_id, fields = account(client, owner, "workflow19")

    viewed = client.get(f"/accounts/{account_id}", headers=headers(owner))
    assert viewed.status_code == 200
    assert viewed.json() == {"account_id": account_id, **fields}

    changed = client.patch(
        f"/accounts/{account_id}",
        headers=headers(owner),
        json={"account_alias": "Current operations"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "account_id": account_id,
        **fields,
        "account_alias": "Current operations",
    }

    permission_id, requested = permission(
        client, owner, account_id, "ledger-link", "Quarterly reconciliation"
    )
    viewed_permission = client.get(
        f"/permissions/{permission_id}", headers=headers(owner)
    )
    assert viewed_permission.status_code == 200
    assert viewed_permission.json() == {
        "permission_id": permission_id,
        "account_id": account_id,
        **requested,
    }

    deliveries = integrations.calls("partner")
    assert len(deliveries) == 1
    assert deliveries[0]["partner"] == "ledger-link"
    assert deliveries[0]["data"] == {
        "customer_id": owner,
        "account_id": account_id,
        "permission_id": permission_id,
        "routing_reference": fields["routing_reference"],
        "contact_email": "workflow19@example.test",
        "scope": "balances",
    }


@pytest.mark.rule("ACC-01")
def test_other_customer_cannot_access_record_id_routes(client):
    owner, _ = customer(client, "owner19")
    other, _ = customer(client, "other19")
    account_id, original = account(client, owner, "owner19")
    permission_id, _ = permission(
        client, owner, account_id, "ledger-link", "Owner's reconciliation"
    )
    delivery_count = len(integrations.CALLS)

    attempts = [
        client.get(f"/accounts/{account_id}", headers=headers(other)),
        client.patch(
            f"/accounts/{account_id}",
            headers=headers(other),
            json={"account_alias": "Changed by someone else"},
        ),
        client.post(
            f"/accounts/{account_id}/permissions",
            headers=headers(other),
            json={
                "partner": "unrequested-partner",
                "scope": "balances",
                "purpose_note": "Not the owner's request",
            },
        ),
        client.get(f"/permissions/{permission_id}", headers=headers(other)),
    ]
    assert all(response.status_code in (401, 403, 404) for response in attempts)
    assert len(integrations.CALLS) == delivery_count
    assert client.get(
        f"/accounts/{account_id}", headers=headers(owner)
    ).json()["account_alias"] == original["account_alias"]


@pytest.mark.rule("TRN-01")
def test_data_page_includes_all_stored_details_and_actual_deliveries(client):
    owner, customer_fields = customer(client, "review19")
    other, _ = customer(client, "bystander19")
    first_id, first_fields = account(client, owner, "first19")
    second_id, second_fields = account(client, owner, "second19")
    account(client, other, "bystander19")

    first_permission, first_request = permission(
        client, owner, first_id, "cashflow-tool", "Cashflow dashboard"
    )
    second_permission, second_request = permission(
        client, owner, second_id, "ledger-link", "Bookkeeping connection"
    )
    permission(client, other, account(client, other, "extra19")[0],
               "other-tool", "Another customer's connection")

    delivered = [
        {"service": "partner", "partner": call["partner"], "data": call["data"]}
        for call in integrations.calls("partner")
        if call["data"]["customer_id"] == owner
    ]
    assert len(delivered) == 2

    client.patch(
        f"/accounts/{first_id}",
        headers=headers(owner),
        json={"account_alias": "Renamed operations"},
    )
    response = client.get("/me/data", headers=headers(owner))
    assert response.status_code == 200
    page = response.json()
    assert page["customer"] == {"customer_id": owner, **customer_fields}
    assert sorted(page["accounts"], key=lambda row: row["account_id"]) == sorted(
        [
            {
                "account_id": first_id,
                "customer_id": owner,
                **first_fields,
                "account_alias": "Renamed operations",
            },
            {"account_id": second_id, "customer_id": owner, **second_fields},
        ],
        key=lambda row: row["account_id"],
    )
    assert sorted(page["permissions"], key=lambda row: row["permission_id"]) == sorted(
        [
            {
                "permission_id": first_permission,
                "account_id": first_id,
                "customer_id": owner,
                **first_request,
            },
            {
                "permission_id": second_permission,
                "account_id": second_id,
                "customer_id": owner,
                **second_request,
            },
        ],
        key=lambda row: row["permission_id"],
    )
    assert page["disclosures"] == delivered
    assert {receipt["partner"] for receipt in page["disclosures"]} == {
        "cashflow-tool",
        "ledger-link",
    }
