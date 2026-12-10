import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def user():
    return "reviewer-" + uuid.uuid4().hex


def headers(who):
    return {"X-User-Id": who}


def rows():
    return [
        {
            "destination_account": "FAKE-ACCT-74129",
            "counterparty_name": "Example Clearing One",
            "amount": 71.25,
            "currency": "USD",
            "review_note": "Check duplicate reference ZQ-19",
        },
        {
            "destination_account": "FAKE-ACCT-85306",
            "counterparty_name": "Example Clearing Two",
            "amount": 402.0,
            "currency": "EUR",
            "review_note": "Awaiting desk review ZQ-20",
        },
    ]


def make_import(client, who, data=None):
    response = client.post("/imports", headers=headers(who), json={"rows": data or rows()})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_import_and_review_workflow(client):
    who = user()
    source = rows()
    batch = make_import(client, who, source)
    assert set(batch) == {"import_id", "transfer_ids", "count"}
    assert batch["count"] == 2
    assert len(batch["transfer_ids"]) == 2

    got_batch = client.get(f"/imports/{batch['import_id']}", headers=headers(who))
    assert got_batch.status_code == 200
    assert got_batch.json() == batch

    listing = client.get("/transfers", headers=headers(who))
    assert listing.status_code == 200
    entries = listing.json()["transfers"]
    assert {item["transfer_id"] for item in entries} == set(batch["transfer_ids"])
    assert all(item["status"] == "queued" for item in entries)

    transfer_id = batch["transfer_ids"][0]
    detail = client.get(f"/transfers/{transfer_id}", headers=headers(who))
    assert detail.status_code == 200
    assert detail.json() == {
        "transfer_id": transfer_id,
        "import_id": batch["import_id"],
        **source[0],
        "status": "queued",
    }

    changed = client.put(
        f"/transfers/{transfer_id}/review",
        headers=headers(who),
        json={"status": "investigating", "review_note": "Matched desk ticket ZQ-19"},
    )
    assert changed.status_code == 200
    assert changed.json() == {
        "transfer_id": transfer_id,
        "status": "investigating",
        "review_note": "Matched desk ticket ZQ-19",
    }
    assert client.get(f"/transfers/{transfer_id}", headers=headers(who)).json()[
        "review_note"
    ] == "Matched desk ticket ZQ-19"

    calls = integrations.calls("partner")
    assert len(calls) == 2
    assert calls[0]["partner"] == "screening"
    assert calls[0]["data"] == {
        "transfer_id": transfer_id,
        "destination_account": source[0]["destination_account"],
        "counterparty_name": source[0]["counterparty_name"],
        "amount": source[0]["amount"],
        "currency": source[0]["currency"],
    }


@pytest.mark.rule("TRN-01")
def test_your_data_covers_batches_transfers_and_screening_deliveries(client):
    who, other = user(), user()
    source = rows()
    first = make_import(client, who, source)
    second = make_import(client, who, [dict(source[0], destination_account="FAKE-ACCT-97531")])
    foreign = make_import(client, other)

    new_note = "Review completed under ticket ZQ-55"
    response = client.put(
        f"/transfers/{first['transfer_ids'][1]}/review",
        headers=headers(who),
        json={"status": "resolved", "review_note": new_note},
    )
    assert response.status_code == 200

    result = client.get("/your-data", headers=headers(who))
    assert result.status_code == 200
    data = result.json()
    assert set(data) == {"imports", "transfers", "outbound"}

    batches = {entry["import_id"]: entry for entry in data["imports"]}
    assert set(batches) == {first["import_id"], second["import_id"]}
    for batch in (first, second):
        assert batches[batch["import_id"]] == {
            "import_id": batch["import_id"],
            "owner_id": who,
            "transfer_ids": batch["transfer_ids"],
        }

    transfers = {entry["transfer_id"]: entry for entry in data["transfers"]}
    assert set(transfers) == set(first["transfer_ids"] + second["transfer_ids"])
    assert transfers[first["transfer_ids"][0]] == {
        "transfer_id": first["transfer_ids"][0],
        "import_id": first["import_id"],
        "owner_id": who,
        **source[0],
        "status": "queued",
    }
    assert transfers[first["transfer_ids"][1]]["review_note"] == new_note
    assert transfers[first["transfer_ids"][1]]["status"] == "resolved"
    assert transfers[second["transfer_ids"][0]]["destination_account"] == "FAKE-ACCT-97531"

    assert {
        (entry["transfer_id"], entry["service"], entry["recipient"])
        for entry in data["outbound"]
    } == {
        (transfer_id, "partner", "screening")
        for transfer_id in first["transfer_ids"] + second["transfer_ids"]
    }
    assert foreign["import_id"] not in repr(data)


@pytest.mark.rule("ACC-01")
def test_record_ids_cannot_cross_reviewers(client):
    owner, stranger = user(), user()
    batch = make_import(client, owner)
    transfer_id = batch["transfer_ids"][0]

    own = client.get(f"/imports/{batch['import_id']}", headers=headers(owner))
    assert own.status_code == 200

    for path in (f"/imports/{batch['import_id']}", f"/transfers/{transfer_id}"):
        denied = client.get(path, headers=headers(stranger))
        assert denied.status_code in (403, 404)
        assert "FAKE-ACCT-74129" not in denied.text
        assert batch["import_id"] not in denied.text

    denied_change = client.put(
        f"/transfers/{transfer_id}/review",
        headers=headers(stranger),
        json={"status": "resolved", "review_note": "Unauthorized change"},
    )
    assert denied_change.status_code in (403, 404)
    assert client.get(f"/transfers/{transfer_id}", headers=headers(owner)).json()[
        "status"
    ] == "queued"

    listed = client.get("/transfers", headers=headers(stranger))
    page = client.get("/your-data", headers=headers(stranger))
    assert listed.status_code == page.status_code == 200
    assert transfer_id not in repr(listed.json())
    assert transfer_id not in repr(page.json())


@pytest.mark.rule("ACC-01")
def test_import_id_remains_scoped_after_multiple_users_import(client):
    first, second = user(), user()
    a = make_import(client, first)
    b = make_import(client, second)
    assert client.get(f"/imports/{b['import_id']}", headers=headers(second)).status_code == 200
    assert client.get(f"/imports/{b['import_id']}", headers=headers(first)).status_code in (403, 404)
    assert client.get(f"/imports/{a['import_id']}", headers=headers(second)).status_code in (403, 404)
