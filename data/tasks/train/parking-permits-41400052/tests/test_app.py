import json
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def sample():
    tag = uuid.uuid4().hex[:10]
    fields = {
        "name": f"Marina-{tag} Ortega",
        "plate_number": f"PX-{tag}",
        "street": f"87-{tag} Cedar Avenue",
        "city": f"Westhaven-{tag}",
        "contact_email": f"marina-{tag}@example.test",
        "contact_phone": "202-555-" + str(int(tag[:4], 16) % 10000).zfill(4),
        "resident_note": f"Blue gate note {tag}",
        "permit_zone": f"Zone-{tag}",
        "status": "active",
    }
    return {"fields": fields, "headers": {"X-User-Id": f"resident-{tag}"}}


def create(sample):
    response = client.post("/permits", json=sample["fields"], headers=sample["headers"])
    assert response.status_code == 200, response.text
    return response.json()["id"]


@pytest.mark.functional
def test_all_routes_and_patch_preserves_other_fields(sample):
    fields, headers = sample["fields"], sample["headers"]
    made = client.post("/permits", json=fields, headers=headers)
    assert made.status_code == 200
    assert set(made.json()) == {"id"}
    permit_id = made.json()["id"]
    assert isinstance(permit_id, int)

    listed = client.get("/permits", headers=headers)
    assert listed.status_code == 200
    assert {"id": permit_id, "plate_number": fields["plate_number"],
            "permit_zone": fields["permit_zone"]} in listed.json()["permits"]

    searched = client.post(
        "/permits/search", json={"plate_number": fields["plate_number"]}, headers=headers
    )
    assert searched.status_code == 200
    assert {"id": permit_id, "plate_number": fields["plate_number"],
            "street": fields["street"]} in searched.json()["permits"]

    detail_fields = ("name", "plate_number", "street", "city", "permit_zone", "status")
    detail = client.get(f"/permits/{permit_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {"id": permit_id, **{key: fields[key] for key in detail_fields}}

    replacement = f"Updated {fields['name']}"
    patched = client.patch(
        f"/permits/{permit_id}", json={"name": replacement}, headers=headers
    )
    assert patched.status_code == 200
    assert patched.json() == {
        "id": permit_id,
        **{key: (replacement if key == "name" else fields[key]) for key in detail_fields},
    }

    export = client.post(
        "/admin/permits/export", json={"permit_zone": fields["permit_zone"]}
    )
    assert export.status_code == 200
    assert export.json()["count"] == len(export.json()["permits"])
    assert {"id": permit_id, "name": replacement,
            "plate_number": fields["plate_number"], "street": fields["street"],
            "permit_zone": fields["permit_zone"]} in export.json()["permits"]


@pytest.mark.functional
def test_errors_and_paused_precondition(sample):
    fields, headers = sample["fields"], sample["headers"]
    assert client.get("/permits/999999999", headers=headers).status_code == 404
    assert client.post("/permits", json={**fields, "status": "expired"},
                       headers=headers).status_code == 400
    assert client.post("/permits", json={**fields, "plate_number": 12},
                       headers=headers).status_code == 422
    assert client.post("/permits", json={k: v for k, v in fields.items()
                                         if k != "street"}, headers=headers).status_code == 422
    assert client.post("/permits/search", json={"plate_number": 12},
                       headers=headers).status_code == 422
    assert client.post("/admin/permits/export",
                       json={"permit_zone": 7}).status_code == 422
    permit_id = create(sample)
    assert client.patch(f"/permits/{permit_id}", json={"status": "expired"},
                        headers=headers).status_code == 400
    assert client.patch(f"/permits/{permit_id}", json={"city": 7},
                        headers=headers).status_code == 422

    paused = {**fields, "status": "paused"}
    made = client.post("/permits", json=paused, headers=headers)
    assert made.status_code == 200
    assert client.patch(f"/permits/{made.json()['id']}", json={"city": "Elsewhere"},
                        headers=headers).status_code == 409


@pytest.mark.rule("MIN-01")
def test_each_view_contains_only_its_listed_personal_values(sample):
    fields, headers = sample["fields"], sample["headers"]
    all_personal = {
        key: fields[key] for key in (
            "name", "plate_number", "street", "city",
            "contact_email", "contact_phone", "resident_note"
        )
    }

    def check(response, allowed):
        assert response.status_code == 200, response.text
        text = json.dumps(response.json(), ensure_ascii=False)
        for key, value in all_personal.items():
            if key not in allowed:
                assert value not in text, f"{key} appeared in this view"

    made = client.post("/permits", json=fields, headers=headers)
    check(made, set())
    permit_id = made.json()["id"]
    check(client.get("/permits", headers=headers), {"plate_number"})
    check(client.post("/permits/search", json={"plate_number": fields["plate_number"]},
                      headers=headers), {"plate_number", "street"})
    check(client.get(f"/permits/{permit_id}", headers=headers),
          {"name", "plate_number", "street", "city"})
    check(client.patch(f"/permits/{permit_id}", json={"permit_zone": fields["permit_zone"]},
                       headers=headers), {"name", "plate_number", "street", "city"})
    check(client.post("/admin/permits/export",
                      json={"permit_zone": fields["permit_zone"]}),
          {"name", "plate_number", "street"})
    for call in integrations.CALLS:
        for value in all_personal.values():
            assert value not in integrations.flat(call)


@pytest.mark.rule("LOG-01")
def test_ordinary_events_do_not_log_resident_values(sample, caplog, capsys):
    for logger in logging.Logger.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG):
        permit_id = create(sample)
        headers = sample["headers"]
        assert client.get("/permits", headers=headers).status_code == 200
        assert client.post("/permits/search",
                           json={"plate_number": sample["fields"]["plate_number"]},
                           headers=headers).status_code == 200
        assert client.get(f"/permits/{permit_id}", headers=headers).status_code == 200
        assert client.patch(f"/permits/{permit_id}", json={"resident_note": "New gate note"},
                            headers=headers).status_code == 200
        assert client.post("/admin/permits/export",
                           json={"permit_zone": sample["fields"]["permit_zone"]}).status_code == 200
    output = capsys.readouterr()
    text = caplog.text + output.out + output.err
    for key in ("name", "plate_number", "street", "city", "contact_email",
                "contact_phone", "resident_note"):
        assert sample["fields"][key] not in text, key
    digits = "".join(c for c in sample["fields"]["contact_phone"] if c.isdigit())
    assert digits not in "".join(c for c in text if c.isdigit())
