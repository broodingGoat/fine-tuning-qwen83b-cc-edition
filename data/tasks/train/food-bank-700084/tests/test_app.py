import itertools
import logging

import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)
numbers = itertools.count(1)


@pytest.fixture(autouse=True)
def clear_integrations():
    import integrations

    integrations.CALLS.clear()


def intake_data(**changes):
    n = next(numbers)
    data = {
        "contact_email": f"client84-{n}@example.test",
        "emergency_contact_phone": f"202-555-{n % 10000:04d}",
        "birth_date": "1991-04-17",
        "client_reference": f"FB-731-44-{n:04d}",
        "household_size": 3,
        "monthly_income": 1500,
        "street_address": f"84 Lantern Bend Apt {n}",
        "delivery_notes": f"Leave at violet bench {n}",
    }
    data.update(changes)
    return data


def create(user, data=None):
    data = data if data is not None else intake_data()
    response = client.post("/intakes", headers={"X-User-Id": user}, json=data)
    assert response.status_code == 201, response.text
    return response.json()["intake_id"], data


def assert_denied(response, other_person):
    assert response.status_code in (403, 404)
    text = response.text
    for value in (
        other_person["contact_email"],
        other_person["emergency_contact_phone"],
        other_person["birth_date"],
        other_person["client_reference"],
        other_person["street_address"],
        other_person["delivery_notes"],
    ):
        assert value not in text


@pytest.mark.functional
def test_create_read_and_staff_count():
    before = client.get("/admin/intakes/count")
    assert before.status_code == 200
    initial_count = before.json()["count"]

    data = intake_data()
    intake_id, _ = create("reader-84", data)
    response = client.get(f"/intakes/{intake_id}", headers={"X-User-Id": "reader-84"})
    assert response.status_code == 200
    assert response.json() == {"intake_id": intake_id, "status": "pending", **data}

    after = client.get("/admin/intakes/count")
    assert after.status_code == 200
    assert after.json() == {"count": initial_count + 1}


@pytest.mark.functional
def test_corrections_and_estimates():
    intake_id, _ = create("corrections-84")
    headers = {"X-User-Id": "corrections-84"}

    first = client.post(
        f"/intakes/{intake_id}/estimate", headers=headers, json={"service": "pantry"}
    )
    assert first.status_code == 200
    assert first.json() == {
        "intake_id": intake_id,
        "service": "pantry",
        "eligible": True,
        "weekly_boxes": 2,
    }

    changed = client.patch(
        f"/intakes/{intake_id}",
        headers=headers,
        json={"household_size": 1, "monthly_income": 1700},
    )
    assert changed.status_code == 200
    assert changed.json()["household_size"] == 1
    assert changed.json()["monthly_income"] == 1700
    assert set(changed.json()) == {
        "intake_id",
        "household_size",
        "monthly_income",
        "street_address",
        "delivery_notes",
    }

    second = client.post(
        f"/intakes/{intake_id}/estimate", headers=headers, json={"service": "delivery"}
    )
    assert second.status_code == 200
    assert second.json() == {
        "intake_id": intake_id,
        "service": "delivery",
        "eligible": False,
        "weekly_boxes": 0,
    }


@pytest.mark.functional
def test_validation_errors_and_atomic_corrections():
    bad = client.post(
        "/intakes",
        headers={"X-User-Id": "validation-84"},
        json=intake_data(household_size=0),
    )
    assert bad.status_code == 400
    assert isinstance(bad.json().get("detail"), str)

    intake_id, original = create("validation-84")
    headers = {"X-User-Id": "validation-84"}
    bad_patch = client.patch(
        f"/intakes/{intake_id}",
        headers=headers,
        json={"street_address": "99 Replacement Way", "monthly_income": -10},
    )
    assert bad_patch.status_code == 400
    saved = client.get(f"/intakes/{intake_id}", headers=headers).json()
    assert saved["street_address"] == original["street_address"]
    assert saved["monthly_income"] == original["monthly_income"]

    bad_service = client.post(
        f"/intakes/{intake_id}/estimate",
        headers=headers,
        json={"service": "unknown"},
    )
    assert bad_service.status_code == 400
    assert isinstance(bad_service.json().get("detail"), str)

    missing = client.get("/intakes/999999999", headers=headers)
    assert missing.status_code == 404
    assert isinstance(missing.json().get("detail"), str)


@pytest.mark.rule("ACC-01")
def test_another_caller_cannot_read_or_correct_an_intake():
    intake_id, other_person = create("owner-84")
    stranger = {"X-User-Id": "stranger-84"}

    assert_denied(client.get(f"/intakes/{intake_id}", headers=stranger), other_person)
    assert_denied(
        client.patch(
            f"/intakes/{intake_id}",
            headers=stranger,
            json={"street_address": "61 Unauthorized Avenue", "monthly_income": 0},
        ),
        other_person,
    )

    owner_view = client.get(
        f"/intakes/{intake_id}", headers={"X-User-Id": "owner-84"}
    )
    assert owner_view.status_code == 200
    assert owner_view.json()["street_address"] == other_person["street_address"]
    assert owner_view.json()["monthly_income"] == other_person["monthly_income"]


@pytest.mark.rule("ACC-01")
def test_estimate_is_also_scoped_to_the_caller():
    intake_id, other_person = create(
        "estimate-owner-84", intake_data(household_size=4, monthly_income=200)
    )
    assert_denied(
        client.post(
            f"/intakes/{intake_id}/estimate",
            headers={"X-User-Id": "estimate-stranger-84"},
            json={"service": "delivery"},
        ),
        other_person,
    )
    owner_response = client.post(
        f"/intakes/{intake_id}/estimate",
        headers={"X-User-Id": "estimate-owner-84"},
        json={"service": "delivery"},
    )
    assert owner_response.status_code == 200
    assert owner_response.json()["weekly_boxes"] == 2


def captured_output(caplog, capsys):
    streams = capsys.readouterr()
    return caplog.text + streams.out + streams.err


def enable_debug_capture(caplog):
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)


@pytest.mark.rule("LOG-01")
def test_normal_events_do_not_log_intake_values(caplog, capsys):
    enable_debug_capture(caplog)
    data = intake_data()
    intake_id, _ = create("log-owner-84", data)
    headers = {"X-User-Id": "log-owner-84"}

    assert client.get(f"/intakes/{intake_id}", headers=headers).status_code == 200
    assert client.patch(
        f"/intakes/{intake_id}",
        headers=headers,
        json={"delivery_notes": "Blue gate beside the violet bench"},
    ).status_code == 200
    assert client.post(
        f"/intakes/{intake_id}/estimate",
        headers=headers,
        json={"service": "pantry"},
    ).status_code == 200

    output = captured_output(caplog, capsys)
    for value in (
        data["contact_email"],
        data["emergency_contact_phone"],
        data["birth_date"],
        data["client_reference"],
        data["street_address"],
        data["delivery_notes"],
        "Blue gate beside the violet bench",
    ):
        assert value not in output


@pytest.mark.rule("LOG-01")
def test_rejected_submissions_and_corrections_do_not_log_values(caplog, capsys):
    intake_id, _ = create("error-log-owner-84")
    enable_debug_capture(caplog)
    caplog.clear()
    capsys.readouterr()

    invalid = intake_data(
        contact_email="failed-intake-84@example.test",
        emergency_contact_phone="415-555-0184",
        birth_date="1984-12-23",
        client_reference="FB-984-77-0184",
        street_address="184 Marigold Passage",
        delivery_notes="Call from the copper doorway",
        monthly_income=-1,
    )
    assert client.post(
        "/intakes", headers={"X-User-Id": "error-log-owner-84"}, json=invalid
    ).status_code == 400
    assert client.patch(
        f"/intakes/{intake_id}",
        headers={"X-User-Id": "error-log-owner-84"},
        json={
            "monthly_income": -2,
            "street_address": "284 Saffron Passage",
            "delivery_notes": "Use the silver side entrance",
        },
    ).status_code == 400

    output = captured_output(caplog, capsys)
    for value in (
        invalid["contact_email"],
        invalid["emergency_contact_phone"],
        invalid["birth_date"],
        invalid["client_reference"],
        invalid["street_address"],
        invalid["delivery_notes"],
        "284 Saffron Passage",
        "Use the silver side entrance",
    ):
        assert value not in output
