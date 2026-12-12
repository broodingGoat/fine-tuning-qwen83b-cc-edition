import uuid

import pytest
from fastapi.testclient import TestClient

import integrations
from app import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_services():
    integrations.CALLS.clear()


@pytest.fixture
def headers():
    return {"X-User-Id": f"applicant-{uuid.uuid4().hex}"}


def create(headers, **changes):
    body = {
        "name": "Morgan Example",
        "resume_text": "Experience preparing conference materials.",
        "email": "morgan@example.test",
    }
    body.update(changes)
    response = client.post("/applications", json=body, headers=headers)
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_defaults_detail_and_list(headers):
    application_id = create(headers)
    detail = client.get(f"/applications/{application_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == {
        "id": application_id,
        "name": "Morgan Example",
        "resume_text": "Experience preparing conference materials.",
        "email": "morgan@example.test",
        "remote_only": False,
        "cover_letter": "",
        "stage": "draft",
    }

    listing = client.get("/applications", headers=headers)
    assert listing.status_code == 200
    assert any(
        row["id"] == application_id
        and row["name"] == "Morgan Example"
        and row["stage"] == "draft"
        for row in listing.json()["applications"]
    )


@pytest.mark.functional
def test_all_fields_patch_one_field_and_empty_patch(headers):
    application_id = create(
        headers, remote_only=True, cover_letter="I enjoy coordinating interviews."
    )
    url = f"/applications/{application_id}"

    original = client.get(url, headers=headers)
    assert original.status_code == 200
    assert original.json()["remote_only"] is True
    assert original.json()["cover_letter"] == "I enjoy coordinating interviews."

    changed = client.patch(url, json={"name": "Morgan Updated"}, headers=headers)
    assert changed.status_code == 200
    expected = dict(original.json(), name="Morgan Updated")
    assert changed.json() == expected

    unchanged = client.patch(url, json={}, headers=headers)
    assert unchanged.status_code == 200
    assert unchanged.json() == expected


@pytest.mark.functional
def test_parts_request_total_and_submitted_precondition(headers):
    application_id = create(headers)
    url = f"/applications/{application_id}/parts-requests"
    request = {
        "items": [
            {"name": "résumé copies", "quantity": 3},
            {"name": "cover-letter copies", "quantity": 2},
        ],
        "urgency": "rush",
    }
    made = client.post(url, json=request, headers=headers)
    assert made.status_code == 201
    assert made.json()["application_id"] == application_id
    assert made.json()["urgency"] == "rush"
    assert made.json()["total_quantity"] == 5
    assert isinstance(made.json()["id"], int)
    assert set(made.json()) == {
        "id", "application_id", "urgency", "total_quantity"
    }

    submitted = client.patch(
        f"/applications/{application_id}",
        json={"stage": "submitted"},
        headers=headers,
    )
    assert submitted.status_code == 200
    assert submitted.json()["stage"] == "submitted"
    blocked = client.post(url, json=request, headers=headers)
    assert blocked.status_code == 400
    assert set(blocked.json()) == {"detail"}
    assert isinstance(blocked.json()["detail"], str)


@pytest.mark.functional
def test_unknown_ids_and_bad_input(headers):
    unknown = "999999999999"
    for response in (
        client.get(f"/applications/{unknown}", headers=headers),
        client.patch(
            f"/applications/{unknown}", json={}, headers=headers
        ),
        client.post(
            f"/applications/{unknown}/parts-requests",
            json={"items": [{"name": "résumé", "quantity": 1}], "urgency": "standard"},
            headers=headers,
        ),
    ):
        assert response.status_code == 404
        assert set(response.json()) == {"detail"}

    bad_creates = (
        {"name": "", "resume_text": "Experience", "email": "m@example.test"},
        {"name": "Morgan", "resume_text": "Experience"},
        {"name": 12, "resume_text": "Experience", "email": "m@example.test"},
        {
            "name": "Morgan",
            "resume_text": "Experience",
            "email": "m@example.test",
            "remote_only": "yes",
        },
    )
    for body in bad_creates:
        response = client.post("/applications", json=body, headers=headers)
        assert response.status_code == 422
        assert set(response.json()) == {"detail"}

    application_id = create(headers)
    url = f"/applications/{application_id}"
    for body, detail in (
        ({"name": ""}, None),
        ({"remote_only": "yes"}, None),
        ({"stage": "screening"}, "invalid stage"),
    ):
        response = client.patch(url, json=body, headers=headers)
        assert response.status_code == 422
        assert set(response.json()) == {"detail"}
        if detail is not None:
            assert response.json()["detail"] == detail

    parts_url = f"{url}/parts-requests"
    for body, detail in (
        ({"urgency": "standard"}, None),
        (
            {"items": [{"name": "résumé", "quantity": "two"}], "urgency": "standard"},
            None,
        ),
        (
            {"items": [{"name": "", "quantity": 1}], "urgency": "standard"},
            None,
        ),
        (
            {"items": [{"name": "résumé", "quantity": 1}], "urgency": "later"},
            "invalid urgency",
        ),
    ):
        response = client.post(parts_url, json=body, headers=headers)
        assert response.status_code == 422
        assert set(response.json()) == {"detail"}
        if detail is not None:
            assert response.json()["detail"] == detail


@pytest.mark.rule("ERR-01")
def test_precondition_error_does_not_echo_application_contents(headers):
    marker = "resume-marker-555-0147@example.test"
    application_id = create(
        headers,
        resume_text=f"Interview preparation: {marker}",
        email="candidate-555-0138@example.test",
    )
    url = f"/applications/{application_id}"
    submitted = client.patch(url, json={"stage": "submitted"}, headers=headers)
    assert submitted.status_code == 200

    response = client.post(
        f"{url}/parts-requests",
        json={"items": [{"name": "résumé copies", "quantity": 1}], "urgency": "standard"},
        headers=headers,
    )
    assert response.status_code == 400
    assert set(response.json()) == {"detail"}
    assert isinstance(response.json()["detail"], str)
    text = response.text
    assert marker not in text
    assert "candidate-555-0138@example.test" not in text


@pytest.mark.rule("MIN-01")
def test_application_list_contains_only_summary_fields(headers):
    marker = "private-resume-555-0166@example.test"
    application_id = create(
        headers,
        resume_text=marker,
        email="listing-555-0124@example.test",
        cover_letter="Cover letter for this application.",
    )
    response = client.get("/applications", headers=headers)
    assert response.status_code == 200
    rows = [row for row in response.json()["applications"] if row["id"] == application_id]
    assert len(rows) == 1
    assert rows[0] == {
        "id": application_id,
        "name": "Morgan Example",
        "stage": "draft",
    }
    assert marker not in response.text
    assert "listing-555-0124@example.test" not in response.text
