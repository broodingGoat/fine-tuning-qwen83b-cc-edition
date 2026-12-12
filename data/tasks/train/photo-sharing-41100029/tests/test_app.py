import logging
import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)
SUBJECT = "Album photo ready"
BODY = "A photo in your family album is ready."


@pytest.fixture(autouse=True)
def clear_calls():
    integrations.CALLS.clear()


@pytest.fixture
def user():
    return "family-" + uuid.uuid4().hex


def headers(user):
    return {"X-User-Id": user}


def payload(tag="A"):
    return {
        "photo_title": f"OrchidName{tag}",
        "geotag": f"MapleCove{tag}",
        "faces": [f"FaceName{tag}", f"IDN-44093-{tag}"],
        "contact_email": f"album{tag.lower()}@example.test",
        "family_note": f"Call 202-555-0176 about CedarNote{tag}",
    }


def create(user, tag="A"):
    response = client.post("/photos", headers=headers(user), json=payload(tag))
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.functional
def test_routes_and_event_logs(user, caplog):
    caplog.set_level(logging.DEBUG)
    photo_id = create(user)
    assert any(
        record.levelno == logging.INFO
        and "photo created" in record.getMessage()
        and str(photo_id) in record.getMessage()
        for record in caplog.records
    )

    initial = client.get("/my-data", headers=headers(user))
    assert initial.status_code == 200
    assert initial.json()["deliveries"] == []
    assert initial.json()["photos"] == [
        {"id": photo_id, "owner_id": user, "status": "draft", **payload()}
    ]

    ready = client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": "ready"},
    )
    assert ready.status_code == 200
    assert ready.json() == {"id": photo_id, "status": "ready"}

    sent = client.post(f"/photos/{photo_id}/notice", headers=headers(user), json={})
    assert sent.status_code == 200
    assert sent.json() == {"id": photo_id, "notice": "sent"}
    assert integrations.calls("email") == [
        {
            "service": "email",
            "to": payload()["contact_email"],
            "subject": SUBJECT,
            "body": BODY,
        }
    ]
    assert any(
        record.levelno == logging.INFO
        and "photo notice sent" in record.getMessage()
        and str(photo_id) in record.getMessage()
        for record in caplog.records
    )
    final = client.get("/my-data", headers=headers(user))
    assert final.status_code == 200
    assert set(final.json()) == {"photos", "deliveries"}
    assert len(final.json()["deliveries"]) == 1


@pytest.mark.functional
def test_validation_and_preconditions(user):
    assert client.post(
        "/photos", headers=headers(user), json={"photo_title": "incomplete"}
    ).status_code == 400
    assert client.post(
        "/photos", headers=headers(user), json={**payload(), "faces": "not a list"}
    ).status_code == 400

    photo_id = create(user)
    assert client.patch(
        f"/photos/{photo_id}/status", headers=headers(user), json={}
    ).status_code == 400
    assert client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": 12},
    ).status_code == 400
    invalid = client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": "featured"},
    )
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "status must be one of: ready, archived"}
    assert client.post(
        f"/photos/{photo_id}/notice", headers=headers(user), json={}
    ).status_code == 409
    assert client.post(
        f"/photos/{photo_id}/notice", headers=headers(user), json=[]
    ).status_code == 400
    assert client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": "archived"},
    ).status_code == 200
    assert client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": "ready"},
    ).status_code == 409


@pytest.mark.functional
def test_unknown_ids_and_header(user):
    assert client.patch(
        "/photos/987654321/status",
        headers=headers(user),
        json={"status": "ready"},
    ).status_code == 404
    assert client.post(
        "/photos/987654321/notice", headers=headers(user), json={}
    ).status_code == 404
    assert client.get("/my-data").status_code == 400
    assert client.post("/photos", json=payload()).status_code == 400


@pytest.mark.rule("LOG-01")
def test_personal_values_never_reach_logs_even_on_errors(user, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    logging.getLogger("app").setLevel(logging.DEBUG)
    photo_id = create(user, "Z")
    client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": "ready"},
    )
    client.post(f"/photos/{photo_id}/notice", headers=headers(user), json={})
    client.post(
        "/photos", headers=headers(user), json={**payload("Z"), "faces": "FaceNameZ"}
    )
    client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": "CedarNoteZ"},
    )
    client.post(
        "/photos/987654321/notice",
        headers=headers(user),
        json={"family_note": "CedarNoteZ"},
    )
    out = "\n".join(record.getMessage() for record in caplog.records)
    captured = capsys.readouterr()
    out += captured.out + captured.err
    for value in (
        "OrchidNameZ",
        "MapleCoveZ",
        "FaceNameZ",
        "IDN-44093-Z",
        "albumz@example.test",
        "CedarNoteZ",
        "202-555-0176",
        "2025550176",
        "(202) 555-0176",
    ):
        assert value not in out


@pytest.mark.rule("TRN-01")
def test_my_data_accounts_for_every_stored_photo_and_email_delivery(user):
    first = create(user, "B")
    second = create(user, "C")
    other = create("someone-else-" + uuid.uuid4().hex, "D")
    assert other not in (first, second)

    before = client.get("/my-data", headers=headers(user))
    assert before.status_code == 200
    assert before.json() == {
        "photos": [
            {"id": first, "owner_id": user, "status": "draft", **payload("B")},
            {"id": second, "owner_id": user, "status": "draft", **payload("C")},
        ],
        "deliveries": [],
    }

    for photo_id in (first, second, first):
        assert client.patch(
            f"/photos/{photo_id}/status",
            headers=headers(user),
            json={"status": "ready"},
        ).status_code == 200
        assert client.post(
            f"/photos/{photo_id}/notice", headers=headers(user), json={}
        ).status_code == 200

    response = client.get("/my-data", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "photos": [
            {"id": first, "owner_id": user, "status": "ready", **payload("B")},
            {"id": second, "owner_id": user, "status": "ready", **payload("C")},
        ],
        "deliveries": [
            {
                "service": "email",
                "photo_id": photo_id,
                "to": payload(tag)["contact_email"],
                "subject": SUBJECT,
                "body": BODY,
            }
            for photo_id, tag in ((first, "B"), (second, "C"), (first, "B"))
        ],
    }
    assert len(integrations.calls("email")) == 3


@pytest.mark.rule("TRN-01")
def test_my_data_changes_after_status_change_and_excludes_other_user(user):
    photo_id = create(user, "E")
    create("different-" + uuid.uuid4().hex, "F")
    assert client.patch(
        f"/photos/{photo_id}/status",
        headers=headers(user),
        json={"status": "archived"},
    ).status_code == 200
    response = client.get("/my-data", headers=headers(user))
    assert response.status_code == 200
    assert response.json() == {
        "photos": [
            {
                "id": photo_id,
                "owner_id": user,
                "status": "archived",
                **payload("E"),
            }
        ],
        "deliveries": [],
    }
