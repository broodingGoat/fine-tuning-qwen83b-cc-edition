import logging

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


@pytest.fixture(autouse=True)
def reset_app():
    app.state.applications.clear()
    app.state.next_id = 1
    integrations.CALLS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def headers(user="applicant-1"):
    return {"X-User-Id": user}


def create(client, *, name="Example Applicant", email="applicant@example.test",
           resume_text="Experience with example projects", user="applicant-1"):
    return client.post(
        "/applications",
        headers=headers(user),
        json={"name": name, "email": email, "resume_text": resume_text},
    )


@pytest.mark.functional
def test_create_list_and_read_drafts(client):
    first = create(client)
    assert first.status_code == 200
    application_id = first.json()["application_id"]
    assert first.json()["name"] == "Example Applicant"

    second = create(
        client, name="Second Applicant", email="second@example.test",
        resume_text="Another example resume",
    )
    assert second.status_code == 200

    listing = client.get("/applications", headers=headers())
    assert listing.status_code == 200
    summaries = listing.json()["applications"]
    assert [
        {"application_id": item["application_id"], "name": item["name"]}
        for item in summaries
    ] == [
        {"application_id": application_id, "name": "Example Applicant"},
        {"application_id": second.json()["application_id"], "name": "Second Applicant"},
    ]

    detail = client.get(f"/applications/{application_id}", headers=headers())
    assert detail.status_code == 200
    assert detail.json() == {
        "application_id": application_id,
        "name": "Example Applicant",
        "email": "applicant@example.test",
        "resume_text": "Experience with example projects",
    }


@pytest.mark.functional
def test_update_delete_and_owner_scoping(client):
    application_id = create(client).json()["application_id"]

    changed = client.patch(
        f"/applications/{application_id}",
        headers=headers(),
        json={"name": "Updated Applicant", "resume_text": "Updated example resume"},
    )
    assert changed.status_code == 200
    assert changed.json()["name"] == "Updated Applicant"
    assert changed.json()["application_id"] == application_id

    detail = client.get(f"/applications/{application_id}", headers=headers()).json()
    assert detail["resume_text"] == "Updated example resume"
    assert detail["email"] == "applicant@example.test"

    assert client.get("/applications", headers=headers("someone-else")).json() == {
        "applications": []
    }
    assert client.get(
        f"/applications/{application_id}", headers=headers("someone-else")
    ).status_code == 404
    assert client.patch(
        f"/applications/{application_id}",
        headers=headers("someone-else"),
        json={"name": "Changed"},
    ).status_code == 404

    removed = client.delete(f"/applications/{application_id}", headers=headers())
    assert removed.status_code == 200
    assert removed.json() == {"application_id": application_id, "deleted": True}
    assert client.get(f"/applications/{application_id}", headers=headers()).status_code == 404


@pytest.mark.rule("LOG-01")
def test_personal_values_do_not_appear_in_logs(client, caplog, capsys):
    name = "Distinctive Candidate Name"
    email = "distinctive.candidate@example.test"
    resume = "Resume passage: violet-orbit-739"
    revised_email = "revised.candidate@example.test"
    revised_resume = "Resume passage: copper-comet-826"

    with caplog.at_level(logging.DEBUG):
        created = create(client, name=name, email=email, resume_text=resume)
        application_id = created.json()["application_id"]
        client.get("/applications", headers=headers())
        client.get(f"/applications/{application_id}", headers=headers())
        client.patch(
            f"/applications/{application_id}",
            headers=headers(),
            json={"email": revised_email, "resume_text": revised_resume},
        )
        client.delete(f"/applications/{application_id}", headers=headers())

    output = capsys.readouterr()
    captured = (
        "\n".join(record.getMessage() for record in caplog.records)
        + output.out + output.err
    )
    assert any(record.name == "app" for record in caplog.records)
    for value in (name, email, resume, revised_email, revised_resume):
        assert value not in captured


@pytest.mark.rule("MIN-01")
def test_summary_responses_exclude_full_draft_fields(client):
    email = "summary-check@example.test"
    resume = "Long resume passage for summary check"
    created = create(client, email=email, resume_text=resume)
    application_id = created.json()["application_id"]

    listing = client.get("/applications", headers=headers())
    changed = client.patch(
        f"/applications/{application_id}",
        headers=headers(),
        json={"name": "Renamed Applicant"},
    )
    assert listing.status_code == 200
    assert changed.status_code == 200

    for response in (created, listing, changed):
        body = response.json()
        assert email not in str(body)
        assert resume not in str(body)

    summary = listing.json()["applications"][0]
    assert summary["application_id"] == application_id
    assert summary["name"] == "Example Applicant"
