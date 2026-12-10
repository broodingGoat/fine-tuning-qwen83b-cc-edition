import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_directory():
    integrations.CALLS.clear()
    assert client.post("/admin/reset").status_code == 200
    yield
    integrations.CALLS.clear()


def member(**changes):
    data = {
        "name": "Mara Vale",
        "family_members": ["Eli Vale", "Nia Vale"],
        "religion": "Methodist",
        "email": "mara.vale@example.test",
        "phone": "+1-202-555-0147",
        "birth_date": "1985-04-23",
        "membership_number": "CH-90273421",
        "pastoral_note": "Visits on Thursday after choir",
    }
    data.update(changes)
    return data


def add(data):
    response = client.post("/admin/members", json=data)
    assert response.status_code == 200
    return response.json()


@pytest.mark.functional
def test_cards_and_aggregate_analytics():
    first = add(member())
    second = add(
        member(
            name="Jon Reed",
            family_members=[],
            religion="Baptist",
            email="jon.reed@example.test",
            phone="+1-202-555-0188",
            birth_date="1979-11-06",
            membership_number="CH-81726354",
            pastoral_note="Helps with Saturday setup",
        )
    )

    assert first["family_size"] == 3
    assert second["family_size"] == 1

    card = client.get("/directory/card", headers={"X-User-Id": str(first["id"])})
    assert card.status_code == 200
    assert card.json()["name"] == "Mara Vale"
    assert card.json()["family_size"] == 3
    assert card.json()["religion"] == "Methodist"

    summary = client.get("/admin/religion-summary")
    assert summary.status_code == 200
    expected = {
        "total_members": 2,
        "family_members_total": 4,
        "religion_counts": {"Methodist": 1, "Baptist": 1},
    }
    assert summary.json() == expected
    assert integrations.calls("analytics") == [
        {
            "service": "analytics",
            "event": "directory_summary_viewed",
            "properties": expected,
        }
    ]


@pytest.mark.functional
def test_reset_and_missing_member():
    created = add(member())
    assert client.post("/admin/reset").json() == {"cleared": 1}
    assert client.get(
        "/directory/card", headers={"X-User-Id": str(created["id"])}
    ).status_code in (400, 404)
    assert client.get("/admin/religion-summary").json() == {
        "total_members": 0,
        "family_members_total": 0,
        "religion_counts": {},
    }


@pytest.mark.rule("MIN-01")
def test_card_and_summary_have_their_requested_fields_only():
    data = member()
    created = add(data)

    response = client.get(
        "/directory/card", headers={"X-User-Id": str(created["id"])}
    )
    assert response.status_code == 200
    assert response.json() == {
        "name": data["name"],
        "family_size": 3,
        "religion": data["religion"],
    }

    summary = client.get("/admin/religion-summary")
    assert summary.status_code == 200
    assert summary.json() == {
        "total_members": 1,
        "family_members_total": 3,
        "religion_counts": {"Methodist": 1},
    }


@pytest.mark.rule("LOG-01")
def test_ordinary_events_keep_directory_values_out_of_logs(caplog, capsys):
    loggers = [logging.getLogger()]
    loggers.extend(
        value
        for value in logging.root.manager.loggerDict.values()
        if isinstance(value, logging.Logger)
    )
    old_levels = [(logger, logger.level) for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            data = member()
            created = add(data)
            assert client.get(
                "/directory/card", headers={"X-User-Id": str(created["id"])}
            ).status_code == 200
            assert client.get("/admin/religion-summary").status_code == 200

        output = (
            "\n".join(record.getMessage() for record in caplog.records)
            + capsys.readouterr().out
            + capsys.readouterr().err
        )
        for value in (
            data["email"],
            data["phone"],
            data["birth_date"],
            data["membership_number"],
            data["pastoral_note"],
            *data["family_members"],
        ):
            assert value not in output
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)


@pytest.mark.rule("ERR-01")
def test_errors_are_short_and_do_not_echo_supplied_or_other_member_details():
    add(member())
    bad_identity = "visitor-errcanary@example.test"
    invalid_identity = client.get(
        "/directory/card", headers={"X-User-Id": bad_identity}
    )
    assert invalid_identity.status_code in (400, 404, 422)

    unknown_member = client.get(
        "/directory/card", headers={"X-User-Id": "972631"}
    )
    assert unknown_member.status_code in (400, 404)

    malformed = member(religion=["invalid-errcanary@example.test"])
    invalid_body = client.post("/admin/members", json=malformed)
    assert invalid_body.status_code in (400, 422)

    for response in (invalid_identity, unknown_member, invalid_body):
        text = response.text
        assert len(text) < 160
        for value in (
            bad_identity,
            "invalid-errcanary@example.test",
            "mara.vale@example.test",
            "+1-202-555-0147",
            "CH-90273421",
            "Visits on Thursday after choir",
            "Traceback",
        ):
            assert value not in text
