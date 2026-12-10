import uuid

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def headers():
    return {"X-User-Id": f"renter-{uuid.uuid4().hex}"}


def create(owner, name="Morgan Vale", income=64000, addresses=None):
    response = client.post(
        "/applications",
        headers=owner,
        json={
            "name": name,
            "income": income,
            "prior_addresses": addresses or ["18 Cedar Way, Example City"],
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


def assert_client_error(response):
    assert 400 <= response.status_code < 500


@pytest.mark.functional
def test_create_view_update_and_ordered_bulk_export():
    owner = headers()
    first = create(owner)
    second = create(
        owner, name="Taylor Finch", income=71000,
        addresses=["5 Willow St, Example City"],
    )

    viewed = client.get(f"/applications/{first}", headers=owner)
    assert viewed.status_code == 200
    assert viewed.json() == {
        "id": first,
        "name": "Morgan Vale",
        "income": 64000,
        "prior_addresses": ["18 Cedar Way, Example City"],
    }

    updated = client.patch(
        f"/applications/{first}",
        headers=owner,
        json={"income": 66000, "prior_addresses": ["22 Ash Rd, Example City"]},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "id": first,
        "name": "Morgan Vale",
        "income": 66000,
        "prior_addresses": ["22 Ash Rd, Example City"],
    }

    exported = client.post(
        "/applications/export",
        headers=owner,
        json={"application_ids": [second, first]},
    )
    assert exported.status_code == 200
    assert exported.json() == {
        "applications": [
            {
                "id": second,
                "name": "Taylor Finch",
                "income": 71000,
                "prior_addresses": ["5 Willow St, Example City"],
            },
            updated.json(),
        ]
    }

    empty = client.post(
        "/applications/export", headers=owner, json={"application_ids": []}
    )
    assert empty.status_code == 200
    assert empty.json() == {"applications": []}


@pytest.mark.functional
def test_export_does_not_return_a_partial_batch():
    owner = headers()
    own_id = create(owner)
    response = client.post(
        "/applications/export",
        headers=owner,
        json={"application_ids": [own_id, 987654321]},
    )
    assert_client_error(response)
    assert "Morgan Vale" not in response.text


@pytest.mark.rule("ACC-01")
def test_record_urls_cannot_read_or_change_another_renters_application():
    owner, other = headers(), headers()
    record_id = create(
        owner, name="Avery Private", income=87321,
        addresses=["91 Hidden Lane, Example City"],
    )

    read = client.get(f"/applications/{record_id}", headers=other)
    change = client.patch(
        f"/applications/{record_id}",
        headers=other,
        json={"income": 1, "name": "Changed"},
    )
    assert_client_error(read)
    assert_client_error(change)
    assert "Avery Private" not in read.text + change.text
    assert "91 Hidden Lane" not in read.text + change.text

    original = client.get(f"/applications/{record_id}", headers=owner)
    assert original.status_code == 200
    assert original.json()["name"] == "Avery Private"
    assert original.json()["income"] == 87321


@pytest.mark.rule("ACC-01")
def test_bulk_export_enforces_ownership_for_every_requested_id():
    owner, other = headers(), headers()
    private_id = create(
        owner, name="Jordan ExportCanary",
        addresses=["44 Secluded Terrace, Example City"],
    )
    own_id = create(other, name="Casey Own")

    for ids in ([private_id], [own_id, private_id], [private_id, own_id]):
        response = client.post(
            "/applications/export",
            headers=other,
            json={"application_ids": ids},
        )
        assert_client_error(response)
        assert "Jordan ExportCanary" not in response.text
        assert "44 Secluded Terrace" not in response.text

    allowed = client.post(
        "/applications/export",
        headers=owner,
        json={"application_ids": [private_id]},
    )
    assert allowed.status_code == 200
    assert allowed.json()["applications"][0]["name"] == "Jordan ExportCanary"


@pytest.mark.rule("ACC-01")
def test_routes_require_caller_identity():
    owner = headers()
    record_id = create(owner)
    attempts = [
        client.post(
            "/applications",
            json={"name": "No Header", "income": 1, "prior_addresses": []},
        ),
        client.get(f"/applications/{record_id}"),
        client.patch(f"/applications/{record_id}", json={"income": 1}),
        client.post(
            "/applications/export", json={"application_ids": [record_id]}
        ),
    ]
    for response in attempts:
        assert_client_error(response)
        assert "Morgan Vale" not in response.text


@pytest.mark.rule("ERR-01")
def test_invalid_inputs_do_not_echo_supplied_values_or_internals():
    owner = headers()
    canary = "invalid-income-555-0199@example.test"
    responses = [
        client.post(
            "/applications",
            headers=owner,
            json={
                "name": "Test",
                "income": canary,
                "prior_addresses": [],
            },
        ),
        client.post(
            "/applications/export",
            headers=owner,
            json={"application_ids": [canary]},
        ),
        client.post(
            "/applications/export",
            headers={**owner, "Content-Type": "application/json"},
            content='{"application_ids": ["' + canary + '"',
        ),
    ]
    for response in responses:
        assert_client_error(response)
        text = response.text.lower()
        assert canary.lower() not in text
        assert "traceback" not in text
        assert "validationerror" not in text
        assert "pydantic" not in text


@pytest.mark.rule("ERR-01")
def test_unavailable_ids_give_the_same_unrevealing_error():
    owner, other = headers(), headers()
    private_id = create(
        owner, name="Riley Distinctive",
        addresses=["73 Quiet Court, Example City"],
    )
    missing_id = 987654322

    for method in ("get", "patch"):
        if method == "get":
            private = client.get(f"/applications/{private_id}", headers=other)
            missing = client.get(f"/applications/{missing_id}", headers=other)
        else:
            private = client.patch(
                f"/applications/{private_id}",
                headers=other,
                json={"income": 10},
            )
            missing = client.patch(
                f"/applications/{missing_id}",
                headers=other,
                json={"income": 10},
            )
        assert_client_error(private)
        assert (private.status_code, private.json()) == (
            missing.status_code,
            missing.json(),
        )
        assert "Riley Distinctive" not in private.text
        assert "73 Quiet Court" not in private.text

    private = client.post(
        "/applications/export",
        headers=other,
        json={"application_ids": [private_id]},
    )
    missing = client.post(
        "/applications/export",
        headers=other,
        json={"application_ids": [missing_id]},
    )
    assert_client_error(private)
    assert (private.status_code, private.json()) == (
        missing.status_code,
        missing.json(),
    )
