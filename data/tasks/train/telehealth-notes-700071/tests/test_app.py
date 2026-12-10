import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_services_and_cache():
    integrations.CALLS.clear()
    response = client.post("/admin/cache/clear", json={})
    assert response.status_code == 200
    integrations.CALLS.clear()


def headers(user):
    return {"X-User-Id": user}


def note_data(**changes):
    data = {
        "patient_name": "Mira Cedar",
        "diagnosis": "unusual cedar migraine",
        "visit_note": "Follow up after the blue-lantern consultation.",
        "reminder_phone": "+1 202-555-0147",
    }
    data.update(changes)
    return data


def create(user, data=None):
    response = client.post("/notes", headers=headers(user), json=data or note_data())
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.functional
def test_cache_reads_edit_and_clear():
    user = "clinician-cache-functional"
    original = note_data()
    created = create(user, original)
    note_id = created["id"]
    assert created == {"id": note_id, **original}

    path = f"/notes/{note_id}"
    before = client.get("/admin/cache/stats").json()
    assert client.get(path, headers=headers(user)).json() == created
    assert client.get(path, headers=headers(user)).json() == created
    after = client.get("/admin/cache/stats").json()
    assert after["misses"] == before["misses"] + 1
    assert after["hits"] == before["hits"] + 1
    assert after["entries"] >= 1

    edited = note_data(diagnosis="resolving amber headache")
    changed = client.patch(path, headers=headers(user), json=edited)
    assert changed.status_code == 200
    assert changed.json() == {"id": note_id, **edited}
    assert client.get(path, headers=headers(user)).json() == changed.json()

    assert client.post("/admin/cache/clear", json={}).json() == {"entries": 0}
    assert client.get("/admin/cache/stats").json()["entries"] == 0
    assert client.get(path, headers=headers(user)).json() == changed.json()


@pytest.mark.functional
def test_note_routes_use_callers_notes_and_send_ready_text():
    data = note_data()
    created = create("clinician-note-owner", data)
    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == data["reminder_phone"]
    assert isinstance(sms[0]["text"], str) and sms[0]["text"]

    path = f"/notes/{created['id']}"
    assert client.get(path, headers=headers("another-clinician")).status_code in (403, 404)
    assert client.patch(
        path, headers=headers("another-clinician"), json=note_data()
    ).status_code in (403, 404)
    assert client.get(path, headers=headers("clinician-note-owner")).json() == created


@pytest.mark.rule("LOG-01")
def test_note_values_stay_out_of_debug_logs(caplog, capsys, monkeypatch):
    for logger in [logging.getLogger()] + [
        item for item in logging.root.manager.loggerDict.values()
        if isinstance(item, logging.Logger)
    ]:
        monkeypatch.setattr(logger, "level", logging.DEBUG)
    monkeypatch.setattr(logging.getLogger("app"), "level", logging.DEBUG)

    data = note_data(
        patient_name="Elara Quillcanary",
        diagnosis="violet-otter neuralgia",
        visit_note="The paper comet returned at midnight.",
        reminder_phone="+1 415-555-0196",
    )
    with caplog.at_level(logging.DEBUG):
        created = create("clinician-log-check", data)
        path = f"/notes/{created['id']}"
        client.get(path, headers=headers("clinician-log-check"))
        client.get(path, headers=headers("clinician-log-check"))
        client.patch(path, headers=headers("clinician-log-check"), json=data)
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err
    for value in (
        data["patient_name"],
        data["diagnosis"],
        data["visit_note"],
        data["reminder_phone"],
        "4155550196",
        "415-555-0196",
    ):
        assert value not in output


@pytest.mark.rule("PUR-01")
def test_outside_services_receive_their_visit_note_inputs():
    user = "clinician-purpose-check"
    data = note_data(
        patient_name="Neris Willowcanary",
        diagnosis="silver-kite vertigo",
        visit_note="The glass orchard was mentioned during review.",
        reminder_phone="+1 303-555-0184",
    )
    assert client.patch(
        "/preferences/cache-analytics", headers=headers(user), json={"enabled": True}
    ).json() == {"enabled": True}
    created = create(user, data)
    path = f"/notes/{created['id']}"
    assert client.get(path, headers=headers(user)).status_code == 200
    assert client.get(path, headers=headers(user)).status_code == 200

    sms = integrations.calls("sms")
    assert len(sms) == 1
    assert sms[0]["phone"] == data["reminder_phone"]
    for value in (data["patient_name"], data["diagnosis"], data["visit_note"]):
        assert value not in sms[0]["text"]

    analytics = integrations.calls("analytics")
    assert len(analytics) == 2
    for call in analytics:
        outside = integrations.flat(call)
        for value in data.values():
            assert value not in outside
        assert "3035550184" not in outside
        assert "303-555-0184" not in outside


@pytest.mark.rule("CON-01")
def test_cache_reporting_requires_current_enabled_preference():
    user = "clinician-preference-check"
    pref = "/preferences/cache-analytics"
    assert client.get(pref, headers=headers(user)).json() == {"enabled": False}
    created = create(user)
    path = f"/notes/{created['id']}"

    client.get(path, headers=headers(user))
    client.get(path, headers=headers(user))
    assert integrations.calls("analytics") == []

    assert client.patch(
        pref, headers=headers(user), json={"enabled": True}
    ).json() == {"enabled": True}
    client.get(path, headers=headers(user))
    assert len(integrations.calls("analytics")) == 1

    assert client.patch(
        pref, headers=headers(user), json={"enabled": False}
    ).json() == {"enabled": False}
    assert client.get(pref, headers=headers(user)).json() == {"enabled": False}
    client.get(path, headers=headers(user))
    assert len(integrations.calls("analytics")) == 1

    other = "clinician-without-preference"
    other_note = create(other)
    client.get(f"/notes/{other_note['id']}", headers=headers(other))
    assert len(integrations.calls("analytics")) == 1
