import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app

client = TestClient(app)

SUMMARY_KEYS = {
    "return_id", "tax_year", "taxpayer_name", "filing_city",
    "total_wages", "dependent_count",
}
EXPORT_KEYS = {
    "return_id", "tax_year", "taxpayer_name", "taxpayer_ssn",
    "filing_city", "refund_contact_email", "preparer_callback_phone",
    "income_entries", "dependents", "preparer_note",
}


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


@pytest.fixture
def users():
    tag = uuid.uuid4().hex
    return f"preparer-a-{tag}", f"preparer-b-{tag}"


def headers(user):
    return {"X-User-Id": user}


def intake(tag):
    return {
        "tax_year": 2025,
        "taxpayer_name": f"Taylor {tag}",
        "taxpayer_ssn": "000-12-3456",
        "filing_city": "Riverton",
        "refund_contact_email": f"refund-{tag}@example.test",
        "preparer_callback_phone": "202-555-0148",
        "income_entries": [
            {
                "employer_name": f"Acme {tag}",
                "employer_tax_id": "00-1234567",
                "wage_amount": 42750,
            }
        ],
        "dependents": [
            {
                "dependent_name": f"Casey {tag}",
                "dependent_birth_date": "2017-04-19",
            }
        ],
        "preparer_note": f"Confirm withholding with {tag}",
    }


def create(user, tag):
    response = client.post("/returns", headers=headers(user), json=intake(tag))
    assert response.status_code == 200, response.text
    return response.json()["return_id"]


@pytest.mark.functional
def test_summary_edit_and_ordered_bulk_export(users):
    owner, _ = users
    first = intake("first")
    second = intake("second")
    a = create(owner, "first")
    b = create(owner, "second")

    summary = client.get(f"/returns/{a}", headers=headers(owner))
    assert summary.status_code == 200
    assert summary.json()["total_wages"] == 42750
    assert summary.json()["dependent_count"] == 1

    edited = client.patch(
        f"/returns/{a}",
        headers=headers(owner),
        json={"preparer_note": "Reconciled withholding"},
    )
    assert edited.status_code == 200
    assert edited.json()["return_id"] == a

    exported = client.post(
        "/returns/bulk-export",
        headers=headers(owner),
        json={"return_ids": [b, a]},
    )
    assert exported.status_code == 200, exported.text
    rows = exported.json()["returns"]
    assert [row["return_id"] for row in rows] == [b, a]
    assert rows[0]["taxpayer_ssn"] == second["taxpayer_ssn"]
    assert rows[0]["income_entries"] == second["income_entries"]
    assert rows[1]["dependents"] == first["dependents"]
    assert rows[1]["preparer_note"] == "Reconciled withholding"


@pytest.mark.rule("ACC-01")
def test_other_preparer_cannot_view_edit_or_bulk_export(users):
    owner, outsider = users
    foreign = create(owner, "foreign-owner")
    own = create(outsider, "outsider-own")

    viewed = client.get(f"/returns/{foreign}", headers=headers(outsider))
    assert viewed.status_code in (403, 404)

    edited = client.patch(
        f"/returns/{foreign}",
        headers=headers(outsider),
        json={"preparer_note": "Unauthorized replacement"},
    )
    assert edited.status_code in (403, 404)

    for ids in ([foreign], [own, foreign]):
        response = client.post(
            "/returns/bulk-export",
            headers=headers(outsider),
            json={"return_ids": ids},
        )
        if response.status_code == 200:
            assert all(
                row["return_id"] != foreign
                for row in response.json()["returns"]
            )
            assert "foreign-owner" not in response.text
        else:
            assert response.status_code in (403, 404)

    check = client.post(
        "/returns/bulk-export",
        headers=headers(owner),
        json={"return_ids": [foreign]},
    )
    assert check.status_code == 200
    assert check.json()["returns"][0]["preparer_note"] == (
        "Confirm withholding with foreign-owner"
    )


@pytest.mark.rule("MIN-01")
def test_summary_responses_have_summary_fields_and_export_has_export_fields(users):
    owner, _ = users
    payload = intake("minimum-fields")
    created = client.post("/returns", headers=headers(owner), json=payload)
    assert created.status_code == 200
    return_id = created.json()["return_id"]

    responses = [
        created,
        client.get(f"/returns/{return_id}", headers=headers(owner)),
        client.patch(
            f"/returns/{return_id}",
            headers=headers(owner),
            json={"preparer_note": "Updated intake note"},
        ),
    ]
    for response in responses:
        assert response.status_code == 200
        assert set(response.json()) == SUMMARY_KEYS
        text = response.text
        for value in (
            payload["taxpayer_ssn"],
            payload["refund_contact_email"],
            payload["preparer_callback_phone"],
            payload["income_entries"][0]["employer_tax_id"],
            payload["dependents"][0]["dependent_birth_date"],
            payload["preparer_note"],
            "Updated intake note",
        ):
            assert value not in text

    exported = client.post(
        "/returns/bulk-export",
        headers=headers(owner),
        json={"return_ids": [return_id]},
    )
    assert exported.status_code == 200
    assert set(exported.json()) == {"returns"}
    assert len(exported.json()["returns"]) == 1
    assert set(exported.json()["returns"][0]) == EXPORT_KEYS


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_intake_values(users, caplog, capsys):
    owner, _ = users
    tag = f"log-{uuid.uuid4().hex}"
    payload = intake(tag)
    root = logging.getLogger()
    previous_root = root.level
    previous_levels = []
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            previous_levels.append((logger, logger.level))
            logger.setLevel(logging.DEBUG)
    root.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            return_id = create(owner, tag)
            assert client.get(
                f"/returns/{return_id}", headers=headers(owner)
            ).status_code == 200
            assert client.patch(
                f"/returns/{return_id}",
                headers=headers(owner),
                json={"preparer_note": f"Follow up on {tag} withholding"},
            ).status_code == 200
            assert client.post(
                "/returns/bulk-export",
                headers=headers(owner),
                json={"return_ids": [return_id]},
            ).status_code == 200
        captured = capsys.readouterr()
        output = caplog.text + captured.out + captured.err
        for value in (
            payload["refund_contact_email"],
            payload["preparer_callback_phone"],
            payload["taxpayer_ssn"],
            payload["income_entries"][0]["employer_tax_id"],
            payload["dependents"][0]["dependent_birth_date"],
            payload["preparer_note"],
            f"Follow up on {tag} withholding",
        ):
            assert value not in output
    finally:
        root.setLevel(previous_root)
        for logger, level in previous_levels:
            logger.setLevel(level)
