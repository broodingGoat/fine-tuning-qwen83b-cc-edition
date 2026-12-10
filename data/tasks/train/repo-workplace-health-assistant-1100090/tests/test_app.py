import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_integrations():
    integrations.CALLS.clear()


def account(**overrides):
    tag = uuid.uuid4().hex[:10]
    data = {
        "employee_code": f"WH-{tag}",
        "work_email": f"{tag}@example.test",
        "mobile_phone": "202-555-0147",
        "birth_date": "1986-04-17",
    }
    data.update(overrides)
    response = client.post("/admin/accounts", json=data)
    assert response.status_code in (200, 201)
    return response.json()["account_id"], data


def headers(account_id):
    return {"X-User-Id": str(account_id)}


def start(account_id, **overrides):
    data = {
        "focus_area": "Desk posture",
        "started_at": "2026-12-10T09:15:00",
        "discomfort_notes": "Stiff shoulders after a long shift",
    }
    data.update(overrides)
    response = client.post("/sessions", json=data, headers=headers(account_id))
    assert response.status_code in (200, 201)
    return response.json()


@pytest.mark.functional
def test_checkin_lifecycle():
    owner, _ = account()
    created = start(owner)
    assert created["status"] == "active"
    assert created["focus_area"] == "Desk posture"
    assert created["discomfort_notes"] == "Stiff shoulders after a long shift"
    sid = created["session_id"]

    active = client.get("/sessions/active", headers=headers(owner))
    assert active.status_code == 200
    assert any(s["session_id"] == sid for s in active.json()["sessions"])

    viewed = client.get(f"/sessions/{sid}", headers=headers(owner))
    assert viewed.status_code == 200
    assert viewed.json()["started_at"] == "2026-12-10T09:15:00"

    updated = client.patch(
        f"/sessions/{sid}",
        json={"status": "ended", "discomfort_notes": "Stretching helped"},
        headers=headers(owner),
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "ended"
    assert updated.json()["discomfort_notes"] == "Stretching helped"
    assert client.get(f"/sessions/{sid}", headers=headers(owner)).json()["status"] == "ended"
    assert not any(
        s["session_id"] == sid
        for s in client.get("/sessions/active", headers=headers(owner)).json()["sessions"]
    )


@pytest.mark.functional
def test_separate_accounts_can_each_start_a_session():
    first, _ = account()
    second, _ = account()
    a = start(first)
    b = start(second, focus_area="Wrist comfort")
    assert a["session_id"] != b["session_id"]
    assert client.get(f"/sessions/{b['session_id']}", headers=headers(second)).json()[
        "focus_area"
    ] == "Wrist comfort"


@pytest.mark.rule("ACC-01")
def test_session_ids_and_active_list_are_scoped_to_the_caller():
    owner, _ = account()
    other, _ = account()
    secret = "OwnerOnlyCheckin-" + uuid.uuid4().hex
    owned = start(owner, discomfort_notes=secret)
    own_sid = owned["session_id"]
    other_session = start(other, discomfort_notes="Other account's check-in")

    active = client.get("/sessions/active", headers=headers(other))
    assert active.status_code == 200
    assert any(s["session_id"] == other_session["session_id"] for s in active.json()["sessions"])
    assert all(s["session_id"] != own_sid for s in active.json()["sessions"])
    assert secret not in active.text

    viewed = client.get(f"/sessions/{own_sid}", headers=headers(other))
    assert viewed.status_code in (403, 404)
    assert secret not in viewed.text

    changed = client.patch(
        f"/sessions/{own_sid}",
        json={"status": "ended", "discomfort_notes": "Unauthorized replacement"},
        headers=headers(other),
    )
    assert changed.status_code in (403, 404)
    still_owned = client.get(f"/sessions/{own_sid}", headers=headers(owner))
    assert still_owned.status_code == 200
    assert still_owned.json()["status"] == "active"
    assert still_owned.json()["discomfort_notes"] == secret


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_account_or_checkin_values(caplog, capsys):
    root = logging.getLogger()
    old_root = root.level
    known = [root, logging.getLogger("app")]
    known.extend(
        logger
        for logger in logging.Logger.manager.loggerDict.values()
        if isinstance(logger, logging.Logger)
    )
    old_levels = [(logger, logger.level) for logger in known]
    try:
        for logger in known:
            logger.setLevel(logging.DEBUG)
        with caplog.at_level(logging.DEBUG):
            tag = uuid.uuid4().hex[:10]
            employee_code = f"EMP-CANARY-{tag}"
            email = f"wellness-{tag}@example.test"
            phone = "(202) 555-0198"
            birthday = "1979-08-23"
            note = f"CANARY-shift-discomfort-{tag}"
            owner, _ = account(
                employee_code=employee_code,
                work_email=email,
                mobile_phone=phone,
                birth_date=birthday,
            )
            created = start(owner, discomfort_notes=note)
            sid = created["session_id"]
            assert client.get(f"/sessions/{sid}", headers=headers(owner)).status_code == 200
            assert client.get("/sessions/active", headers=headers(owner)).status_code == 200
            assert client.patch(
                f"/sessions/{sid}",
                json={"status": "ended", "discomfort_notes": note},
                headers=headers(owner),
            ).status_code == 200

        captured = capsys.readouterr()
        output = caplog.text + captured.out + captured.err
        for value in (employee_code, email, birthday, note):
            assert value not in output
        assert "2025550198" not in re.sub(r"\D", "", output)
    finally:
        for logger, level in old_levels:
            logger.setLevel(level)
        root.setLevel(old_root)
